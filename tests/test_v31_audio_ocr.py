"""v3.1 tests: Silero VAD human-voice bins, screen OCR vocab, ASR glossary & phonetic fixer."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import wave
from pathlib import Path
from typing import Any

import numpy as np
import pytest

import dropzone_clipper.signals as sig_mod
from dropzone_clipper.config import DetectionConfig
from dropzone_clipper.selector import _compute_score_breakdown, score_windows
from dropzone_clipper.signals import (
    VideoMeta,
    WordTiming,
    compute_audio_bins,
    compute_voice_activity_bins,
    correct_transcript_words,
    extract_audio_wav,
    extract_screen_vocab,
    harvest_asr_glossary,
    load_or_extract_signals,
)

SAMPLE_CLIP = Path("/mnt/storage/QuiK clip/CLIPPING/work/kush_3596.mp4")


def _write_pcm16_wav(path: Path, samples: np.ndarray, rate: int = 16000) -> Path:
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(samples.astype(np.int16).tobytes())
    return path


def test_correct_transcript_words_fixes_bigram_and_guards_normal_phrases() -> None:
    glossary = ["IShowFlip", "IShowSpeed", "Fortnite"]

    # 2-word phonetic split ("ISO" + "FLIP!") merges with exact start/end + punctuation
    words = [
        WordTiming(0.0, 0.4, "ISO", 0.92),
        WordTiming(0.4, 0.9, "FLIP!", 0.88),
    ]
    fixed = correct_transcript_words(words, glossary)
    assert len(fixed) == 1
    assert fixed[0] == WordTiming(0.0, 0.9, "IShowFlip!", 0.88)

    # Single-word phonetic variant preserves punctuation & timing
    single = [WordTiming(1.0, 1.5, "ISoSpeed?", 0.91)]
    fixed_single = correct_transcript_words(single, glossary)
    assert fixed_single == [WordTiming(1.0, 1.5, "IShowSpeed?", 0.91)]

    # Common everyday English phrases must NOT be corrupted
    normal = [
        WordTiming(2.0, 2.3, "let's", 0.99),
        WordTiming(2.3, 2.6, "go", 0.99),
        WordTiming(2.7, 3.0, "deal", 0.99),
        WordTiming(3.0, 3.3, "with", 0.99),
        WordTiming(3.3, 3.6, "my", 0.99),
        WordTiming(3.6, 3.9, "game.", 0.99),
    ]
    assert correct_transcript_words(normal, glossary) == normal


def test_extract_screen_vocab_live_sample_clip() -> None:
    if not SAMPLE_CLIP.exists() or not shutil.which("tesseract"):
        pytest.skip("sample clip or tesseract unavailable")

    vocab = extract_screen_vocab(SAMPLE_CLIP, max_frames=4)
    lowered = {tok.lower() for tok in vocab}
    assert "ishowflip" in lowered or "ishowspeed" in lowered, f"expected IShowFlip/IShowSpeed in {vocab}"
    for stop in ("shop", "back", "v-bucks", "vbucks", "career"):
        assert stop not in lowered


def test_extract_screen_vocab_skips_wav_and_harvest_glossary_casing_and_cap(tmp_path: Path) -> None:
    wav = tmp_path / "audio.wav"
    wav.write_bytes(b"RIFF")
    assert extract_screen_vocab(wav) == []

    info = tmp_path / "vod.info.json"
    info.write_text(
        json.dumps({
            "title": "INSANE ISHOWFLIP Clutch on Fortnite!",
            "uploader": "IShowSpeed",
            "tags": ["IShowFlip", "Valorant", "shop"],
        }),
        encoding="utf-8",
    )
    chat = [
        {"t": 1.0, "author": "u1", "text": "ISHOWFLIP is crazy"},
        {"t": 2.0, "author": "u2", "text": "IShowFlip W"},
        {"t": 3.0, "author": "u3", "text": "Kukuno clutch"},
        {"t": 4.0, "author": "u4", "text": "Kukuno again"},
        {"t": 5.0, "author": "nightbot", "text": "BotSpamToken BotSpamToken"},
    ]
    extra = [f"CustomTerm{i}" for i in range(45)]
    glossary = harvest_asr_glossary(
        wav,
        info_json=info,
        chat_messages=chat,
        extra_hotwords=["ishowflip", "IShowFlip"],
        ocr_vocab=False,
    )
    assert "IShowFlip" in glossary
    assert "IShowSpeed" in glossary
    assert "Kukuno" in glossary
    assert "BotSpamToken" not in glossary
    # CamelCase beats ALLCAPS/lowercase on dedup
    assert [t for t in glossary if t.lower() == "ishowflip"] == ["IShowFlip"]

    capped = harvest_asr_glossary(extra_hotwords=extra, ocr_vocab=False)
    assert len(capped) == 40


def test_compute_voice_activity_bins_bounds_silence_and_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rate = 16000
    silent = np.zeros(rate * 3, dtype=np.float32)
    ratios = compute_voice_activity_bins(silent, rate, bin_sec=1.0)
    assert len(ratios) == 3
    assert all(0.0 <= r <= 1.0 for r in ratios)
    assert all(r <= 0.1 for r in ratios)

    # compute_audio_bins attaches voice_ratio while preserving existing keys
    wav_path = _write_pcm16_wav(tmp_path / "silent.wav", np.zeros(rate * 2, dtype=np.int16), rate=rate)
    bins = compute_audio_bins(wav_path, bin_sec=1.0)
    assert len(bins) == 2
    for b in bins:
        assert {"t", "db", "centroid", "voice_ratio"}.issubset(b.keys())
        assert 0.0 <= b["voice_ratio"] <= 1.0
        assert b["voice_ratio"] <= 0.1

    # Fallback speech-band energy ratio when faster_whisper.vad is unavailable
    monkeypatch.setitem(sys.modules, "faster_whisper.vad", None)
    t = np.arange(rate, dtype=np.float32) / rate
    speech_band_tone = (0.3 * np.sin(2.0 * np.pi * 1000.0 * t)).astype(np.float32)
    sub_bass_tone = (0.3 * np.sin(2.0 * np.pi * 60.0 * t)).astype(np.float32)
    fb_ratios = compute_voice_activity_bins(
        np.concatenate([np.zeros(rate, dtype=np.float32), sub_bass_tone, speech_band_tone]),
        rate,
        bin_sec=1.0,
    )
    assert len(fb_ratios) == 3
    assert fb_ratios[0] == 0.0
    assert fb_ratios[1] < 0.2
    assert fb_ratios[2] > 0.8


def test_score_windows_prefers_voice_active_peak_over_equal_db_non_voice_spike() -> None:
    # Two identical-dB peaks: t=25..31s (non-voice game explosion) vs t=85..91s (human speech scream)
    audio_bins: list[dict[str, float]] = []
    for t in range(120):
        db = -32.0
        vr = 0.0
        if 25 <= t <= 31:
            db = -6.0
            vr = 0.05
        elif 85 <= t <= 91:
            db = -6.0
            vr = 0.95
        audio_bins.append({"t": float(t), "db": db, "centroid": 1200.0, "voice_ratio": vr})

    det = DetectionConfig(
        max_clips=1,
        min_duration_sec=18.0,
        max_duration_sec=25.0,
        pre_padding_sec=0.0,
        post_padding_sec=0.0,
        min_gap_sec=25.0,
        snap_to_sentence=False,
    )
    clips = score_windows(
        duration=120.0,
        scenes=[],
        audio_bins=audio_bins,
        words=[],
        clip_len=20.0,
        top_k=1,
        detection=det,
    )
    assert len(clips) == 1
    assert clips[0].start <= 88.0 <= clips[0].end

    non_voice_bd = _compute_score_breakdown(20.0, 40.0, audio_bins, None, None)
    voice_bd = _compute_score_breakdown(80.0, 100.0, audio_bins, None, None)
    assert voice_bd["energy"] > non_voice_bd["energy"]


def test_extract_audio_wav_preprocess_speech_and_hotword_cache_invalidation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen_cmds: list[list[str]] = []

    def _fake_run(cmd: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        seen_cmds.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(sig_mod.subprocess, "run", _fake_run)
    extract_audio_wav(tmp_path / "in.mp4", tmp_path / "raw.wav", preprocess_speech=False)
    extract_audio_wav(tmp_path / "in.mp4", tmp_path / "speech.wav", preprocess_speech=True)
    assert "-af" not in seen_cmds[0]
    assert "-af" in seen_cmds[1]
    assert "highpass=f=85,lowpass=f=7500" in seen_cmds[1]

    # Cache invalidates when extra_hotwords changes
    work = tmp_path / "work"
    work.mkdir()
    wav_src = _write_pcm16_wav(tmp_path / "clip.wav", np.zeros(16000, dtype=np.int16), rate=16000)
    asr_calls: list[tuple[str, ...]] = []

    def _fake_transcribe(
        _wav: Path,
        *,
        hotwords: tuple[str, ...] | list[str] = (),
        **_kwargs: Any,
    ) -> list[WordTiming]:
        asr_calls.append(tuple(hotwords))
        return [WordTiming(0.0, 0.5, "ok", 0.99)]

    monkeypatch.setattr(sig_mod, "probe_video", lambda _p: VideoMeta(0, 0, 0.0, 1.0))
    monkeypatch.setattr(sig_mod, "transcribe_audio", _fake_transcribe)

    load_or_extract_signals(wav_src, work, extra_hotwords=["IShowFlip"], ocr_vocab=False)
    load_or_extract_signals(wav_src, work, extra_hotwords=["IShowFlip"], ocr_vocab=False)
    assert len(asr_calls) == 1  # cache hit
    load_or_extract_signals(wav_src, work, extra_hotwords=["IShowSpeed"], ocr_vocab=False)
    assert len(asr_calls) == 2  # invalidated by hotwords change
    assert asr_calls[-1] == ("IShowSpeed",)


def test_select_heatmap_peak_windows_mega_vod() -> None:
    from dropzone_clipper.selector import select_heatmap_peak_windows

    duration = 85542.0
    step = duration / 100.0
    # 100 heatmap buckets across 23.76h VOD with 5 clear peaks + 1 closely spaced neighbor
    peaks = {10: 1.0, 11: 0.98, 28: 0.92, 52: 0.87, 74: 0.81, 91: 0.76}
    heatmap = [
        {
            "t": round((i + 0.5) * step, 2),
            "start": round(i * step, 2),
            "end": round((i + 1) * step, 2),
            "value": peaks.get(i, 0.1 + 0.002 * (i % 10)),
        }
        for i in range(100)
    ]
    # Add a bucket only 20s after bucket 10 to verify min_gap_sec separation
    heatmap.append({"t": round(10.5 * step + 20.0, 2), "start": 0.0, "end": 0.0, "value": 0.99})

    cands = select_heatmap_peak_windows(heatmap, duration=duration, top_k=5, clip_len=30.0, min_gap_sec=45.0)
    assert len(cands) == 5
    # Sorted by start, non-overlapping with >= 45s gap, exact 30s windows within [0, duration]
    for idx, c in enumerate(cands):
        assert 0.0 <= c.start < c.end <= duration
        assert (c.end - c.start) == pytest.approx(30.0, abs=0.05)
        assert c.score_breakdown["energy"] == 0.0
        assert c.score_breakdown["hook"] == 0.0
        assert c.score_breakdown["chat"] == 0.0
        assert c.score_breakdown["voice_bookmark"] is False
        assert c.score_breakdown["heatmap"] == c.score_breakdown["virality"]
        assert c.score_breakdown["heatmap"] >= 76.0
        if idx > 0:
            assert c.start >= cands[idx - 1].end + 45.0 - 1e-3

    # The 20s-neighbor (val=0.99) must be skipped due to min_gap_sec against bucket 10 (val=1.0)
    assert any(c.score_breakdown["heatmap"] == 100.0 for c in cands)
    assert not any(c.score_breakdown["heatmap"] == 99.0 for c in cands)


def test_probe_url_metadata_and_detect_highlights_heatmap_fast_path(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import dropzone_clipper.pipeline as pipeline_mod
    from dropzone_clipper.config import Config, PathsConfig

    fake_json = {
        "id": "qSyo5d-dVzA",
        "title": "IShowSpeed 24 Hour GTA 6 Stream",
        "uploader": "IShowSpeed",
        "duration": 85542,
        "tags": ["GTA6", "IShowSpeed"],
        "subtitles": {},
        "heatmap": [
            {"start_time": 10000.0, "end_time": 10855.0, "value": 1.0},
            {"start_time": 25000.0, "end_time": 25855.0, "value": 0.85},
            {"start_time": 50000.0, "end_time": 50855.0, "value": 0.72},
        ],
    }

    monkeypatch.setattr(
        sig_mod.subprocess,
        "run",
        lambda cmd, **_kw: subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(fake_json), stderr=""),
    )
    meta = sig_mod.probe_url_metadata("https://youtu.be/qSyo5d-dVzA")
    assert meta["id"] == "qSyo5d-dVzA"
    assert meta["duration"] == 85542.0
    assert meta["has_live_chat"] is False
    assert meta["uploader"] == "IShowSpeed"
    assert meta["tags"] == ["GTA6", "IShowSpeed"]
    assert len(meta["heatmap"]) == 3
    assert {"t", "start", "end", "value"} == set(meta["heatmap"][0].keys())

    # detect_highlights must take the fast-path and NEVER invoke ingest_audio_and_chat
    monkeypatch.setattr(pipeline_mod, "probe_url_metadata", lambda *_a, **_kw: meta)
    monkeypatch.setattr(
        pipeline_mod,
        "ingest_audio_and_chat",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("ingest_audio_and_chat must not be called on fast-path")),
    )
    cfg = Config(paths=PathsConfig(work_dir=str(tmp_path / "work")), root_dir=tmp_path)
    res = pipeline_mod.detect_highlights("https://youtu.be/qSyo5d-dVzA", cfg, max_clips=3, clip_len=30.0)
    assert res.get("ok") is True
    assert res["duration"] == 85542.0
    assert res["is_url"] is True
    assert len(res["candidates"]) == 3
    assert res["candidates"][0]["score_breakdown"]["heatmap"] == 100.0
    assert "zero-OOM heatmap fast-path" in capsys.readouterr().err

