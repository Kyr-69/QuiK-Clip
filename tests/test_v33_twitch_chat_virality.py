"""v3.3.0 tests for TwitchDownloaderCLI chat virality detection, burst scoring, and reaction snapping."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

import dropzone_clipper.signals as sig_mod
from dropzone_clipper.config import DetectionConfig, WeightsConfig
from dropzone_clipper.selector import (
    _compute_score_breakdown,
    _snap_chat_reaction_window,
    apply_virality_highlights,
    rank_and_highlight_candidates,
    score_windows,
    select_chat_spike_windows,
)
from dropzone_clipper.signals import (
    HYPE_EMOTE_TOKENS,
    VideoMeta,
    WordTiming,
    _extract_generic_chat_message,
    _is_clip_call,
    _is_signoff_message,
    _score_chat_message,
    compute_chat_bins,
    download_twitch_chat,
    extract_chat_streamer_metadata,
    extract_twitch_vod_id,
    find_twitch_downloader_cli,
    ingest_audio_and_chat,
    load_chat_messages,
)


# ---------------------------------------------------------------------------
# 1. TwitchDownloaderCLI discovery, URL parsing, download & streamer metadata
# ---------------------------------------------------------------------------


def test_find_twitch_downloader_cli_env_and_path_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_bin = tmp_path / "TwitchDownloaderCLI"
    fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")

    # Direct file path via env var wins first
    monkeypatch.setenv("QUIK_CLIP_TWITCH_CLI", str(fake_bin))
    monkeypatch.setattr(sig_mod.shutil, "which", lambda _name: None)
    assert find_twitch_downloader_cli() == str(fake_bin)

    # PATH fallback checks TwitchDownloaderCLI, twitchdownloadercli, TwitchDownloaderCLI.exe
    monkeypatch.delenv("QUIK_CLIP_TWITCH_CLI", raising=False)
    seen: list[str] = []

    def _fake_which(name: str) -> str | None:
        seen.append(name)
        return "/usr/local/bin/twitchdownloadercli" if name == "twitchdownloadercli" else None

    monkeypatch.setattr(sig_mod.shutil, "which", _fake_which)
    assert find_twitch_downloader_cli() == "/usr/local/bin/twitchdownloadercli"
    assert seen == ["TwitchDownloaderCLI", "twitchdownloadercli"]

    monkeypatch.setattr(sig_mod.shutil, "which", lambda _name: None)
    assert find_twitch_downloader_cli() is None


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://www.twitch.tv/videos/2145678901", "2145678901"),
        ("https://twitch.tv/videos/2145678901/", "2145678901"),
        ("https://m.twitch.tv/videos/987654321?t=01h23m45s", "987654321"),
        ("http://twitch.tv/videos/555111/?filter=archives&sort=time", "555111"),
        ("twitch.tv/videos/424242#chat", "424242"),
        ("https://www.twitch.tv/videos/notdigits", None),
        ("https://www.twitch.tv/videos/12345abc", None),
        ("https://www.twitch.tv/xqc/clip/SomeClipSlug", None),
        ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", None),
        ("", None),
    ],
)
def test_extract_twitch_vod_id_variants(url: str, expected: str | None) -> None:
    assert extract_twitch_vod_id(url) == expected


def test_download_twitch_chat_success_errors_and_ingest_integration(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    url = "https://m.twitch.tv/videos/22334455/?t=00h10m00s"
    out_chat = tmp_path / "vod.chat.json"

    monkeypatch.setattr(sig_mod, "find_twitch_downloader_cli", lambda: "/opt/bin/TwitchDownloaderCLI")

    captured_cmds: list[list[str]] = []

    def _ok_run(cmd: list[str], **_kw: Any) -> subprocess.CompletedProcess[str]:
        captured_cmds.append(list(cmd))
        out_path = Path(cmd[cmd.index("-o") + 1])
        out_path.write_text(json.dumps({"comments": []}), encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(sig_mod.subprocess, "run", _ok_run)
    res = download_twitch_chat(url, out_chat, timeout=60.0)
    assert res == out_chat
    assert captured_cmds[0] == [
        "/opt/bin/TwitchDownloaderCLI",
        "chatdownload",
        "--id",
        "22334455",
        "-o",
        str(out_chat),
        "--collision",
        "Overwrite",
    ]

    # Non-zero exit logs warning to stderr, removes partial file, and returns None
    bad_out = tmp_path / "bad.chat.json"
    bad_out.write_text("", encoding="utf-8")
    monkeypatch.setattr(
        sig_mod.subprocess,
        "run",
        lambda cmd, **_kw: subprocess.CompletedProcess(cmd, 1, stdout="", stderr="VOD not found"),
    )
    assert download_twitch_chat(url, bad_out) is None
    assert not bad_out.exists()
    err = capsys.readouterr().err
    assert "chatdownload failed" in err
    assert "VOD not found" in err

    # Timeout logs warning to stderr, removes partial file, and returns None
    timeout_out = tmp_path / "timeout.chat.json"
    timeout_out.write_text('{"partial":', encoding="utf-8")

    def _timeout_run(cmd: list[str], **_kw: Any) -> Any:
        raise subprocess.TimeoutExpired(cmd=cmd, timeout=5.0)

    monkeypatch.setattr(sig_mod.subprocess, "run", _timeout_run)
    assert download_twitch_chat(url, timeout_out, timeout=5.0) is None
    assert not timeout_out.exists()
    assert "timed out" in capsys.readouterr().err

    # 0-byte output file on rc=0 is unlinked and returns None
    empty_out = tmp_path / "empty.chat.json"

    def _empty_run(cmd: list[str], **_kw: Any) -> subprocess.CompletedProcess[str]:
        Path(cmd[cmd.index("-o") + 1]).write_bytes(b"")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(sig_mod.subprocess, "run", _empty_run)
    assert download_twitch_chat(url, empty_out) is None
    assert not empty_out.exists()
    assert "missing/empty file" in capsys.readouterr().err

    # Default timeout is 600s and QUIK_CLIP_TWITCH_TIMEOUT env var overrides it
    seen_timeouts: list[float] = []

    def _record_timeout(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        seen_timeouts.append(float(kw["timeout"]))
        Path(cmd[cmd.index("-o") + 1]).write_text('{"comments":[]}', encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(sig_mod.subprocess, "run", _record_timeout)
    monkeypatch.delenv("QUIK_CLIP_TWITCH_TIMEOUT", raising=False)
    assert download_twitch_chat(url, tmp_path / "t_default.chat.json") is not None
    monkeypatch.setenv("QUIK_CLIP_TWITCH_TIMEOUT", "900")
    assert download_twitch_chat(url, tmp_path / "t_env.chat.json") is not None
    assert seen_timeouts == [600.0, 900.0]

    # ingest_audio_and_chat calls download_twitch_chat on Twitch VOD URLs when chat_path is None
    fake_wav = tmp_path / "Stream [22334455].wav"
    twitch_chat_out = fake_wav.with_suffix(".chat.json")

    def _fake_ytdlp(cmd: list[str], **_kw: Any) -> subprocess.CompletedProcess[str]:
        fake_wav.write_bytes(b"RIFF")
        return subprocess.CompletedProcess(cmd, 0, stdout=f"{fake_wav}\n", stderr="")

    dl_calls: list[tuple[str, Path]] = []

    def _fake_dl_chat(u: str, p: Path, timeout: float = 300.0) -> Path | None:
        dl_calls.append((u, p))
        p.write_text('{"comments":[]}', encoding="utf-8")
        return p

    monkeypatch.setattr(sig_mod.subprocess, "run", _fake_ytdlp)
    monkeypatch.setattr(sig_mod, "download_twitch_chat", _fake_dl_chat)
    monkeypatch.setattr(sig_mod, "probe_video", lambda _p: VideoMeta(0, 0, 0.0, 120.0))

    ingest_res = ingest_audio_and_chat(url, tmp_path)
    assert ingest_res["chat_path"] == twitch_chat_out
    assert dl_calls == [(url, twitch_chat_out)]


def test_extract_chat_streamer_metadata(tmp_path: Path) -> None:
    p1 = tmp_path / "streamer.chat.json"
    p1.write_text(json.dumps({"streamer": {"name": "Caedrel"}, "comments": []}), encoding="utf-8")
    assert extract_chat_streamer_metadata(p1) == {"channel": "Caedrel", "platform": "twitch"}

    p2 = tmp_path / "video_user.chat.json"
    p2.write_text(json.dumps({"video": {"user_name": "Tarik"}, "comments": []}), encoding="utf-8")
    assert extract_chat_streamer_metadata(p2) == {"channel": "Tarik", "platform": "twitch"}

    p3 = tmp_path / "yt.live_chat.json"
    p3.write_text('{"replayChatItemAction":{}}\n{"replayChatItemAction":{}}\n', encoding="utf-8")
    assert extract_chat_streamer_metadata(p3) == {}
    assert extract_chat_streamer_metadata(tmp_path / "missing.json") == {}


def test_extract_generic_chat_message_emotes_bits_and_compat(tmp_path: Path) -> None:
    # Message with both emoticons list and fragment emoticons -> no double-counting
    rich_item = {
        "content_offset_seconds": 42.5,
        "commenter": {"display_name": "SubUser"},
        "message": {
            "body": "subEmote subEmote cheer500",
            "emoticons": [{"_id": "1", "begin": 0, "end": 7}, {"_id": "1", "begin": 9, "end": 16}],
            "fragments": [
                {"text": "subEmote", "emoticon": {"emoticon_id": "1"}},
                {"text": " ", "emoticon": None},
                {"text": "subEmote", "emoticon": {"emoticon_id": "1"}},
                {"text": " cheer500"},
            ],
            "bits_spent": 500,
        },
    }
    parsed = _extract_generic_chat_message(rich_item)
    assert parsed == {
        "t": 42.5,
        "text": "subEmote subEmote cheer500",
        "author": "SubUser",
        "emote_count": 2,
        "bits": 500,
    }

    # Fragment-only emoticons
    frag_only = {
        "content_offset_seconds": 50.0,
        "commenter": {"name": "FragUser"},
        "message": {
            "fragments": [
                {"text": "custom1", "emoticon": {"emoticon_id": "99"}},
                {"text": " wow ", "emoticon": {}},
                {"text": "custom2", "emoticon": {"emoticon_id": "100"}},
                {"text": "custom3", "emoticon": {"emoticon_id": "101"}},
            ],
        },
    }
    parsed_frag = _extract_generic_chat_message(frag_only)
    assert parsed_frag is not None
    assert parsed_frag["emote_count"] == 3
    assert parsed_frag.get("bits", 0) == 0

    # Plain message stays exact {t, text, author} for backward compatibility
    plain = {
        "content_offset_seconds": 10.0,
        "commenter": {"display_name": "Plain"},
        "message": {"body": "just chatting"},
    }
    assert _extract_generic_chat_message(plain) == {"t": 10.0, "text": "just chatting", "author": "Plain"}

    # Full file load round-trip
    chat_file = tmp_path / "rich.chat.json"
    chat_file.write_text(json.dumps({"comments": [rich_item, plain]}), encoding="utf-8")
    loaded = load_chat_messages(chat_file)
    assert loaded[0] == {"t": 10.0, "text": "just chatting", "author": "Plain"}
    assert loaded[1]["emote_count"] == 2
    assert loaded[1]["bits"] == 500


# ---------------------------------------------------------------------------
# 2. High-precision viral message scoring & robust burst binning
# ---------------------------------------------------------------------------


def test_score_chat_message_emotes_clip_calls_stretched_caps_native_and_bits() -> None:
    # Expanded Twitch/7TV/BTTV tokens present
    for tok in ("icant", "pepelaugh", "pagman", "aware", "despair", "xdd", "cinema", "aintnoway", "😱", "🗣️", "🐐"):
        assert tok in HYPE_EMOTE_TOKENS

    # Clip calls
    for phrase in ("clip", "CLIPIT", "clipped!", "clip that", "someone clip it", "save that"):
        assert _is_clip_call(phrase) is True
        w, hype = _score_chat_message(phrase)
        assert hype is True
        assert w >= 3.5

    assert _is_clip_call("just a paperclip") is False

    # Stretched hype words
    for stretched in ("nooooooo", "wwwwwww", "lmaooooo", "ahahahaha", "brooooo", "wtfffff", "poggggg", "sheeeesh"):
        w, hype = _score_chat_message(stretched)
        assert hype is True, stretched
        assert w >= 2.5, stretched

    # ALL-CAPS shouting (>=4 alpha, >=85% upper)
    w_caps, hype_caps = _score_chat_message("WAIT WHAT HAPPENED")
    assert hype_caps is True
    assert w_caps >= 2.0

    w_short, hype_short = _score_chat_message("GG")
    assert hype_short is False
    assert w_short == 1.0

    # Native Twitch emote density even for unknown custom channel emotes
    w_e1, hype_e1 = _score_chat_message("myChannelEmote", emote_count=1)
    assert hype_e1 is True and w_e1 == 2.5
    w_e3, hype_e3 = _score_chat_message("e1 e2 e3", emote_count=3)
    assert hype_e3 is True and w_e3 >= 3.5

    # Bits / Cheers
    w_b100, hype_b100 = _score_chat_message("nice play", bits=100)
    assert hype_b100 is True and w_b100 >= 2.5
    w_b500, hype_b500 = _score_chat_message("POG", bits=500)
    assert hype_b500 is True and w_b500 > w_b100

    # 1-arg backward compat
    assert _score_chat_message("hello everyone") == (1.0, False)
    assert _score_chat_message("KEKW") == (2.5, True)
    assert _score_chat_message("KEKW POG") == (3.0, True)


def test_compute_chat_bins_anti_spam_dampening_and_diversity() -> None:
    msgs: list[dict[str, Any]] = []
    # Baseline trickle across 20 bins (200s)
    for b in range(20):
        msgs.append({"t": b * 10.0 + 1.0, "author": f"base_{b}", "text": "nice"})

    # Bin 5 (t=50..60): ONE spammer floods 12 KEKW messages
    for k in range(12):
        msgs.append({"t": 50.0 + k * 0.5, "author": "SpamBot99", "text": "KEKW"})

    # Bin 12 (t=120..130): 8 distinct viewers react with hype + 2 clip calls
    for k in range(8):
        text = "CLIP THAT" if k < 2 else "OMFG KEKW POG"
        msgs.append({"t": 120.0 + k * 0.5, "author": f"Viewer_{k}", "text": text})

    bins = compute_chat_bins(msgs, duration=200.0, bin_sec=10.0)
    spam_bin = bins[5]
    real_bin = bins[12]

    # Spammer dampened well below undampened 12 * 2.5 = 30.0 (plus 1.0 baseline)
    assert spam_bin["unique_authors"] == 2  # base_5 + SpamBot99
    assert spam_bin["weighted"] < 12.0

    # Pure single-author spam bin gets harsh diversity penalty
    pure_spam_msgs = [{"t": b * 10.0 + 1.0, "author": f"b_{b}", "text": "hi"} for b in range(15) if b != 5]
    pure_spam_msgs.extend({"t": 50.0 + k * 0.4, "author": "SoloSpammer", "text": "KEKW"} for k in range(12))
    pure_bins = compute_chat_bins(pure_spam_msgs, duration=150.0, bin_sec=10.0)
    assert pure_bins[5]["unique_authors"] == 1
    assert pure_bins[5]["z"] < 1.5

    # Real multi-viewer hype bin decisively crushes spam bin
    assert real_bin["unique_authors"] == 9
    assert real_bin["clip_calls"] == 2
    assert real_bin["hype_ratio"] > 0.8
    assert real_bin["z"] > spam_bin["z"] * 2.5
    assert real_bin["burst_z"] > 3.0


def test_compute_chat_bins_mad_resists_raid_and_burst_z_catches_low_viewer_spike() -> None:
    msgs: list[dict[str, Any]] = []
    # Hour 1 (bins 0..19): high viewer baseline (~10 msgs/bin) + huge raid at bin 3 (120 msgs)
    for b in range(20):
        for k in range(10):
            msgs.append({"t": b * 10.0 + k * 0.5, "author": f"h1_{b}_{k}", "text": "chatting"})
    for k in range(120):
        msgs.append({"t": 30.0 + (k % 9), "author": f"raider_{k}", "text": "RAID HYPE"})

    # Hour 2 (bins 20..35): much lower viewer count (~2 msgs/bin)
    for b in range(20, 36):
        for k in range(2):
            msgs.append({"t": b * 10.0 + k * 1.0, "author": f"h2_{b}_{k}", "text": "chill"})

    # Bin 10 (mid hour 1): real viral moment (20 hype msgs) — must NOT be flattened by 120-msg raid
    for k in range(20):
        msgs.append({"t": 100.0 + (k % 8), "author": f"viral1_{k}", "text": "INSANE KEKW"})

    # Bin 30 (late low-viewer segment): sudden 8-viewer viral burst (w ~ 22) vs local baseline (~2)
    for k in range(8):
        msgs.append({"t": 300.0 + k * 0.6, "author": f"late_viral_{k}", "text": "AINTNOWAY CLIP THAT"})

    bins = compute_chat_bins(msgs, duration=360.0, bin_sec=10.0)
    assert bins[10]["z"] >= 5.0
    # Late low-viewer viral moment caught via local burst_z + clip_calls
    assert bins[30]["burst_z"] >= 5.0
    assert bins[30]["z"] >= 4.0
    assert bins[30]["z"] > bins[25]["z"] + 3.0


# ---------------------------------------------------------------------------
# 3. Reaction-curve snapping, select_chat_spike_windows, synergy & score_windows
# ---------------------------------------------------------------------------


def test_snap_chat_reaction_window_captures_setup_onset_and_payoff_tail() -> None:
    # Contiguous 10s bins from t=0..200s:
    # Baseline z=0.1, onset rises at t=100 (z=2.2), peaks at t=110 (z=6.5), sustained payoff at t=120 (z=3.0), drops at t=130
    chat_bins = []
    for i in range(20):
        t = i * 10.0
        z = 0.1
        if i == 10:
            z = 2.2
        elif i == 11:
            z = 6.5
        elif i == 12:
            z = 3.0
        chat_bins.append({"t": t, "count": 20 if z > 1 else 2, "weighted": 40.0 if z > 1 else 2.0, "hype_count": 8 if z > 1 else 0, "z": z, "burst_z": z})

    start, end = _snap_chat_reaction_window(
        peak_idx=11,
        chat_bins=chat_bins,
        bin_sec=10.0,
        duration=200.0,
        clip_len=30.0,
        pre_roll=20.0,
        lag=3.0,
        min_dur=15.0,
        max_dur=55.0,
    )
    # Must start BEFORE onset (t=100) minus lag so setup before punchline is included
    assert start <= 90.0
    # Must extend through sustained payoff tail past peak (t=110) into bin t=120
    assert end >= 125.0
    assert 15.0 <= (end - start) <= 55.0


def test_select_chat_spike_windows_sentence_snapping_and_audio_words_breakdown() -> None:
    chat_bins = []
    for i in range(25):
        t = i * 10.0
        z = 0.2
        clip_calls = 0
        if i == 9:
            z = 2.5
        elif i == 10:
            z = 7.0
            clip_calls = 3
        elif i == 11:
            z = 3.2
        chat_bins.append({
            "t": t,
            "count": 25 if z > 1 else 2,
            "weighted": 60.0 if z > 1 else 2.0,
            "hype_count": 12 if z > 1 else 0,
            "unique_authors": 15 if z > 1 else 2,
            "clip_calls": clip_calls,
            "burst_z": z,
            "z": z,
        })

    audio_bins = [
        {"t": float(t), "db": -4.0 if 90 <= t <= 110 else -32.0, "centroid": 2200.0 if 90 <= t <= 110 else 800.0}
        for t in range(250)
    ]
    words = [
        WordTiming(74.8, 75.2, "Watch", 0.99),
        WordTiming(75.3, 75.8, "this!", 0.99),
        WordTiming(94.0, 94.4, "no", 0.99),
        WordTiming(94.5, 94.9, "way", 0.99),
        WordTiming(95.0, 95.5, "clutch!", 0.99),
        WordTiming(117.0, 117.6, "insane.", 0.99),
    ]

    cands = select_chat_spike_windows(
        chat_bins=chat_bins,
        duration=250.0,
        clip_len=30.0,
        pre_roll=20.0,
        top_k=1,
        bin_sec=10.0,
        min_gap_sec=30.0,
        chat_reaction_lag_sec=3.0,
        audio_bins=audio_bins,
        words=words,
        scenes=[74.8, 117.6],
        min_duration_sec=15.0,
        max_duration_sec=55.0,
        snap_to_sentence=True,
    )
    assert len(cands) == 1
    c = cands[0]
    # Start snapped cleanly to setup anchor 74.8 and end snapped cleanly to sentence end 117.6
    assert c.start == pytest.approx(74.8)
    assert c.end == pytest.approx(117.6)
    assert c.score_breakdown["energy"] > 50.0
    assert c.score_breakdown["chat"] > 70.0
    assert c.score_breakdown["chat"] < 100.0
    assert c.score_breakdown["hook"] > 0.0
    assert c.score_breakdown["virality"] > 70.0


def test_compute_score_breakdown_synergy_bonus_and_chat_rich_signals() -> None:
    # Strong chat + strong audio + strong hook gets synergy bonus (capped at +12, clamped <= 100)
    chat_bins_strong = [
        {"t": 0.0, "count": 2, "weighted": 2.0, "hype_count": 0, "unique_authors": 2, "clip_calls": 0, "burst_z": 0.0, "z": 0.0},
        {"t": 10.0, "count": 15, "weighted": 36.0, "hype_count": 10, "unique_authors": 12, "clip_calls": 2, "burst_z": 12.0, "z": 12.0},
    ]
    audio_strong = [{"t": float(t), "db": -5.0 if 10 <= t <= 20 else -34.0} for t in range(40)]
    audio_flat = [{"t": float(t), "db": -30.0} for t in range(40)]
    words_strong = [
        WordTiming(10.5, 10.9, "no", 0.99),
        WordTiming(11.0, 11.4, "way", 0.99),
        WordTiming(11.5, 11.9, "clutch", 0.99),
        WordTiming(12.0, 12.4, "insane", 0.99),
        WordTiming(12.5, 12.9, "play", 0.99),
        WordTiming(13.0, 13.4, "ever", 0.99),
    ]

    bd_synergy = _compute_score_breakdown(
        start=10.0,
        end=25.0,
        audio_bins=audio_strong,
        chat_bins=chat_bins_strong,
        words=words_strong,
    )
    bd_no_audio_synergy = _compute_score_breakdown(
        start=10.0,
        end=25.0,
        audio_bins=audio_flat,
        chat_bins=chat_bins_strong,
        words=None,
    )
    assert 80.0 <= bd_synergy["chat"] < 100.0
    assert bd_synergy["energy"] >= 50.0
    assert bd_synergy["hook"] >= 50.0
    assert bd_synergy["virality"] <= 100.0
    assert bd_synergy["virality"] > bd_no_audio_synergy["virality"]

    # Verify synergy actually boosts above weighted average when chat>=55 and energy>=50
    bd_pair = _compute_score_breakdown(
        start=10.0,
        end=25.0,
        audio_bins=audio_strong,
        chat_bins=[
            {"t": 0.0, "count": 1, "weighted": 1.0, "hype_count": 0, "z": 0.0},
            {"t": 10.0, "count": 12, "weighted": 28.0, "hype_count": 5, "z": 6.0},
        ],
        words=None,
    )
    expected_base = 0.5 * bd_pair["energy"] + 0.5 * bd_pair["chat"]
    assert bd_pair["chat"] >= 55.0
    assert bd_pair["energy"] >= 50.0
    assert bd_pair["virality"] > expected_base
    assert bd_pair["virality"] <= min(100.0, expected_base + 12.1)

    # Burst_z alone lifts chat score even when global z is low
    bd_burst = _compute_score_breakdown(
        start=10.0,
        end=25.0,
        audio_bins=None,
        chat_bins=[
            {"t": 0.0, "count": 10, "weighted": 10.0, "hype_count": 0, "z": 0.0, "burst_z": 0.0},
            {"t": 10.0, "count": 12, "weighted": 28.0, "hype_count": 6, "unique_authors": 9, "clip_calls": 2, "z": 0.5, "burst_z": 12.0},
        ],
        words=None,
    )
    assert bd_burst["chat"] >= 75.0
    assert bd_burst["chat"] < 100.0


def test_score_windows_sustained_burst_and_clip_calls_beat_isolated_blip() -> None:
    duration = 240.0
    flat_audio = [{"t": float(t), "db": -32.0, "centroid": 900.0} for t in range(int(duration))]
    chat_bins = []
    for i in range(24):
        t = i * 10.0
        z = 0.0
        burst_z = 0.0
        clip_calls = 0
        hype = 0
        cnt = 1
        w = 1.0
        if i == 5:
            # Isolated 1-bin blip at t=50
            z = 2.6
            burst_z = 2.6
            cnt = 10
            w = 20.0
            hype = 4
        elif i in (15, 16):
            # Sustained 2-bin viral wave + clip calls + local burst at t=150..170
            z = 2.2
            burst_z = 3.6
            clip_calls = 2 if i == 16 else 1
            cnt = 12
            w = 28.0
            hype = 8
        chat_bins.append({
            "t": t,
            "count": cnt,
            "weighted": w,
            "hype_count": hype,
            "unique_authors": cnt,
            "clip_calls": clip_calls,
            "burst_z": burst_z,
            "z": z,
        })

    det = DetectionConfig(
        max_clips=1,
        min_duration_sec=20.0,
        max_duration_sec=35.0,
        pre_padding_sec=0.0,
        post_padding_sec=0.0,
        min_gap_sec=30.0,
        weights=WeightsConfig(audio_zscore=0.20, chat_velocity=0.60, transcript_hooks=0.20),
        snap_to_sentence=False,
    )
    clips = score_windows(
        duration=duration,
        scenes=[],
        audio_bins=flat_audio,
        words=[],
        chat_bins=chat_bins,
        chat_bin_sec=10.0,
        clip_len=25.0,
        top_k=1,
        detection=det,
    )
    assert len(clips) == 1
    # Sustained burst + clip_calls wave around t=150..170 beats isolated blip at t=50
    assert clips[0].start >= 135.0
    assert clips[0].end <= 185.0


# ---------------------------------------------------------------------------
# 4. Adversarial review & live Twitch VOD QA regression fixes
# ---------------------------------------------------------------------------


def test_extract_chat_streamer_metadata_header_only_large_file_and_ndjson_fast_exit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Build a >128KB TwitchDownloaderCLI v1.56 JSON file
    huge_padding = ", ".join(
        f'{{"content_offset_seconds":{i},"commenter":null,"message":{{"body":"chat {i}","emoticons":null}}}}'
        for i in range(2000)
    )
    large_streamer = tmp_path / "moist.chat.json"
    large_streamer.write_text(
        '{"FileInfo":{"Version":{"Major":1,"Minor":56,"Patch":0}},"streamer":{"name":"moistcr1tikal","id":71092938},'
        '"video":{"title":"Live","id":"2943959037","user_name":"moistcr1tikal"},"comments":['
        + huge_padding
        + "]}",
        encoding="utf-8",
    )
    assert large_streamer.stat().st_size > 128_000

    large_video_only = tmp_path / "jynxzi.chat.json"
    large_video_only.write_text(
        '{"FileInfo":{"Version":{"Major":1,"Minor":56,"Patch":0}},'
        '"video":{"title":"Ranked","id":"2948173299","user_name":"Jynxzi"},"comments":['
        + huge_padding
        + "]}",
        encoding="utf-8",
    )
    assert large_video_only.stat().st_size > 128_000

    yt_live = tmp_path / "huge.live_chat.json"
    yt_live.write_text('{"replayChatItemAction":{}}\n' * 5000, encoding="utf-8")

    ndjson_chat_ext = tmp_path / "disguised.chat.json"
    ndjson_chat_ext.write_text('{"replayChatItemAction":{"videoOffsetTimeMsec":"1000"}}\n' * 3000, encoding="utf-8")

    # Ensure Path.read_text is NEVER invoked on large files or .live_chat.json
    orig_read_text = Path.read_text

    def _forbid_read_text(self: Path, *args: Any, **kwargs: Any) -> str:
        raise AssertionError(f"read_text() must not be called on {self}")

    monkeypatch.setattr(Path, "read_text", _forbid_read_text)

    # Track read() sizes and ensure .live_chat.json is never even opened
    orig_open = Path.open
    opened_names: list[str] = []
    read_sizes: list[int] = []

    class _CountingReader:
        def __init__(self, fh: Any) -> None:
            self._fh = fh

        def read(self, n: int = -1) -> str:
            read_sizes.append(n)
            return self._fh.read(n)

        def __enter__(self) -> _CountingReader:
            return self

        def __exit__(self, *exc: Any) -> bool:
            self._fh.close()
            return False

    def _spy_open(self: Path, *args: Any, **kwargs: Any) -> Any:
        opened_names.append(self.name)
        return _CountingReader(orig_open(self, *args, **kwargs))

    monkeypatch.setattr(Path, "open", _spy_open)

    assert extract_chat_streamer_metadata(yt_live) == {}
    assert yt_live.name not in opened_names

    assert extract_chat_streamer_metadata(large_streamer) == {"channel": "moistcr1tikal", "platform": "twitch"}
    assert extract_chat_streamer_metadata(large_video_only) == {"channel": "Jynxzi", "platform": "twitch"}
    assert extract_chat_streamer_metadata(ndjson_chat_ext) == {}
    assert read_sizes and all(0 < sz <= 16384 for sz in read_sizes)
    monkeypatch.setattr(Path, "read_text", orig_read_text)


def test_signoff_detection_outro_dampening_and_stretched_hype_variants() -> None:
    signoff_phrases = [
        "goodnight",
        "good night",
        "GN",
        "gnite everyone",
        "sleep well!",
        "thanks for the stream",
        "ty for the stream!",
        "thank you for the stream!!!",
        "good stream",
        "great stream today",
        "see ya",
        "cya tomorrow",
        "bye everyone",
        "night everyone",
        "night chat",
        "sognight",
        "GOODNIGHT EVERYONE!!!",
    ]
    for phrase in signoff_phrases:
        assert _is_signoff_message(phrase) is True, phrase
        w, is_hype = _score_chat_message(phrase)
        assert w == pytest.approx(0.25), phrase
        assert is_hype is False, phrase

    # Word-boundary guard: substrings like "gn" inside "design"/"ignoring" are NOT sign-offs
    for normal in ("nice design", "stop ignoring chat", "nah"):
        assert _is_signoff_message(normal) is False, normal
        w, is_hype = _score_chat_message(normal)
        assert w == pytest.approx(1.0), normal
        assert is_hype is False, normal

    # Expanded stretched hype regex: nahhh / naaaah / wtff / bruuuhh / bruuuuh
    for stretched in ("nahhh", "naah", "naaaah", "naaahhh", "wtff", "wttff", "bruhh", "bruuuhh", "bruuuuh"):
        w, is_hype = _score_chat_message(stretched)
        assert is_hype is True, stretched
        assert w >= 2.5, stretched

    # Outro sign-off ratio >= 0.25 in final 90s dampens; mid-stream 0.30 does not; mid-stream >= 0.45 does
    msgs: list[dict[str, Any]] = []
    for b in range(30):
        msgs.append({"t": b * 10.0 + 1.0, "author": f"base_{b}", "text": "chilling"})
    # Mid-stream bin 5 (t=50, NOT in final 90s of 300s): 3/10 signoff (0.30) + 7 hype -> NOT dampened
    for k in range(3):
        msgs.append({"t": 50.0 + k * 0.5, "author": f"ms_so_{k}", "text": "goodnight"})
    for k in range(6):
        msgs.append({"t": 53.0 + k * 0.5, "author": f"ms_hy_{k}", "text": "KEKW POG"})
    # Mid-stream bin 10 (t=100): 6/10 signoff (0.60 >= 0.45) -> dampened
    for k in range(6):
        msgs.append({"t": 100.0 + k * 0.5, "author": f"m2_so_{k}", "text": "goodnight everyone"})
    for k in range(3):
        msgs.append({"t": 104.0 + k * 0.5, "author": f"m2_hy_{k}", "text": "love you"})
    # Outro bin 28 (t=280, in final 90s of 300s): 4/11 signoff (~0.36 >= 0.25) -> dampened
    for k in range(4):
        msgs.append({"t": 280.0 + k * 0.5, "author": f"out_so_{k}", "text": "thanks for the stream"})
    for k in range(6):
        msgs.append({"t": 283.0 + k * 0.5, "author": f"out_hy_{k}", "text": "KEKW POG"})

    bins = compute_chat_bins(msgs, duration=300.0, bin_sec=10.0)
    assert bins[5]["signoff_count"] == 3
    assert bins[5]["signoff_ratio"] == pytest.approx(0.3, abs=0.01)
    assert bins[10]["signoff_ratio"] >= 0.45
    assert bins[28]["signoff_ratio"] >= 0.25
    # Bin 5 and bin 28 have the exact same 6 hype messages + sign-offs, yet outro bin 28 is dampened ~5x
    assert bins[5]["z"] > bins[28]["z"] * 3.5
    assert bins[10]["z"] < 1.0


def test_compute_chat_bins_global_scale_floor_and_single_author_monotonicity() -> None:
    # Tight fractional baseline (alternating 1.0 and 1.25 -> tiny MAD) must NOT blow up a 2-msg quiet bin
    msgs = [
        {"t": b * 10.0 + 1.0, "author": f"u_{b}", "text": "hi"}
        for b in range(20)
    ]
    msgs.append({"t": 50.0 + 2.0, "author": "extra_a", "text": "cool"})
    bins = compute_chat_bins(msgs, duration=200.0, bin_sec=10.0)
    # Only +1.0 weighted above median 1.0 -> with global_scale >= 2.0, z <= 0.5 (not blown up!)
    assert bins[5]["z"] <= 0.6

    # Single-author monotonicity: 2 messages from 1 author must NOT score lower than 1 message from 1 author
    mono_msgs = [
        {"t": b * 10.0 + 1.0, "author": f"base_{b}", "text": "ok"}
        for b in range(15)
        if b not in (4, 8, 12)
    ]
    # Bin 4: 1 hype msg from 1 author (diversity=0.50)
    mono_msgs.append({"t": 41.0, "author": "Solo1", "text": "KEKW"})
    # Bin 8: 2 hype msgs from 1 author (diversity=0.35, higher weighted)
    mono_msgs.append({"t": 81.0, "author": "Solo2", "text": "KEKW"})
    mono_msgs.append({"t": 82.0, "author": "Solo2", "text": "KEKW"})
    # Bin 12: 2 hype msgs from 2 distinct authors (diversity=1.0)
    mono_msgs.append({"t": 121.0, "author": "ViewerA", "text": "KEKW"})
    mono_msgs.append({"t": 122.0, "author": "ViewerB", "text": "KEKW"})

    mono_bins = compute_chat_bins(mono_msgs, duration=150.0, bin_sec=10.0)
    assert mono_bins[8]["z"] >= mono_bins[4]["z"]
    assert mono_bins[12]["z"] > mono_bins[8]["z"] * 2.0


def test_realistic_twitch_v156_schema_outro_suppression_non_saturation_and_top1_matches_top5(
    tmp_path: Path,
) -> None:
    # Realistic TwitchDownloaderCLI v1.56 schema: FileInfo, streamer.name, commenter: null, emoticon: null
    comments: list[dict[str, Any]] = []
    duration = 1200.0  # 20-min VOD (120 x 10s bins)

    # Steady baseline: 2 chatters per 10s bin across the entire stream (including occasional null commenter)
    for b in range(120):
        t = b * 10.0 + 1.0
        comments.append({
            "content_offset_seconds": t,
            "commenter": None if b % 10 == 0 else {"display_name": f"lurker_{b}"},
            "message": {
                "body": "watching",
                "emoticons": None,
                "fragments": [{"text": "watching", "emoticon": None}],
                "bits_spent": 0,
            },
        })

    # 5 genuine comedy/viral spikes of distinct intensity (strongest placed LATE at t=920s!)
    spike_specs = [
        (160.0, 14, "KEKW LMAO", 0),
        (340.0, 22, "ICANT OMEGALUL 💀", 1),
        (520.0, 32, "AINTNOWAY KEKW POG", 2),
        (710.0, 48, "LMAOOOOO CLIP THAT 💀", 3),
        (920.0, 75, "NOOOOOO CLIP IT OMEGALUL 💀🔥", 5),
    ]
    for spike_t, n_msgs, body, n_clip in spike_specs:
        for k in range(n_msgs):
            text = "CLIP THAT LMAOOO" if k < n_clip else body
            comments.append({
                "content_offset_seconds": spike_t + (k % 8) * 0.9,
                "commenter": {"display_name": f"fan_{int(spike_t)}_{k}"},
                "message": {
                    "body": text,
                    "emoticons": [{"_id": "25", "begin": 0, "end": 4}],
                    "fragments": [{"text": text, "emoticon": {"emoticon_id": "25"}}],
                    "bits_spent": 0,
                },
            })

    # Massive stream sign-off outro burst in the final 30s (t=1170..1195): 90 viewers saying goodbye!
    outro_texts = [
        "goodnight everyone",
        "thanks for the stream!",
        "gn chat",
        "ty for the stream",
        "great stream",
        "sognight",
        "bye everyone",
        "cya tomorrow",
        "sleep well",
        "love you charlie",
    ]
    for k in range(90):
        comments.append({
            "content_offset_seconds": 1170.0 + (k % 25) * 0.9,
            "commenter": {"display_name": f"outro_{k}"},
            "message": {
                "body": outro_texts[k % len(outro_texts)],
                "emoticons": None,
                "fragments": [{"text": outro_texts[k % len(outro_texts)], "emoticon": None}],
                "bits_spent": 0,
            },
        })

    chat_file = tmp_path / "moist_2943959037.chat.json"
    payload = {
        "FileInfo": {"Version": {"Major": 1, "Minor": 56, "Patch": 0}},
        "streamer": {"name": "moistcr1tikal", "id": 71092938},
        "video": {"title": "Huge Drama", "id": "2943959037", "user_name": "moistcr1tikal"},
        "comments": comments,
    }
    chat_file.write_text(json.dumps(payload), encoding="utf-8")

    assert extract_chat_streamer_metadata(chat_file) == {"channel": "moistcr1tikal", "platform": "twitch"}
    loaded = load_chat_messages(chat_file)
    assert len(loaded) == len(comments)
    bins = compute_chat_bins(loaded, duration=duration, bin_sec=10.0)

    top5 = select_chat_spike_windows(
        chat_bins=bins,
        duration=duration,
        clip_len=30.0,
        pre_roll=20.0,
        top_k=5,
        bin_sec=10.0,
        min_gap_sec=30.0,
    )
    top1 = select_chat_spike_windows(
        chat_bins=bins,
        duration=duration,
        clip_len=30.0,
        pre_roll=20.0,
        top_k=1,
        bin_sec=10.0,
        min_gap_sec=30.0,
    )
    assert len(top5) == 5
    assert len(top1) == 1

    # Sign-off outro (t >= 1110) must NOT steal any Top-5 slot
    assert all(c.end < 1110.0 for c in top5)

    # Non-saturating virality: all 5 clips strictly < 100.0, >= 45.0, and cleanly separated
    ranked_dicts = apply_virality_highlights(
        [{"start": c.start, "end": c.end, "peak": c.peak, "score": c.score, "score_breakdown": c.score_breakdown} for c in top5],
        highlight_top_k=5,
    )
    ranked_cands = rank_and_highlight_candidates(top5, highlight_top_k=5)
    virs = [r["virality"] for r in ranked_dicts]
    assert all(45.0 <= v < 100.0 for v in virs)
    assert len(set(virs)) == 5  # zero 100.0 ties!
    assert virs == sorted(virs, reverse=True)

    # #1 from detect --top 5 MUST match run --top 1 (strongest late spike around t=920s)
    assert ranked_dicts[0]["start"] == pytest.approx(top1[0].start)
    assert ranked_dicts[0]["end"] == pytest.approx(top1[0].end)
    assert ranked_cands[0].start == pytest.approx(top1[0].start)
    assert top1[0].start <= 920.0 <= top1[0].end + 10.0


def test_non_saturating_curve_non_contiguous_eff_clip_len_and_duration_none_forward_snap() -> None:
    # Smooth eff_cz / (eff_cz + 3.0) curve separates 3, 6, 12, 24, 60 cleanly without 100.0 ties
    scores = []
    for cz in (3.0, 6.0, 12.0, 24.0, 60.0):
        bd = _compute_score_breakdown(
            start=10.0,
            end=25.0,
            audio_bins=None,
            chat_bins=[
                {"t": 0.0, "count": 2, "weighted": 2.0, "hype_count": 0, "unique_authors": 2, "clip_calls": 0, "z": 0.0},
                {"t": 10.0, "count": 40, "weighted": 100.0, "hype_count": 15, "unique_authors": 20, "clip_calls": 3, "z": cz},
            ],
            words=None,
        )
        scores.append(bd["chat"])
    assert all(45.0 <= s < 100.0 for s in scores)
    assert scores == sorted(scores)
    assert len(set(scores)) == 5

    # Non-contiguous fallback in _snap_chat_reaction_window respects min_dur/max_dur via eff_clip_len
    sparse_bins = [
        {"t": 100.0, "count": 30, "weighted": 60.0, "hype_count": 10, "z": 6.0},
        {"t": 300.0, "count": 25, "weighted": 50.0, "hype_count": 8, "z": 5.0},
    ]
    s_hi, e_hi = _snap_chat_reaction_window(
        peak_idx=0,
        chat_bins=sparse_bins,
        bin_sec=10.0,
        duration=400.0,
        clip_len=90.0,
        pre_roll=20.0,
        lag=3.0,
        min_dur=15.0,
        max_dur=55.0,
    )
    assert (e_hi - s_hi) == pytest.approx(55.0)

    s_lo, e_lo = _snap_chat_reaction_window(
        peak_idx=0,
        chat_bins=sparse_bins,
        bin_sec=10.0,
        duration=400.0,
        clip_len=5.0,
        pre_roll=20.0,
        lag=3.0,
        min_dur=15.0,
        max_dur=55.0,
    )
    assert (e_lo - s_lo) == pytest.approx(15.0)

    # duration=None forward sentence-end snapping in select_chat_spike_windows must NOT clamp end back
    # Spike at t=100 -> lag=3 -> spike_t=97 -> start=77, end=107 -> forward sentence end anchor at 107.9!
    words = [
        WordTiming(76.6, 77.2, "Wait.", 0.99),
        WordTiming(106.8, 107.9, "boom!", 0.99),
    ]
    cands_no_dur = select_chat_spike_windows(
        chat_bins=[{"t": 100.0, "count": 30, "weighted": 70.0, "hype_count": 10, "z": 8.0}],
        duration=None,
        clip_len=30.0,
        pre_roll=20.0,
        top_k=1,
        bin_sec=10.0,
        chat_reaction_lag_sec=3.0,
        words=words,
        min_duration_sec=15.0,
        max_duration_sec=55.0,
        snap_to_sentence=True,
    )
    assert len(cands_no_dur) == 1
    assert cands_no_dur[0].end == pytest.approx(107.9)
    assert cands_no_dur[0].score == pytest.approx(8.0)
