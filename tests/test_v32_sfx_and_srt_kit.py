"""Tests for v3.2 DMCA-safe procedural FFmpeg SFX stingers and Publish Kit .srt bundling."""

from __future__ import annotations

import array
import subprocess
import wave
import zipfile
from pathlib import Path

import pytest

import dropzone_clipper.publish_kit as publish_kit_mod
from dropzone_clipper.publish_kit import build_publish_kit
from dropzone_clipper.sfx import (
    VALID_SFX_PRESETS,
    build_sfx_filter_chain,
    normalize_sfx_preset,
)


def _wav_window_peak(wav_path: Path, start_sec: float, end_sec: float) -> float:
    """Return normalized peak sample amplitude in [0.0, 1.0] across [start_sec, end_sec]."""
    with wave.open(str(wav_path), "rb") as wf:
        sr = wf.getframerate()
        nch = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        assert sampwidth == 2, f"Expected 16-bit PCM WAV, got {sampwidth * 8}-bit"
        nframes = wf.getnframes()
        raw = wf.readframes(nframes)

    samples = array.array("h")
    samples.frombytes(raw)
    i0 = max(0, int(start_sec * sr)) * nch
    i1 = min(len(samples), int(end_sec * sr) * nch)
    if i1 <= i0:
        return 0.0
    peak_int = max(abs(s) for s in samples[i0:i1])
    return peak_int / 32768.0


# ---------------------------------------------------------------------------
# 1. Procedural SFX unit tests (sfx.py)
# ---------------------------------------------------------------------------


def test_normalize_sfx_preset() -> None:
    assert VALID_SFX_PRESETS == ("subtle", "punchy", "none")
    assert normalize_sfx_preset("subtle") == "subtle"
    assert normalize_sfx_preset("PUNCHY") == "punchy"
    assert normalize_sfx_preset("  None ") == "none"
    assert normalize_sfx_preset("") == "subtle"
    assert normalize_sfx_preset(None) == "subtle"
    assert normalize_sfx_preset("loud_unknown") == "subtle"


def test_build_sfx_filter_chain_disabled_and_invalid_ranges() -> None:
    assert build_sfx_filter_chain(5.0, preset="none") is None
    assert build_sfx_filter_chain(5.0, preset="NONE") is None
    assert build_sfx_filter_chain(0.1, preset="subtle") is None
    assert build_sfx_filter_chain(0.0, preset="punchy") is None
    assert build_sfx_filter_chain(-2.0, preset="subtle") is None
    # Duration 0.14 leaves no valid timestamps inside [0.0, duration - 0.15]
    assert build_sfx_filter_chain(0.14, preset="subtle", hook_time=0.0) is None
    # No hook and all impacts out of range
    assert build_sfx_filter_chain(3.0, preset="subtle", hook_time=None, impact_times=[-0.5, 2.9, 5.0]) is None
    assert build_sfx_filter_chain(3.0, preset="subtle", hook_time=None, impact_times=()) is None


def test_build_sfx_filter_chain_dedup_spacing_and_cap() -> None:
    chain = build_sfx_filter_chain(
        15.0,
        preset="subtle",
        hook_time=0.08,
        impact_times=[10.0, 0.5, 1.0, 1.5, 1.5, 1.9, 3.0, 4.5, 6.0, 8.0, 14.95],
        sample_rate=48000,
        out_label="custom_sfx",
    )
    assert chain is not None
    # Selected triggers: 0.08 (hook) + 1.5, 3.0, 4.5, 6.0 (4 impacts) = 5 triggers -> 10 layers
    assert "amix=inputs=10:duration=longest:normalize=0" in chain
    assert "atrim=0:15.000" in chain
    assert chain.endswith("[custom_sfx]")
    for ms in (80, 1500, 3000, 4500, 6000):
        assert f"adelay={ms}|{ms}" in chain
    # Dropped triggers (<1.2s spacing, capped >5, or > duration - 0.15)
    for dropped_ms in (500, 1000, 1900, 8000, 10000, 14950):
        assert f"adelay={dropped_ms}|{dropped_ms}" not in chain


def test_build_sfx_filter_chain_zero_hook_omits_zero_delay() -> None:
    chain = build_sfx_filter_chain(3.0, preset="subtle", hook_time=0.0, impact_times=())
    assert chain is not None
    assert "adelay=" not in chain
    assert "amix=inputs=2:duration=longest:normalize=0" in chain
    assert chain.endswith("[sfx_bed]")


# ---------------------------------------------------------------------------
# 2. Real FFmpeg execution test for subtle & punchy presets
# ---------------------------------------------------------------------------


def test_build_sfx_filter_chain_real_ffmpeg_subtle_and_punchy(tmp_path: Path) -> None:
    peaks_by_preset: dict[str, tuple[float, float]] = {}

    for preset in ("subtle", "punchy"):
        sfx_chain = build_sfx_filter_chain(
            3.0,
            preset=preset,
            hook_time=0.08,
            impact_times=[1.5],
            sample_rate=48000,
            out_label="sfx_bed",
        )
        assert sfx_chain is not None

        out_wav = tmp_path / f"sfx_{preset}.wav"
        fc = f"{sfx_chain};[0:a][sfx_bed]amix=inputs=2:duration=first:normalize=0[outa]"
        cmd = [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=48000:cl=stereo:d=3.0",
            "-filter_complex",
            fc,
            "-map",
            "[outa]",
            "-c:a",
            "pcm_s16le",
            str(out_wav),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        assert res.returncode == 0, f"ffmpeg failed for {preset}: {res.stderr}"
        assert out_wav.is_file() and out_wav.stat().st_size > 1000

        with wave.open(str(out_wav), "rb") as wf:
            assert wf.getnchannels() == 2
            assert wf.getframerate() == 48000
            dur = wf.getnframes() / float(wf.getframerate())
            assert dur == pytest.approx(3.0, abs=0.05)

        hook_peak = _wav_window_peak(out_wav, 0.06, 0.35)
        mid_silence = _wav_window_peak(out_wav, 0.60, 1.30)
        impact_peak = _wav_window_peak(out_wav, 1.48, 1.75)
        tail_silence = _wav_window_peak(out_wav, 2.10, 2.90)

        assert hook_peak > 0.05, f"Expected audible hook peak for {preset}, got {hook_peak}"
        assert impact_peak > 0.05, f"Expected audible impact peak for {preset}, got {impact_peak}"
        assert mid_silence < 1e-3, f"Expected silence between stingers for {preset}, got {mid_silence}"
        assert tail_silence < 1e-3, f"Expected silence in tail for {preset}, got {tail_silence}"

        peaks_by_preset[preset] = (hook_peak, impact_peak)

    # Punchy preset must be louder than subtle for both hook and impact stingers
    assert peaks_by_preset["punchy"][0] > peaks_by_preset["subtle"][0] * 1.4
    assert peaks_by_preset["punchy"][1] > peaks_by_preset["subtle"][1] * 1.4


# ---------------------------------------------------------------------------
# 3. Publish Kit .srt bundling tests (publish_kit.py)
# ---------------------------------------------------------------------------


def _stub_publish_kit_probes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(publish_kit_mod, "extract_cover_frame", lambda *_a, **_kw: None)
    monkeypatch.setattr(publish_kit_mod, "_probe_media_info", lambda _p: None)
    monkeypatch.setattr(publish_kit_mod, "_probe_audio_channels", lambda _p: 2)


def test_build_publish_kit_includes_explicit_srt(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_publish_kit_probes(monkeypatch)
    mp4 = tmp_path / "clip_explicit.mp4"
    mp4.write_bytes(b"fake-mp4")
    srt = tmp_path / "custom_subs.srt"
    srt_content = "1\n00:00:00,000 --> 00:00:01,500\nINSANE CLUTCH\n"
    srt.write_text(srt_content, encoding="utf-8")

    kit = build_publish_kit(
        {
            "clip": str(mp4),
            "hook": "INSANE CLUTCH",
            "start": 0.0,
            "end": 10.0,
            "srt": str(srt),
        }
    )

    assert kit["srt"] == str(srt)
    with zipfile.ZipFile(kit["kit_path"], "r") as zf:
        assert srt.name in zf.namelist()
        assert zf.read(srt.name).decode("utf-8") == srt_content


def test_build_publish_kit_detects_sibling_srt_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_publish_kit_probes(monkeypatch)
    mp4 = tmp_path / "clip_sibling.mp4"
    mp4.write_bytes(b"fake-mp4")
    sibling_srt = mp4.with_suffix(".srt")
    sibling_srt.write_text("1\n00:00:00,000 --> 00:00:02,000\nNO WAY\n", encoding="utf-8")

    kit = build_publish_kit(
        {
            "clip": str(mp4),
            "hook": "NO WAY",
            "start": 0.0,
            "end": 8.0,
        }
    )

    assert kit["srt"] == str(sibling_srt)
    with zipfile.ZipFile(kit["kit_path"], "r") as zf:
        assert sibling_srt.name in zf.namelist()


def test_build_publish_kit_backward_compat_without_srt(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_publish_kit_probes(monkeypatch)
    mp4 = tmp_path / "clip_no_srt.mp4"
    mp4.write_bytes(b"fake-mp4")

    kit = build_publish_kit(
        {
            "clip": str(mp4),
            "hook": "CLEAN WIN",
            "start": 0.0,
            "end": 12.0,
        }
    )

    assert "srt" not in kit
    assert Path(kit["kit_path"]).is_file()
    with zipfile.ZipFile(kit["kit_path"], "r") as zf:
        names = zf.namelist()
        assert mp4.name in names
        assert f"{mp4.stem}.post.txt" in names
        assert f"{mp4.stem}.edl" in names
        assert f"{mp4.stem}.fcpxml" in names
        assert not any(name.endswith(".srt") for name in names)
