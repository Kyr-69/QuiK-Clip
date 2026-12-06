"""v3.0.0 regression tests for signals, resume, and selector fixes."""

from __future__ import annotations

import io
import json
import subprocess
import wave
from pathlib import Path
from typing import Any

import numpy as np
import pytest

import dropzone_clipper.selector as sel_mod
import dropzone_clipper.signals as sig_mod
from dropzone_clipper.config import AsrConfig, DetectionConfig
from dropzone_clipper.resume import clear_pipeline_cache, load_stamp, record_stage
from dropzone_clipper.selector import (
    ClipCandidate,
    detect_voice_bookmarks,
    enhance_hook_with_llm,
    score_windows,
    select_chat_spike_windows,
    select_highlights_with_llm,
)
from dropzone_clipper.signals import (
    VideoMeta,
    WordTiming,
    compute_audio_bins,
    compute_chat_bins,
    download_video_section,
    ingest_audio_and_chat,
    load_chat_messages,
    load_or_extract_signals,
    load_yt_heatmap,
    probe_video,
)


class _FakeHTTPResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._buf = io.BytesIO(json.dumps(payload).encode("utf-8"))

    def read(self) -> bytes:
        return self._buf.read()

    def __enter__(self) -> _FakeHTTPResponse:
        return self

    def __exit__(self, *_exc: object) -> bool:
        return False


def _write_pcm16_wav(path: Path, samples: np.ndarray, rate: int = 16000, channels: int = 1) -> Path:
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(samples.astype(np.int16).tobytes())
    return path


def test_clear_pipeline_cache_escapes_ytdlp_brackets_in_slug(tmp_path: Path) -> None:
    work = tmp_path / "work"
    work.mkdir()
    slug = "Crazy Stream Highlight [dQw4w9WgXcQ]"
    sig_file = work / f"{slug}_large-v3-turbo_signals.json"
    wav_file = work / f"{slug}.wav"
    sig_file.write_text("{}", encoding="utf-8")
    wav_file.write_bytes(b"RIFF")
    record_stage(work, slug, "signals", "deadbeef", artifact=sig_file)

    removed = clear_pipeline_cache(work, slug)
    assert removed == 3
    assert not sig_file.exists()
    assert not wav_file.exists()
    assert load_stamp(work, slug) == {}


def test_compute_audio_bins_clamps_digital_silence_floor_to_minus_60_dbfs(tmp_path: Path) -> None:
    wav_path = tmp_path / "silence_and_tone.wav"
    rate = 16000
    # 2 seconds of pure digital silence + 1 second of audible tone
    silent = np.zeros(rate * 2, dtype=np.int16)
    t = np.arange(rate, dtype=np.float32) / rate
    tone = (0.25 * 32767.0 * np.sin(2.0 * np.pi * 440.0 * t)).astype(np.int16)
    _write_pcm16_wav(wav_path, np.concatenate([silent, tone]), rate=rate, channels=1)

    bins = compute_audio_bins(wav_path, bin_sec=1.0)
    assert len(bins) == 3
    assert bins[0]["db"] == -60.0
    assert bins[1]["db"] == -60.0
    assert bins[2]["db"] > -20.0


def test_yt_live_chat_parser_ignores_non_message_replay_actions(tmp_path: Path) -> None:
    yt_chat = tmp_path / "vod.live_chat.json"
    lines = [
        # Non-message replay action (viewer engagement / membership banner) -> must be ignored
        json.dumps(
            {
                "replayChatItemAction": {
                    "videoOffsetTimeMsec": "5000",
                    "actions": [
                        {
                            "addChatItemAction": {
                                "item": {
                                    "liveChatViewerEngagementMessageRenderer": {
                                        "message": {"runs": [{"text": "Welcome to live chat!"}]}
                                    }
                                }
                            }
                        }
                    ],
                }
            }
        ),
        # Delete/ticker action with no addChatItemAction -> must be ignored
        json.dumps(
            {
                "replayChatItemAction": {
                    "videoOffsetTimeMsec": "7000",
                    "actions": [{"markChatItemAsDeletedAction": {"targetItemId": "abc"}}],
                }
            }
        ),
        # Real paid message -> must be kept
        json.dumps(
            {
                "replayChatItemAction": {
                    "videoOffsetTimeMsec": "12000",
                    "actions": [
                        {
                            "addChatItemAction": {
                                "item": {
                                    "liveChatPaidMessageRenderer": {
                                        "authorName": {"simpleText": "Supporter"},
                                        "message": {"runs": [{"text": "INSANE CLUTCH!"}]},
                                    }
                                }
                            }
                        }
                    ],
                }
            }
        ),
    ]
    yt_chat.write_text("\n".join(lines) + "\n", encoding="utf-8")
    msgs = load_chat_messages(yt_chat)
    assert msgs == [{"t": 12.0, "text": "INSANE CLUTCH!", "author": "Supporter"}]


def test_load_yt_heatmap_bucket_range_and_spreading_in_score_windows(tmp_path: Path) -> None:
    info_json = tmp_path / "vod.info.json"
    info_json.write_text(
        json.dumps(
            {
                "heatmap": [
                    {"start_time": 10.0, "end_time": 30.0, "value": 0.1},
                    {"start_time": 64.0, "end_time": 94.0, "value": 1.0},
                ]
            }
        ),
        encoding="utf-8",
    )
    hm = load_yt_heatmap(info_json, lag_shift_sec=4.0)
    assert len(hm) == 2
    assert hm[1] == {"t": 75.0, "start": 60.0, "end": 90.0, "value": 1.0}

    # Flat audio; wide heatmap bucket [60..90] must decisively beat a single-second spike elsewhere
    audio_bins = [{"t": float(t), "db": -30.0, "centroid": 1000.0} for t in range(140)]
    det = DetectionConfig(
        max_clips=1,
        min_duration_sec=20.0,
        max_duration_sec=35.0,
        pre_padding_sec=0.0,
        post_padding_sec=0.0,
        heatmap_weight=1.0,
        snap_to_sentence=False,
    )
    clips = score_windows(
        duration=140.0,
        scenes=[],
        audio_bins=audio_bins,
        words=[],
        heatmap=hm,
        clip_len=30.0,
        top_k=1,
        detection=det,
    )
    assert len(clips) == 1
    assert clips[0].start >= 55.0
    assert clips[0].end <= 95.0
    assert clips[0].score > 0.5


def test_score_windows_zero_or_negative_duration_returns_empty() -> None:
    assert score_windows(duration=0.0, scenes=[], audio_bins=[], words=[]) == []
    assert score_windows(duration=-5.0, scenes=[], audio_bins=[], words=[]) == []


def test_select_chat_spike_windows_min_gap_reaction_lag_and_normalized_score() -> None:
    chat_bins = [
        {"t": 50.0, "count": 40, "weighted": 80.0, "hype_count": 10, "z": 5.0},
        {"t": 85.0, "count": 35, "weighted": 70.0, "hype_count": 8, "z": 4.2},
        {"t": 160.0, "count": 30, "weighted": 60.0, "hype_count": 6, "z": 3.5},
    ]
    clips = select_chat_spike_windows(
        chat_bins=chat_bins,
        duration=220.0,
        clip_len=30.0,
        pre_roll=20.0,
        top_k=3,
        bin_sec=10.0,
        min_gap_sec=40.0,
        chat_reaction_lag_sec=3.0,
    )
    # Bin at t=85s -> start=62s, bin at t=50s -> start=27..57s (gap 5s < 40s) -> t=85s dropped
    assert len(clips) == 2
    assert clips[0].start == pytest.approx(27.0)
    assert clips[0].end == pytest.approx(57.0)
    assert clips[1].start - clips[0].end >= 40.0
    for c in clips:
        assert 0.0 <= c.score <= 10.0


def test_detect_voice_bookmarks_real_breakdown_and_non_starvation() -> None:
    duration = 400.0
    # Quiet everywhere except massive audio + chat spike around t=320s (late bookmark) and t=230s (normal highlight)
    audio_bins = [
        {
            "t": float(t),
            "db": -4.0 if (225 <= t <= 235 or 310 <= t <= 325) else -32.0,
            "centroid": 2200.0 if (225 <= t <= 235 or 310 <= t <= 325) else 800.0,
        }
        for t in range(int(duration))
    ]
    chat_bins = compute_chat_bins(
        [
            {"t": 318.0, "author": "A", "text": "KEKW POG"},
            {"t": 319.0, "author": "B", "text": "CLUTCH!!!"},
            {"t": 320.0, "author": "C", "text": "INSANE 💀🔥"},
            {"t": 321.0, "author": "D", "text": "GOAT POG"},
        ],
        duration=duration,
        bin_sec=10.0,
    )
    # 3 early quiet voice bookmarks + 1 late hype voice bookmark
    words = [
        WordTiming(35.0, 35.4, "clip", 0.99),
        WordTiming(35.5, 36.0, "that", 0.99),
        WordTiming(95.0, 95.4, "clip", 0.99),
        WordTiming(95.5, 96.0, "it", 0.99),
        WordTiming(155.0, 155.4, "clip", 0.99),
        WordTiming(155.5, 156.0, "that", 0.99),
        WordTiming(315.0, 315.4, "no", 0.99),
        WordTiming(315.5, 315.9, "way", 0.99),
        WordTiming(316.0, 316.4, "clutch", 0.99),
        WordTiming(324.0, 324.4, "clip", 0.99),
        WordTiming(324.5, 325.0, "that!", 0.99),
    ]
    bms = detect_voice_bookmarks(
        words=words,
        duration=duration,
        min_gap_sec=30.0,
        snap_to_sentence=False,
        audio_bins=audio_bins,
        chat_bins=chat_bins,
    )
    assert len(bms) == 4
    # Quiet early bookmark has 0 audio energy & 0 chat (not hardcoded 80.0!)
    assert bms[0].score_breakdown["energy"] == 0.0
    assert bms[0].score_breakdown["chat"] == 0.0
    # Late hype bookmark has real non-zero energy & chat and beats quiet early bookmarks
    assert bms[-1].score_breakdown["energy"] > 50.0
    assert bms[-1].score_breakdown["chat"] > 50.0
    assert bms[-1].score > bms[0].score

    # With top_k=4, bookmarks capped at top_k//2=2, late hype bookmark wins over weak early ones,
    # and normal highlight around t=230s is NOT starved!
    det = DetectionConfig(min_gap_sec=20.0, snap_to_sentence=False)
    clips = score_windows(
        duration=duration,
        scenes=[],
        audio_bins=audio_bins,
        words=words,
        chat_bins=chat_bins,
        clip_len=25.0,
        top_k=4,
        detection=det,
    )
    assert len(clips) == 4
    bm_clips = [c for c in clips if c.reason == "voice_bookmark"]
    normal_clips = [c for c in clips if c.reason != "voice_bookmark"]
    assert len(bm_clips) == 2
    assert len(normal_clips) == 2
    assert any(c.start <= 325.0 <= c.end for c in bm_clips)
    assert any(c.start <= 230.0 <= c.end for c in normal_clips)


def test_llm_think_block_stripping_max_tokens_and_stderr_logging(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("QUIK_CLIP_LLM_BASE_URL", "http://127.0.0.1:11434/v1")
    monkeypatch.setenv("QUIK_CLIP_LLM_MODEL", "deepseek-r1")
    words = [WordTiming(start=i * 3.0, end=i * 3.0 + 0.5, word=f"word{i}", prob=0.95) for i in range(40)]
    det = DetectionConfig(min_duration_sec=18.0, max_duration_sec=55.0, min_gap_sec=20.0, snap_to_sentence=False)

    seen_payloads: list[dict[str, Any]] = []

    def _fake_urlopen(req: Any, timeout: float = 25.0) -> _FakeHTTPResponse:
        seen_payloads.append(json.loads(req.data.decode("utf-8")))
        content = (
            "<think>Let me carefully analyze the transcript for the funniest moments.\n"
            "Clip 1 starts at 12s and ends at 40s.</think>\n"
            '```json\n[{"start": 12.0, "end": 40.0, "hook": "<think>hmm</think>CLUTCH ENDING", "reason": "Great payoff", "score": 9.1}]\n```'
        )
        return _FakeHTTPResponse({"choices": [{"message": {"content": content}}]})

    monkeypatch.setattr(sel_mod.urllib.request, "urlopen", _fake_urlopen)
    fb = ClipCandidate(start=75.0, end=105.0, peak=90.0, score=7.5, reason="heuristic")
    cands = select_highlights_with_llm(
        words,
        duration=150.0,
        max_clips=10,
        detection=det,
        candidate_context=[fb],
        backfill_candidates=[fb],
    )
    assert cands is not None
    assert len(cands) == 2
    assert cands[0].hook == "CLUTCH ENDING"
    assert cands[1].start == 75.0
    # max_tokens scaled with max_clips (10 * 250 = 2500 > 1200)
    assert seen_payloads[0]["max_tokens"] == 2500
    assert "Signal-detected candidate windows" in seen_payloads[0]["messages"][1]["content"]

    # enhance_hook_with_llm strips <think>...</think>
    monkeypatch.setattr(
        sel_mod.urllib.request,
        "urlopen",
        lambda _req, timeout=5.0: _FakeHTTPResponse(
            {"choices": [{"message": {"content": "<think>Thinking...</think>\nNO WAY HE HIT THAT!"}}]}
        ),
    )
    hook = enhance_hook_with_llm(words, 0.0, 30.0, "FALLBACK HOOK")
    assert hook == "NO WAY HE HIT THAT"

    # Errors log to stderr via log_err instead of silent swallow
    def _boom(_req: Any, timeout: float = 5.0) -> Any:
        raise RuntimeError("llm offline")

    monkeypatch.setattr(sel_mod.urllib.request, "urlopen", _boom)
    assert enhance_hook_with_llm(words, 0.0, 30.0, "FALLBACK HOOK") == "FALLBACK HOOK"
    assert select_highlights_with_llm(words, duration=150.0, detection=det) is None
    err_out = capsys.readouterr().err
    assert "enhance_hook_with_llm failed" in err_out
    assert "select_highlights_with_llm request failed" in err_out


def test_ingest_audio_and_chat_and_section_download_argv(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_cmds: list[list[str]] = []
    fake_wav = tmp_path / "Sample [abc123].wav"

    def _fake_run(cmd: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        captured_cmds.append(list(cmd))
        if "-x" in cmd:
            fake_wav.write_bytes(b"RIFF")
            return subprocess.CompletedProcess(cmd, 0, stdout=f"{fake_wav}\n", stderr="")
        sec_mp4 = tmp_path / "section.mp4"
        sec_mp4.write_bytes(b"ftyp")
        return subprocess.CompletedProcess(cmd, 0, stdout=f"{sec_mp4}\n", stderr="")

    monkeypatch.setattr(sig_mod.subprocess, "run", _fake_run)
    monkeypatch.setattr(sig_mod, "probe_video", lambda _p: VideoMeta(0, 0, 0.0, 42.0))

    res = ingest_audio_and_chat("https://www.youtube.com/watch?v=abc123&list=PL999", tmp_path)
    assert res["audio_path"] == fake_wav
    ingest_cmd = captured_cmds[0]
    assert "--no-playlist" in ingest_cmd
    assert "--postprocessor-args" in ingest_cmd
    pp_idx = ingest_cmd.index("--postprocessor-args")
    assert ingest_cmd[pp_idx + 1] == "ExtractAudio:-ac 1 -ar 16000"

    download_video_section("https://www.youtube.com/watch?v=abc123&list=PL999", 10.0, 40.0, tmp_path)
    sec_cmd = captured_cmds[1]
    assert "--no-playlist" in sec_cmd


def test_probe_video_prefers_avg_frame_rate_and_handles_missing_keys(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = {
        "streams": [
            {
                "codec_type": "video",
                "width": 1920,
                "height": 1080,
                "avg_frame_rate": "60000/1001",
                "r_frame_rate": "1000/1",
            }
        ],
        "format": {},
    }
    monkeypatch.setattr(sig_mod.subprocess, "check_output", lambda *_a, **_kw: json.dumps(payload))
    meta = probe_video(tmp_path / "vfr.mp4")
    assert meta.fps == pytest.approx(60000 / 1001, rel=1e-4)
    assert meta.duration == 0.0
    assert meta.width == 1920 and meta.height == 1080


def test_load_or_extract_signals_wav_header_check_no_audio_guard_and_compact_json(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    work = tmp_path / "work"
    work.mkdir()

    # 1. Stereo 48kHz WAV must trigger extract_audio_wav resampling instead of raw reuse
    bad_wav = tmp_path / "stereo48k.wav"
    _write_pcm16_wav(bad_wav, np.zeros(48000 * 2, dtype=np.int16), rate=48000, channels=2)
    resampled_calls: list[Path] = []

    def _fake_extract(src: Path, dst: Path) -> Path:
        resampled_calls.append(dst)
        return _write_pcm16_wav(dst, np.zeros(16000, dtype=np.int16), rate=16000, channels=1)

    monkeypatch.setattr(sig_mod, "extract_audio_wav", _fake_extract)
    monkeypatch.setattr(sig_mod, "probe_video", lambda _p: VideoMeta(0, 0, 0.0, 1.0))

    meta, scenes, audio_bins, words = load_or_extract_signals(
        bad_wav, work, no_asr=True, asr_config=AsrConfig(enabled=False)
    )
    assert len(resampled_calls) == 1
    assert len(audio_bins) == 1
    cache_file = work / "stereo48k_noasr_signals.json"
    raw_json = cache_file.read_text(encoding="utf-8")
    assert "\n" not in raw_json  # compact JSON, no indent=2

    # 2. Video without audio stream skips extract_audio_wav and returns empty audio/words cleanly
    silent_mp4 = tmp_path / "video_only.mp4"
    silent_mp4.write_bytes(b"fake")
    monkeypatch.setattr(sig_mod, "has_audio_stream", lambda _p: False)
    monkeypatch.setattr(sig_mod, "probe_video", lambda _p: VideoMeta(1920, 1080, 30.0, 10.0))
    monkeypatch.setattr(sig_mod, "detect_scenes", lambda *_a, **_kw: [3.5])
    monkeypatch.setattr(sig_mod, "extract_audio_wav", lambda *_a, **_kw: pytest.fail("should not extract audio"))

    meta2, scenes2, audio_bins2, words2 = load_or_extract_signals(silent_mp4, work, no_asr=False)
    assert meta2.width == 1920
    assert scenes2 == [3.5]
    assert audio_bins2 == []
    assert words2 == []


def test_cmd_ingest_distinct_section_output_templates(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import dropzone_clipper as cli_mod

    seen_out_tmpls: list[str] = []

    def _fake_run(cmd: list[str], **_kw: Any) -> subprocess.CompletedProcess[str]:
        out_idx = cmd.index("-o") + 1
        tmpl = cmd[out_idx]
        seen_out_tmpls.append(tmpl)
        fake_mp4 = Path(tmpl.replace("%(title).80B", "VOD").replace("%(id)s", "abc123").replace("%(ext)s", "mp4"))
        fake_mp4.write_bytes(b"mp4")
        return subprocess.CompletedProcess(cmd, 0, stdout=f"{fake_mp4}\n", stderr="")

    monkeypatch.setattr(cli_mod.subprocess, "run", _fake_run)

    p1 = cli_mod.cmd_ingest("https://youtu.be/abc123", tmp_path, section="*815-850")
    p2 = cli_mod.cmd_ingest("https://youtu.be/abc123", tmp_path, section="*13:35-14:10")
    p3 = cli_mod.cmd_ingest("https://youtu.be/abc123", tmp_path, section="")

    assert len(seen_out_tmpls) == 3
    assert seen_out_tmpls[0] != seen_out_tmpls[1]
    assert seen_out_tmpls[0].endswith("_sec_815-850.%(ext)s")
    assert seen_out_tmpls[1].endswith("_sec_13_35-14_10.%(ext)s")
    assert seen_out_tmpls[2].endswith("[%(id)s].%(ext)s")
    assert p1 != p2 != p3

