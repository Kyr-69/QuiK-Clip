"""Deterministic Phase 1 pipeline tests (zero network, zero GPU)."""

from __future__ import annotations

import asyncio
import json
import math
import threading
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

import pytest

import dropzone_clipper.mcp_server as mcp_mod
import dropzone_clipper.pipeline as pipeline_mod
import dropzone_clipper.publish_kit as publish_kit_mod
from dropzone_clipper import build_cli_overrides, build_parser
from dropzone_clipper.config import CaptionsConfig, Config, DetectionConfig, QueueConfig
from dropzone_clipper.publish_kit import write_fcpxml
from dropzone_clipper.queue import JobQueue
from dropzone_clipper.reframe import build_punch_zoom_keyframes
from dropzone_clipper.render import (
    SAFE_ZONE_PROFILES,
    resolve_caption_config,
    resolve_safe_zone_cutout_xy,
    write_ass_captions,
)
from dropzone_clipper.selector import detect_voice_bookmarks, score_windows
from dropzone_clipper.signals import VideoMeta, WordTiming, compute_chat_bins, load_chat_messages
from dropzone_clipper.ui_server import create_ui_server, shutdown_ui_server


def _call_mcp_tool(server: Any, name: str, args: dict[str, Any]) -> Any:
    async def _run() -> Any:
        res = await server.call_tool(name, args)
        if hasattr(res, "structured_content") and res.structured_content is not None:
            return res.structured_content
        if isinstance(res, tuple) and len(res) == 2 and isinstance(res[1], dict):
            return res[1]
        return res

    return asyncio.run(_run())


# ---------------------------------------------------------------------------
# 1. Emote-weighted chat & bot filtering (signals.py)
# ---------------------------------------------------------------------------


def test_load_chat_messages_all_supported_formats(tmp_path: Path) -> None:
    # TwitchDownloader JSON ("comments")
    twitch_path = tmp_path / "vod.chat.json"
    twitch_path.write_text(
        json.dumps(
            {
                "comments": [
                    {
                        "content_offset_seconds": 12.5,
                        "commenter": {"display_name": "ViewerA"},
                        "message": {"body": "KEKW no way"},
                    },
                    {
                        "content_offset_seconds": 4.0,
                        "commenter": {"name": "Nightbot"},
                        "message": {"fragments": [{"text": "Follow the channel"}]},
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    tw_msgs = load_chat_messages(twitch_path)
    assert [m["t"] for m in tw_msgs] == [4.0, 12.5]
    assert tw_msgs[0] == {"t": 4.0, "text": "Follow the channel", "author": "Nightbot"}
    assert tw_msgs[1] == {"t": 12.5, "text": "KEKW no way", "author": "ViewerA"}

    # yt-dlp .live_chat.json NDJSON
    yt_path = tmp_path / "vod.live_chat.json"
    ndjson_lines = [
        json.dumps(
            {
                "replayChatItemAction": {
                    "videoOffsetTimeMsec": "25500",
                    "actions": [
                        {
                            "addChatItemAction": {
                                "item": {
                                    "liveChatTextMessageRenderer": {
                                        "authorName": {"simpleText": "YTUser"},
                                        "message": {
                                            "runs": [
                                                {"text": "POG "},
                                                {"emoji": {"emojiId": "💀", "shortcuts": [":skull:"]}},
                                            ]
                                        },
                                    }
                                }
                            }
                        }
                    ],
                }
            }
        ),
        json.dumps(
            {
                "replayChatItemAction": {
                    "videoOffsetTimeMsec": "8000",
                    "actions": [
                        {
                            "addChatItemAction": {
                                "item": {
                                    "liveChatTextMessageRenderer": {
                                        "authorName": {"simpleText": "StreamElements"},
                                        "message": {"runs": [{"text": "!discord"}]},
                                    }
                                }
                            }
                        }
                    ],
                }
            }
        ),
    ]
    yt_path.write_text("\n".join(ndjson_lines) + "\n", encoding="utf-8")
    yt_msgs = load_chat_messages(yt_path)
    assert len(yt_msgs) == 2
    assert yt_msgs[0] == {"t": 8.0, "text": "!discord", "author": "StreamElements"}
    assert yt_msgs[1] == {"t": 25.5, "text": "POG 💀", "author": "YTUser"}

    # Generic JSON array (dicts + bare numeric timestamps)
    gen_path = tmp_path / "generic.json"
    gen_path.write_text(
        json.dumps(
            [
                {"t": 15.0, "text": "WHAT!!!", "author": "Chatter"},
                3.5,
                {"offset": 9.0, "text": "nice", "user": "Fan"},
            ]
        ),
        encoding="utf-8",
    )
    gen_msgs = load_chat_messages(gen_path)
    assert gen_msgs == [
        {"t": 3.5, "text": "", "author": ""},
        {"t": 9.0, "text": "nice", "author": "Fan"},
        {"t": 15.0, "text": "WHAT!!!", "author": "Chatter"},
    ]


def test_compute_chat_bins_bot_filtering_hype_weighting_and_float_compat() -> None:
    messages = [
        # Filtered bots and !commands in bin 0
        {"t": 1.0, "author": "Nightbot", "text": "KEKW spam from bot"},
        {"t": 2.0, "author": "StreamElements", "text": "POG raid alert"},
        {"t": 3.0, "author": "Human1", "text": "!uptime"},
        # Valid non-hype message in bin 0 -> weight 1.0
        {"t": 4.0, "author": "Human2", "text": "hello everyone"},
        # Single-hit hype tokens -> weight 2.5 each (KEKW, 💀, !!!)
        {"t": 11.0, "author": "Human3", "text": "KEKW"},
        {"t": 12.0, "author": "Human4", "text": "nah 💀"},
        {"t": 13.0, "author": "Human5", "text": "NO WAY!!!"},
        # Multi-hit hype token (KEKW + POG) -> weight 3.0
        {"t": 14.0, "author": "Human6", "text": "KEKW POG"},
    ]
    bins = compute_chat_bins(messages, duration=30.0, bin_sec=10.0)
    assert len(bins) == 3

    # Bin 0: bots & !commands dropped; only 1 normal message survives
    assert bins[0]["count"] == 1
    assert bins[0]["hype_count"] == 0
    assert bins[0]["weighted"] == pytest.approx(1.0)

    # Bin 1: 3 x 2.5 + 1 x 3.0 = 10.5 weighted, 4 hype messages
    assert bins[1]["count"] == 4
    assert bins[1]["hype_count"] == 4
    assert bins[1]["weighted"] == pytest.approx(10.5)
    assert bins[1]["z"] > bins[0]["z"]

    # Bin 2: empty
    assert bins[2]["count"] == 0
    assert bins[2]["hype_count"] == 0
    assert bins[2]["weighted"] == pytest.approx(0.0)

    # Backward compatibility with raw list[float]
    float_bins = compute_chat_bins([2.0, 5.0, 12.0, 15.0, 18.0], duration=30.0, bin_sec=10.0)
    assert [b["count"] for b in float_bins] == [2, 3, 0]
    assert [b["weighted"] for b in float_bins] == [2.0, 3.0, 0.0]
    assert [b["hype_count"] for b in float_bins] == [0, 0, 0]


# ---------------------------------------------------------------------------
# 2. Voice-triggered "Clip It!" bookmarks & Virality Score breakdown (selector.py)
# ---------------------------------------------------------------------------


def test_detect_voice_bookmarks_anchors_min_gap_and_breakdown() -> None:
    words = [
        WordTiming(38.0, 38.4, "yo", 0.99),
        WordTiming(38.5, 39.1, "Clip", 0.99),
        WordTiming(39.2, 40.0, "that!", 0.99),
        # Second trigger only 15s later -> suppressed by min_gap_sec=30.0
        WordTiming(54.0, 54.4, "clip", 0.99),
        WordTiming(54.5, 55.0, "it,", 0.99),
        # Third trigger 50s after first -> accepted
        WordTiming(89.0, 89.4, "CLIP", 0.99),
        WordTiming(89.5, 90.0, "IT!", 0.99),
    ]
    bookmarks = detect_voice_bookmarks(
        words=words,
        duration=150.0,
        pre_roll_sec=20.0,
        post_roll_sec=4.0,
        min_gap_sec=30.0,
        snap_to_sentence=False,
    )
    assert len(bookmarks) == 2

    bm1, bm2 = bookmarks
    assert bm1.start == pytest.approx(20.0)
    assert bm1.end == pytest.approx(44.0)
    assert bm1.reason == "voice_bookmark"
    assert bm1.score_breakdown["voice_bookmark"] == 100.0

    assert bm2.start == pytest.approx(70.0)
    assert bm2.end == pytest.approx(94.0)
    assert bm2.reason == "voice_bookmark"
    assert bm2.score_breakdown["voice_bookmark"] == 100.0


def test_score_windows_prioritizes_voice_bookmarks_and_attaches_breakdown() -> None:
    duration = 180.0
    # Flat audio everywhere except a massive spike around t=140..150s
    audio_bins = [
        {"t": float(t), "db": -4.0 if 140 <= t <= 150 else -32.0, "centroid": 2200.0 if 140 <= t <= 150 else 800.0}
        for t in range(int(duration))
    ]
    chat_bins = compute_chat_bins(
        [
            {"t": 142.0, "author": "A", "text": "KEKW POG"},
            {"t": 143.0, "author": "B", "text": "CLUTCH!!!"},
            {"t": 144.0, "author": "C", "text": "💀🔥"},
            {"t": 145.0, "author": "D", "text": "INSANE POG"},
        ],
        duration=duration,
        bin_sec=10.0,
    )
    words = [
        # Quiet voice bookmark around t=40s (no audio/chat spike here)
        WordTiming(39.0, 39.5, "clip", 0.98),
        WordTiming(39.6, 40.0, "that", 0.98),
        # High-energy speech at t=140s
        WordTiming(140.0, 140.4, "no", 0.99),
        WordTiming(140.5, 140.9, "way", 0.99),
        WordTiming(141.0, 141.5, "clutch", 0.99),
    ]
    det_cfg = DetectionConfig(min_gap_sec=20.0, snap_to_sentence=False)

    # With top_k=1, voice bookmark must win over the louder normal window at t=140s
    top1 = score_windows(
        duration=duration,
        scenes=[],
        audio_bins=audio_bins,
        words=words,
        chat_bins=chat_bins,
        clip_len=30.0,
        top_k=1,
        detection=det_cfg,
    )
    assert len(top1) == 1
    assert top1[0].reason == "voice_bookmark"
    assert top1[0].score_breakdown["voice_bookmark"] == 100.0

    # With top_k=2, both voice bookmark and normal window get complete 0-100 breakdowns
    top2 = score_windows(
        duration=duration,
        scenes=[],
        audio_bins=audio_bins,
        words=words,
        chat_bins=chat_bins,
        clip_len=30.0,
        top_k=2,
        detection=det_cfg,
    )
    assert len(top2) == 2
    expected_keys = {"virality", "energy", "hook", "chat", "voice_bookmark"}
    for cand in top2:
        assert expected_keys.issubset(cand.score_breakdown.keys())
        for key in expected_keys:
            assert 0.0 <= cand.score_breakdown[key] <= 100.0

    normal = next(c for c in top2 if c.reason != "voice_bookmark")
    assert normal.score_breakdown["voice_bookmark"] == 0.0
    assert normal.score_breakdown["energy"] > 0.0
    assert normal.score_breakdown["chat"] > 0.0


# ---------------------------------------------------------------------------
# 3. Audio-peak punch-in zoom keyframes (reframe.py)
# ---------------------------------------------------------------------------


def test_build_punch_zoom_keyframes_flat_audio_returns_empty() -> None:
    flat_bins = [{"t": float(t), "db": -25.0} for t in range(20)]
    assert build_punch_zoom_keyframes(duration=20.0, audio_bins=flat_bins) == []


def test_build_punch_zoom_keyframes_left_skewed_silence_outliers() -> None:
    # Realistic stream clip: ~-22 dB speech median, deep -81 dB silent pauses, and -15 dB peaks
    dbs = [
        -81.0, -23.0, -21.8, -22.5, -21.2, -15.3, -22.0, -81.0, -23.1, -22.4,
        -21.5, -22.8, -20.9, -15.1, -22.2, -81.0, -23.4, -21.9, -22.1, -22.6,
        -21.7, -15.5, -22.3, -81.0, -22.0,
    ]
    bins = [{"t": float(i), "db": db} for i, db in enumerate(dbs)]
    kfs = build_punch_zoom_keyframes(
        duration=25.0,
        audio_bins=bins,
        peak_zoom=1.14,
        max_zooms=3,
        min_gap_sec=5.0,
        output_fps=30,
    )
    assert kfs
    peak_starts = [
        t for i, (t, z) in enumerate(kfs)
        if abs(z - 1.14) < 1e-4 and (i == 0 or kfs[i - 1][1] < 1.14 - 1e-4)
    ]
    assert 1 <= len(peak_starts) <= 3
    assert set(round(t) for t in peak_starts).issubset({5, 13, 21})

    # Flat audio still produces no zooms
    assert build_punch_zoom_keyframes(duration=20.0, audio_bins=[{"t": float(t), "db": -22.0} for t in range(20)]) == []


def test_build_punch_zoom_keyframes_cosine_pulse_max_zooms_and_min_gap() -> None:
    # Single clean spike at t=10.0s inside a 20s clip
    single_spike = [{"t": float(t), "db": -5.0 if t == 10 else -30.0} for t in range(20)]
    kfs = build_punch_zoom_keyframes(
        duration=20.0,
        audio_bins=single_spike,
        peak_zoom=1.18,
        max_zooms=3,
        min_gap_sec=5.0,
        output_fps=30,
    )
    assert kfs
    assert kfs[0] == (0.0, 1.0)
    ts = [t for t, _ in kfs]
    zs = [z for _, z in kfs]
    assert ts == sorted(ts)
    assert max(zs) == pytest.approx(1.18, abs=1e-4)
    assert min(zs) == pytest.approx(1.0, abs=1e-4)
    # Verify smooth cosine ramp-in points strictly between 1.0 and peak_zoom
    ramp_in_vals = [z for t, z in kfs if 9.75 < t < 10.0]
    assert ramp_in_vals
    assert all(1.0 < z < 1.18 for z in ramp_in_vals)
    assert ramp_in_vals == sorted(ramp_in_vals)
    # Spot-check cosine midpoint formula at u=0.5 (t=9.875) if near sample
    mid_t, mid_z = min(((t, z) for t, z in kfs if 9.75 < t < 10.0), key=lambda p: abs(p[0] - 9.875))
    u = (mid_t - 9.75) / 0.25
    expected_mid = 1.0 + (1.18 - 1.0) * 0.5 * (1.0 - math.cos(math.pi * u))
    assert mid_z == pytest.approx(expected_mid, abs=1e-4)

    # Enforce max_zooms=2 across 4 well-spaced spikes
    multi_spikes = [{"t": float(t), "db": -30.0} for t in range(30)]
    for t_s, db_s in ((4, -5.0), (11, -4.0), (18, -6.0), (25, -3.0)):
        multi_spikes[t_s]["db"] = db_s
    kfs_max = build_punch_zoom_keyframes(
        duration=30.0,
        audio_bins=multi_spikes,
        peak_zoom=1.14,
        max_zooms=2,
        min_gap_sec=5.0,
        output_fps=20,
    )
    peak_starts = [
        t for i, (t, z) in enumerate(kfs_max)
        if abs(z - 1.14) < 1e-4 and (i == 0 or kfs_max[i - 1][1] < 1.14 - 1e-4)
    ]
    assert len(peak_starts) == 2
    assert peak_starts == [pytest.approx(11.0, abs=1e-3), pytest.approx(25.0, abs=1e-3)]

    # Enforce min_gap_sec=5.0 when two spikes are 2s apart (stronger spike wins)
    close_spikes = [{"t": float(t), "db": -30.0} for t in range(20)]
    close_spikes[8]["db"] = -8.0
    close_spikes[10]["db"] = -4.0
    kfs_gap = build_punch_zoom_keyframes(
        duration=20.0,
        audio_bins=close_spikes,
        peak_zoom=1.14,
        max_zooms=3,
        min_gap_sec=5.0,
        output_fps=20,
    )
    gap_peak_starts = [
        t for i, (t, z) in enumerate(kfs_gap)
        if abs(z - 1.14) < 1e-4 and (i == 0 or kfs_gap[i - 1][1] < 1.14 - 1e-4)
    ]
    assert len(gap_peak_starts) == 1
    assert gap_peak_starts[0] == pytest.approx(10.0, abs=1e-3)


# ---------------------------------------------------------------------------
# 4. 9:16 Safe Zones + Kinetic ASS Word Bounce & Power-Word Emphasis (render.py)
# ---------------------------------------------------------------------------


def test_safe_zone_caption_margins_and_cutout_xy() -> None:
    raw = CaptionsConfig(margin_v=500, margin_l=80, margin_r=150, hook_margin_v=210)

    uni = resolve_caption_config(raw, safe_zone="universal")
    assert uni.margin_v == 680
    assert uni.margin_r == 192
    assert uni.hook_margin_v == 296

    none_cfg = resolve_caption_config(raw, safe_zone="none")
    assert none_cfg.margin_v == 500
    assert none_cfg.margin_r == 150
    assert none_cfg.hook_margin_v == 210

    assert resolve_safe_zone_cutout_xy("universal", ("16", "H-h+6")) == ("24", "H-h-220")
    assert resolve_safe_zone_cutout_xy("none", ("16", "H-h+6")) == ("16", "H-h+6")


def test_write_ass_captions_kinetic_bounce_and_power_word_emphasis(tmp_path: Path) -> None:
    words = [
        WordTiming(0.0, 0.4, "hello", 0.99),
        WordTiming(0.4, 0.8, "CLUTCH", 0.99),
        WordTiming(0.8, 1.2, "100", 0.99),
        WordTiming(1.5, 1.9, "WHAT!", 0.99),
        WordTiming(1.9, 2.3, "world", 0.99),
    ]
    bounce_tag = r"\fscx112\fscy112\t(0,110,\fscx100\fscy100)"

    # kinetic_bounce=True
    ass_on = tmp_path / "bounce_on.ass"
    cfg_on = CaptionsConfig(primary_color="&H0000FFFF", kinetic_bounce=True, max_words=3)
    write_ass_captions(words, 0.0, 3.0, ass_on, captions_config=cfg_on)
    on_text = ass_on.read_text(encoding="utf-8")
    wordpop_on = [ln for ln in on_text.splitlines() if ",WordPop," in ln]
    assert wordpop_on
    assert any(bounce_tag in ln for ln in wordpop_on)

    # Power words (CLUTCH, 100, WHAT!) highlighted with &H003B4BFF; regular words stay on primary_color
    assert any(f"{{\\1c&H003B4BFF&{bounce_tag}}}CLUTCH" in ln for ln in wordpop_on)
    assert any(f"{{\\1c&H003B4BFF&{bounce_tag}}}100" in ln for ln in wordpop_on)
    assert any(f"{{\\1c&H003B4BFF&{bounce_tag}}}WHAT!" in ln for ln in wordpop_on)
    assert any(f"{{\\1c&H0000FFFF&{bounce_tag}}}HELLO" in ln for ln in wordpop_on)
    assert any(f"{{\\1c&H0000FFFF&{bounce_tag}}}WORLD" in ln for ln in wordpop_on)
    assert not any("&H003B4BFF&" in ln and "HELLO" in ln.split("&H003B4BFF&")[1][:30] for ln in wordpop_on)

    # kinetic_bounce=False omits bounce tag completely
    ass_off = tmp_path / "bounce_off.ass"
    cfg_off = CaptionsConfig(primary_color="&H0000FFFF", kinetic_bounce=False, max_words=3)
    write_ass_captions(words, 0.0, 3.0, ass_off, captions_config=cfg_off)
    off_text = ass_off.read_text(encoding="utf-8")
    wordpop_off = [ln for ln in off_text.splitlines() if ",WordPop," in ln]
    assert wordpop_off
    assert all(bounce_tag not in ln for ln in wordpop_off)
    assert any(r"{\1c&H003B4BFF&}CLUTCH" in ln for ln in wordpop_off)
    assert any(r"{\1c&H0000FFFF&}HELLO" in ln for ln in wordpop_off)


# ---------------------------------------------------------------------------
# 5. CLI, MCP, and Studio UI wiring (__init__.py, mcp_server.py, ui_server.py)
# ---------------------------------------------------------------------------


def test_cli_build_overrides_safe_zone_and_punch_zoom() -> None:
    parser = build_parser()

    args_default = parser.parse_args(["run", "video.mp4"])
    assert build_cli_overrides(args_default) == {}

    args_on = parser.parse_args(["run", "video.mp4", "--safe-zone", "shorts", "--punch-zoom"])
    assert build_cli_overrides(args_on) == {
        "captions": {"safe_zone": "shorts"},
        "reframe": {"punch_zoom": True},
    }

    args_off = parser.parse_args(["run", "video.mp4", "--no-punch-zoom"])
    assert build_cli_overrides(args_off) == {
        "reframe": {"punch_zoom": False},
    }


def test_mcp_list_styles_and_submit_clip_job_safe_zone_punch_zoom(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    def _processor(payload: dict[str, Any]) -> dict[str, Any]:
        captured["overrides"] = payload.get("overrides")
        return {"ok": True, "clips": []}

    cfg = Config(queue=QueueConfig(db_path=str(tmp_path / "jobs.db")), root_dir=tmp_path)
    q = JobQueue(cfg, processor=_processor)
    server = mcp_mod.build_server(cfg, queue=q)

    dummy_video = tmp_path / "sample.mp4"
    dummy_video.write_bytes(b"00")
    monkeypatch.setattr(
        mcp_mod,
        "probe_video",
        lambda _p: VideoMeta(width=1920, height=1080, fps=30.0, duration=120.0),
    )

    try:
        styles = _call_mcp_tool(server, "list_styles", {})
        assert styles.get("ok") is True
        assert set(styles["safe_zones"]) == set(SAFE_ZONE_PROFILES.keys())

        bad = _call_mcp_tool(
            server,
            "submit_clip_job",
            {"source": str(dummy_video), "safe_zone": "invalid_zone"},
        )
        assert "error" in bad
        assert "safe_zone" in bad["error"]

        good = _call_mcp_tool(
            server,
            "submit_clip_job",
            {
                "source": str(dummy_video),
                "safe_zone": "universal",
                "punch_zoom": True,
            },
        )
        assert good.get("ok") is True
        assert good.get("job_id")
    finally:
        q.shutdown(wait=True)

    assert captured.get("overrides") == {
        "captions": {"safe_zone": "universal"},
        "reframe": {"punch_zoom": True},
    }


def test_ui_server_safe_zone_presets_html_and_validation(tmp_path: Path) -> None:
    cfg = Config(queue=QueueConfig(db_path=str(tmp_path / "ui_jobs.db")), root_dir=tmp_path)
    q = JobQueue(cfg, processor=lambda _p: {"ok": True, "clips": []})
    server = create_ui_server(cfg, host="127.0.0.1", port=0, queue=q)
    port = server.server_address[1]
    base_url = f"http://127.0.0.1:{port}"
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()

    dummy_video = tmp_path / "replay.mp4"
    dummy_video.write_bytes(b"00")

    try:
        # GET /api/presets returns safe_zones
        with urllib.request.urlopen(f"{base_url}/api/presets", timeout=5) as resp:
            assert resp.status == 200
            presets = json.loads(resp.read().decode("utf-8"))
        assert presets["ok"] is True
        assert "universal" in presets["safe_zones"]
        assert set(presets["safe_zones"]) == set(SAFE_ZONE_PROFILES.keys())

        # GET / includes Safe-Zone overlay HTML
        with urllib.request.urlopen(f"{base_url}/", timeout=5) as resp:
            assert resp.status == 200
            html = resp.read().decode("utf-8")
        assert 'id="safeZoneOverlay"' in html
        assert 'id="safeZoneOverlayToggle"' in html
        assert 'id="safeZoneSelect"' in html

        # POST /api/jobs rejects invalid safe_zone with HTTP 400
        bad_payload = json.dumps({"source": str(dummy_video), "safe_zone": "invalid_zone"}).encode("utf-8")
        req = urllib.request.Request(
            f"{base_url}/api/jobs",
            data=bad_payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(req, timeout=5)
        assert exc_info.value.code == 400
        err_body = json.loads(exc_info.value.read().decode("utf-8"))
        assert "error" in err_body
        assert "safe_zone" in err_body["error"]
    finally:
        shutdown_ui_server(server)
        thread.join(timeout=2.0)
        q.shutdown(wait=True)


# ---------------------------------------------------------------------------
# 6. Regression tests: FCPXML audio channels & clip metadata / cleanup
# ---------------------------------------------------------------------------


def test_write_fcpxml_audio_channels_mono_and_fallback(tmp_path: Path) -> None:
    media = tmp_path / "clip.mp4"
    mono_xml = tmp_path / "mono.fcpxml"
    write_fcpxml(
        mono_xml,
        title="Mono Clip",
        media_path=media,
        duration_sec=10.0,
        fps=30,
        audio_channels=1,
    )
    mono_text = mono_xml.read_text(encoding="utf-8")
    assert 'audioChannels="1"' in mono_text
    assert 'audioLayout="mono"' in mono_text

    # Missing file falls back cleanly to stereo (2ch)
    fallback_xml = tmp_path / "fallback.fcpxml"
    write_fcpxml(
        fallback_xml,
        title="Fallback Clip",
        media_path=tmp_path / "missing.mp4",
        duration_sec=10.0,
        fps=30,
    )
    fb_text = fallback_xml.read_text(encoding="utf-8")
    assert 'audioChannels="2"' in fb_text
    assert 'audioLayout="stereo"' in fb_text


def test_render_one_clip_meta_mode_cam_box_and_no_dangling_ass(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    src_video = tmp_path / "source.mp4"
    src_video.write_bytes(b"00")
    out_mp4 = tmp_path / "out" / "clip_01.mp4"
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    work_dir = tmp_path / "work"
    work_dir.mkdir(parents=True, exist_ok=True)

    cam_box = (16, 620, 320, 240)
    monkeypatch.setattr(
        pipeline_mod,
        "probe_video",
        lambda _p: VideoMeta(width=1920, height=1080, fps=30.0, duration=30.0),
    )
    monkeypatch.setattr(
        pipeline_mod,
        "detect_facecam_regions",
        lambda **_kw: (cam_box, [cam_box]),
    )
    monkeypatch.setattr(
        pipeline_mod,
        "plan_track_sendcmd",
        lambda **_kw: "scale=1080:1248",
    )
    monkeypatch.setattr(
        pipeline_mod,
        "render_clip_nvenc",
        lambda **kw: Path(kw["output_path"]).write_bytes(b"fake-mp4"),
    )
    monkeypatch.setattr(
        publish_kit_mod,
        "extract_cover_frame",
        lambda mp4_path, cover_path=None, at_sec=None: None,
    )
    monkeypatch.setattr(publish_kit_mod, "_probe_audio_channels", lambda _p: 1)

    cfg = Config(
        captions=CaptionsConfig(enabled=True),
        queue=QueueConfig(cleanup_temp=True),
        root_dir=tmp_path,
    )
    result = pipeline_mod._render_one_clip(
        video_path=src_video,
        clip_start=0.0,
        clip_end=10.0,
        out_mp4=out_mp4,
        work_dir=work_dir,
        config=cfg,
        mode="split",
        hook="INSANE CLUTCH",
        bg_music=False,
        words=[WordTiming(1.0, 1.5, "clutch", 0.99)],
        export_kits=True,
    )

    # No dangling "ass" path after cleanup_temp=True, yet .ass is preserved inside .kit.zip
    assert "ass" not in result
    assert not (work_dir / f"{out_mp4.stem}.ass").exists()
    with zipfile.ZipFile(result["kit_path"], "r") as zf:
        assert f"{out_mp4.stem}.ass" in zf.namelist()
        assert f"{out_mp4.stem}.meta.json" in zf.namelist()

    # .meta.json includes "mode" and "cam_box"
    meta_payload = json.loads(Path(result["meta"]).read_text(encoding="utf-8"))
    assert meta_payload["mode"] == "split"
    assert meta_payload["cam_box"] == list(cam_box)
