"""Tests for v3.2.0 clip polish module (.srt export, LLM proofreading, silence jump-cutting)."""

from __future__ import annotations

import json
import subprocess
import urllib.error
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from dropzone_clipper.clip_polish import (
    plan_speech_keep_segments,
    proofread_low_confidence_words,
    remap_words_for_keep_segments,
    trim_source_segment,
    write_srt_captions,
)
from dropzone_clipper.signals import WordTiming, has_audio_stream, probe_video


class _FakeHttpResponse:
    def __init__(self, body: dict[str, Any] | str) -> None:
        raw = body if isinstance(body, str) else json.dumps(body)
        self._payload = raw.encode("utf-8")

    def read(self) -> bytes:
        return self._payload

    def __enter__(self) -> _FakeHttpResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


def _make_synthetic_tone_silence_tone(path: Path) -> Path:
    """Create a 5.0s 320x240@30fps MP4 with 1.5s tone + 2.0s silence + 1.5s tone."""
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "testsrc=duration=5.0:size=320x240:rate=30",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=1.5",
        "-f", "lavfi", "-i", "anullsrc=channel_layout=mono:sample_rate=48000:duration=2.0",
        "-f", "lavfi", "-i", "sine=frequency=520:sample_rate=48000:duration=1.5",
        "-filter_complex", "[1:a][2:a][3:a]concat=n=3:v=0:a=1[aout]",
        "-map", "0:v", "-map", "[aout]",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k",
        "-shortest",
        str(path),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    return path


def _make_synthetic_continuous_tone(path: Path, duration: float = 3.0) -> Path:
    """Create a synthetic MP4 with continuous 440Hz tone (no silence)."""
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", f"testsrc=duration={duration:.2f}:size=320x240:rate=30",
        "-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=48000:duration={duration:.2f}",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k",
        "-shortest",
        str(path),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    return path


def _make_synthetic_video_only(path: Path, duration: float = 4.0) -> Path:
    """Create a synthetic video-only MP4 (no audio stream)."""
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", f"testsrc=duration={duration:.2f}:size=320x240:rate=30",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        "-an",
        str(path),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    return path


# ---------------------------------------------------------------------------
# 1. write_srt_captions tests
# ---------------------------------------------------------------------------


def test_write_srt_captions_formatting_timestamps_and_breaks(tmp_path: Path) -> None:
    words = [
        WordTiming(8.0, 9.0, "Before"),
        WordTiming(9.8, 10.5, "Wait"),
        WordTiming(10.55, 11.1, "what?"),
        WordTiming(11.15, 11.4, "No"),
        WordTiming(11.45, 11.8, "way"),
        WordTiming(11.85, 12.2, "bro"),
        WordTiming(12.25, 12.6, "that"),
        # Gap > 0.6s forces break
        WordTiming(13.5, 14.0, "was"),
        WordTiming(14.05, 15.6, "insane!"),
        WordTiming(16.0, 16.5, "After"),
    ]
    srt_path = tmp_path / "nested" / "clip_01.srt"
    out = write_srt_captions(words, clip_start=10.0, clip_end=15.0, srt_path=srt_path, max_words=3, max_gap_sec=0.6)

    assert out == srt_path
    assert srt_path.exists()
    content = srt_path.read_text(encoding="utf-8")
    blocks = [b for b in content.strip().split("\n\n") if b.strip()]
    assert len(blocks) == 4

    # Cue 1: clamped start at 0.0, ends at punctuation "what?"
    assert blocks[0] == "1\n00:00:00,000 --> 00:00:01,100\nWait what?"
    # Cue 2: max_words=3 ("No way bro")
    assert blocks[1] == "2\n00:00:01,150 --> 00:00:02,200\nNo way bro"
    # Cue 3: gap > 0.6s splits "that" from "was insane!"
    assert blocks[2] == "3\n00:00:02,250 --> 00:00:02,600\nthat"
    # Cue 4: clamped end at 5.0s
    assert blocks[3] == "4\n00:00:03,500 --> 00:00:05,000\nwas insane!"


def test_write_srt_captions_empty_and_out_of_window(tmp_path: Path) -> None:
    empty_path = tmp_path / "sub" / "empty.srt"
    out = write_srt_captions([], clip_start=0.0, clip_end=10.0, srt_path=empty_path)
    assert out == empty_path
    assert empty_path.exists()
    assert empty_path.read_text(encoding="utf-8") == ""

    outside_path = tmp_path / "outside.srt"
    write_srt_captions([WordTiming(20.0, 21.0, "Later")], clip_start=0.0, clip_end=5.0, srt_path=outside_path)
    assert outside_path.read_text(encoding="utf-8") == ""


def test_write_srt_captions_hour_timestamp_format(tmp_path: Path) -> None:
    srt_path = tmp_path / "long.srt"
    words = [WordTiming(3723.45, 3724.5, "Clutch!")]
    write_srt_captions(words, clip_start=0.0, clip_end=4000.0, srt_path=srt_path)
    content = srt_path.read_text(encoding="utf-8")
    assert "01:02:03,450 --> 01:02:04,500" in content


# ---------------------------------------------------------------------------
# 2. proofread_low_confidence_words tests
# ---------------------------------------------------------------------------


def test_proofread_noop_when_unconfigured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("QUIK_CLIP_LLM_BASE_URL", raising=False)
    monkeypatch.delenv("QUIK_CLIP_LLM_MODEL", raising=False)

    words = [WordTiming(0.0, 0.5, "valerant", prob=0.45)]
    with patch("urllib.request.urlopen") as mock_open:
        result = proofread_low_confidence_words(words, hotwords=["Valorant"])
    mock_open.assert_not_called()
    assert result == words


def test_proofread_noop_when_all_high_confidence(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QUIK_CLIP_LLM_BASE_URL", "http://127.0.0.1:11434/v1")
    monkeypatch.setenv("QUIK_CLIP_LLM_MODEL", "qwen2.5:7b")

    words = [
        WordTiming(0.0, 0.4, "Nice", prob=0.95),
        WordTiming(0.4, 0.8, "shot!", prob=0.88),
    ]
    with patch("urllib.request.urlopen") as mock_open:
        result = proofread_low_confidence_words(words, low_conf_threshold=0.75)
    mock_open.assert_not_called()
    assert result == words


def test_proofread_fixes_only_flagged_words_and_validates(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QUIK_CLIP_LLM_BASE_URL", "http://127.0.0.1:11434/v1")
    monkeypatch.setenv("QUIK_CLIP_LLM_MODEL", "qwen2.5:7b")
    monkeypatch.setenv("QUIK_CLIP_LLM_API_KEY", "test-key-123")

    words = [
        WordTiming(0.0, 0.3, "Playing", prob=0.96),
        WordTiming(0.35, 0.75, "valerant", prob=0.52),
        WordTiming(0.80, 1.10, "with", prob=0.94),
        WordTiming(1.15, 1.60, "tenz", prob=0.40),
        WordTiming(1.65, 2.00, "garbled", prob=0.30),
        WordTiming(2.05, 2.40, "blanked", prob=0.35),
    ]

    llm_reply = {
        "choices": [
            {
                "message": {
                    "content": (
                        "<think>Checking flagged words.</think>\n"
                        "```json\n"
                        '{"0": "HIJACKED", "1": "Valorant", "3": "TenZ", '
                        '"4": "First sentence. Second sentence.", "5": "   "}\n'
                        "```"
                    )
                }
            }
        ]
    }

    captured: dict[str, Any] = {}

    def _fake_urlopen(req: Any, timeout: float = 0.0) -> _FakeHttpResponse:
        captured["url"] = req.full_url
        captured["auth"] = req.get_header("Authorization")
        captured["body"] = json.loads(req.data.decode("utf-8"))
        captured["timeout"] = timeout
        return _FakeHttpResponse(llm_reply)

    with patch("urllib.request.urlopen", side_effect=_fake_urlopen):
        result = proofread_low_confidence_words(
            words,
            low_conf_threshold=0.75,
            hotwords=["Valorant", "TenZ"],
            timeout_sec=7.5,
        )

    assert captured["url"] == "http://127.0.0.1:11434/v1/chat/completions"
    assert captured["auth"] == "Bearer test-key-123"
    assert captured["timeout"] == 7.5

    # Unflagged index 0 must NOT be touched even though LLM tried to edit it
    assert result[0] == words[0]
    # Flagged indices 1 & 3 corrected, exact timestamps preserved, prob bumped to >= 0.85
    assert result[1] == WordTiming(0.35, 0.75, "Valorant", prob=0.85)
    assert result[2] == words[2]
    assert result[3] == WordTiming(1.15, 1.60, "TenZ", prob=0.85)
    # Multi-sentence garbage (index 4) and blank string (index 5) rejected
    assert result[4] == words[4]
    assert result[5] == words[5]


def test_proofread_falls_back_on_timeout_and_malformed_json(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QUIK_CLIP_LLM_BASE_URL", "http://127.0.0.1:11434/v1")
    monkeypatch.setenv("QUIK_CLIP_LLM_MODEL", "qwen2.5:7b")

    words = [WordTiming(0.0, 0.5, "valerant", prob=0.40)]

    with patch("urllib.request.urlopen", side_effect=TimeoutError("timed out")):
        assert proofread_low_confidence_words(words) == words

    with patch("urllib.request.urlopen", side_effect=urllib.error.URLError("unreachable")):
        assert proofread_low_confidence_words(words) == words

    bad_resp = {"choices": [{"message": {"content": "not valid json at all"}}]}
    with patch("urllib.request.urlopen", return_value=_FakeHttpResponse(bad_resp)):
        assert proofread_low_confidence_words(words) == words


# ---------------------------------------------------------------------------
# 3. Silence jump-cutting: plan_speech_keep_segments, remap_words, trim_source_segment
# ---------------------------------------------------------------------------


def test_silence_jump_cut_end_to_end_synthetic_ffmpeg(tmp_path: Path) -> None:
    src_video = _make_synthetic_tone_silence_tone(tmp_path / "tone_silence_tone.mp4")

    # 1. Plan keep segments on 5s clip (1.5s tone + 2.0s silence + 1.5s tone)
    keep = plan_speech_keep_segments(
        src_video,
        start=0.0,
        duration=5.0,
        min_silence_sec=0.7,
        pad_sec=0.12,
        min_keep_ratio=0.40,
    )
    assert len(keep) == 2
    assert keep[0][0] == 0.0
    assert 1.45 <= keep[0][1] <= 1.80
    assert 3.20 <= keep[1][0] <= 3.55
    assert 4.85 <= keep[1][1] <= 5.0
    planned_dur = sum(e - s for s, e in keep)
    assert 2.9 <= planned_dur <= 3.6

    # 2. Remap words onto the post-jump-cut timeline
    raw_words = [
        WordTiming(0.2, 0.8, "First"),
        WordTiming(0.9, 1.4, "part"),
        WordTiming(2.1, 2.8, "dropped_silence"),
        WordTiming(3.7, 4.3, "Second"),
        WordTiming(4.4, 4.9, "part"),
    ]
    remapped = remap_words_for_keep_segments(raw_words, clip_start=0.0, keep_segments=keep)
    assert [w.word for w in remapped] == ["First", "part", "Second", "part"]
    # First segment words keep exact timestamps
    assert remapped[0].start == pytest.approx(0.2, abs=0.01)
    assert remapped[1].end == pytest.approx(1.4, abs=0.01)
    # Second segment words shift earlier by the cut gap (keep[1][0] - keep[0][1])
    cut_gap = keep[1][0] - keep[0][1]
    assert remapped[2].start == pytest.approx(3.7 - cut_gap, abs=0.02)
    assert remapped[3].end == pytest.approx(4.9 - cut_gap, abs=0.02)

    # 3. Real FFmpeg trim_source_segment
    trimmed_path = tmp_path / "trimmed.mp4"
    out_path, new_dur = trim_source_segment(src_video, start=0.0, keep_segments=keep, output_path=trimmed_path, fps=30)
    assert out_path == trimmed_path
    assert trimmed_path.exists()
    assert has_audio_stream(trimmed_path)
    probed = probe_video(trimmed_path)
    assert 2.8 <= new_dur <= 3.7
    assert abs(probed.duration - new_dur) <= 0.15


def test_plan_speech_keep_segments_unions_quiet_words_and_guards(tmp_path: Path) -> None:
    src_video = _make_synthetic_tone_silence_tone(tmp_path / "tone_silence_tone.mp4")

    # Quiet spoken words covering the silent gap should prevent cutting across them
    bridge_words = [
        WordTiming(1.6, 2.4, "quietly"),
        WordTiming(2.5, 3.3, "speaking"),
    ]
    keep_with_words = plan_speech_keep_segments(
        src_video,
        start=0.0,
        duration=5.0,
        words=bridge_words,
        min_silence_sec=0.7,
        pad_sec=0.12,
    )
    assert keep_with_words == [(0.0, 5.0)]

    # Continuous tone (no silence) -> no-op
    loud_video = _make_synthetic_continuous_tone(tmp_path / "loud.mp4", duration=3.0)
    assert plan_speech_keep_segments(loud_video, start=0.0, duration=3.0) == [(0.0, 3.0)]

    # High min_keep_ratio guard -> no-op when kept duration falls below threshold
    guarded = plan_speech_keep_segments(
        src_video,
        start=0.0,
        duration=5.0,
        min_keep_ratio=0.90,
    )
    assert guarded == [(0.0, 5.0)]


def test_remap_words_nonzero_clip_start_and_partial_overlap() -> None:
    words = [
        WordTiming(10.5, 11.0, "kept_start", prob=0.9),
        WordTiming(11.4, 12.2, "partial_left", prob=0.8),
        WordTiming(12.3, 12.8, "in_gap", prob=0.7),
        WordTiming(13.2, 13.8, "partial_right", prob=0.85),
    ]
    # Clip starts at 10.0; keep [0.0, 1.6] and [3.4, 5.0]
    remapped = remap_words_for_keep_segments(words, clip_start=10.0, keep_segments=[(0.0, 1.6), (3.4, 5.0)])
    assert [w.word for w in remapped] == ["kept_start", "partial_left", "partial_right"]
    assert remapped[0] == WordTiming(0.5, 1.0, "kept_start", prob=0.9)
    assert remapped[1] == WordTiming(1.4, 1.6, "partial_left", prob=0.8)
    assert remapped[2] == WordTiming(1.6, 2.0, "partial_right", prob=0.85)


def test_trim_source_segment_video_only_graceful(tmp_path: Path) -> None:
    vid_only = _make_synthetic_video_only(tmp_path / "video_only.mp4", duration=4.0)
    assert not has_audio_stream(vid_only)

    # plan_speech_keep_segments returns no-op for video without audio
    assert plan_speech_keep_segments(vid_only, start=0.0, duration=4.0) == [(0.0, 4.0)]

    # trim_source_segment handles multi-segment concat cleanly without audio
    out_path, new_dur = trim_source_segment(
        vid_only,
        start=0.0,
        keep_segments=[(0.0, 1.0), (2.5, 3.5)],
        output_path=tmp_path / "trimmed_no_audio.mp4",
        fps=30,
    )
    assert out_path.exists()
    assert not has_audio_stream(out_path)
    assert 1.7 <= new_dur <= 2.3
