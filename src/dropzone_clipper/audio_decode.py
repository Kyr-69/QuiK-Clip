"""Structured audio decoding & QA inspection (ffprobe, loudnorm/astats, Silero VAD, ASR confidence)."""

from __future__ import annotations

import json
import math
import re
import subprocess
import tempfile
import wave
from pathlib import Path
from typing import Any

import numpy as np

from .config import Config
from .signals import WordTiming, transcribe_audio

_LOUDNORM_JSON_RE = re.compile(r"\{[^{}]*\"input_i\"[^{}]*\}", re.DOTALL)
_ASTATS_PATTERNS: dict[str, re.Pattern[str]] = {
    "peak_level_db": re.compile(r"Peak level dB:\s*([^\s]+)"),
    "rms_level_db": re.compile(r"RMS level dB:\s*([^\s]+)"),
    "flat_factor": re.compile(r"Flat factor:\s*([^\s]+)"),
    "clipped_samples": re.compile(r"Clipped samples:\s*(\d+)"),
}
_SILENCE_DB_THRESHOLD = -45.0
_MAX_LOW_CONF_WORDS = 25


def _parse_finite_float(raw: Any, *, digits: int | None = None) -> float | None:
    if raw is None:
        return None
    try:
        val = float(str(raw).strip())
    except (TypeError, ValueError):
        return None
    if not math.isfinite(val):
        return None
    return round(val, digits) if digits is not None else val


def _parse_int(raw: Any) -> int | None:
    if raw is None:
        return None
    try:
        val = int(float(str(raw).strip()))
    except (TypeError, ValueError):
        return None
    return val


def _probe_audio_stream(src_path: Path) -> dict[str, Any]:
    """Probe audio stream metadata via ffprobe."""
    cmd = [
        "ffprobe",
        "-v", "quiet",
        "-print_format", "json",
        "-select_streams", "a:0",
        "-show_streams",
        "-show_format",
        str(src_path),
    ]
    res = subprocess.run(cmd, check=False, capture_output=True, text=True, timeout=30)
    if res.returncode != 0:
        err = (res.stderr or "").strip() or f"ffprobe exited with code {res.returncode}"
        raise RuntimeError(f"ffprobe failed for {src_path}: {err}")
    data = json.loads(res.stdout or "{}")
    streams = data.get("streams") or []
    if not streams:
        raise ValueError(f"No audio stream found in {src_path}")
    astream = streams[0]
    fmt = data.get("format") or {}

    channels = int(astream.get("channels") or 0)
    layout = str(astream.get("channel_layout") or "").strip()
    if not layout:
        layout = "mono" if channels == 1 else ("stereo" if channels == 2 else "")
    duration = _parse_finite_float(astream.get("duration") or fmt.get("duration"), digits=3) or 0.0
    bit_rate = _parse_int(astream.get("bit_rate") or fmt.get("bit_rate"))
    return {
        "codec": str(astream.get("codec_name") or ""),
        "sample_rate": int(astream.get("sample_rate") or 0),
        "channels": channels,
        "channel_layout": layout,
        "bit_rate": bit_rate,
        "duration": duration,
    }


def _ffmpeg_window_args(start: float, duration: float | None) -> list[str]:
    args: list[str] = []
    if start > 0.0:
        args.extend(["-ss", f"{start:.3f}"])
    if duration is not None:
        args.extend(["-t", f"{duration:.3f}"])
    return args


def _measure_loudness_and_dynamics(
    src_path: Path,
    *,
    start: float = 0.0,
    duration: float | None = None,
) -> dict[str, Any]:
    """Run single-pass FFmpeg astats + loudnorm measurement on input audio."""
    cmd = [
        "ffmpeg",
        "-hide_banner",
        *_ffmpeg_window_args(start, duration),
        "-i", str(src_path),
        "-vn",
        "-af", "astats=metadata=1:reset=0,loudnorm=I=-14:TP=-1.0:LRA=11:print_format=json",
        "-f", "null", "-",
    ]
    res = subprocess.run(cmd, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, timeout=120)
    stderr = res.stderr or ""
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg loudness probe failed (code {res.returncode}): {stderr[-400:].strip()}")

    lufs: float | None = None
    true_peak_db: float | None = None
    lra: float | None = None
    ln_match = _LOUDNORM_JSON_RE.search(stderr)
    if ln_match:
        try:
            ln_data = json.loads(ln_match.group(0))
            lufs = _parse_finite_float(ln_data.get("input_i"), digits=2)
            true_peak_db = _parse_finite_float(ln_data.get("input_tp"), digits=2)
            lra = _parse_finite_float(ln_data.get("input_lra"), digits=2)
        except json.JSONDecodeError:
            pass

    overall_idx = stderr.rfind("Overall")
    astats_block = stderr[overall_idx:] if overall_idx != -1 else stderr

    peak_level_db: float | None = None
    rms_level_db: float | None = None
    flat_factor: float | None = None
    clipped_samples: int | None = None

    m_peak = _ASTATS_PATTERNS["peak_level_db"].search(astats_block)
    if m_peak:
        peak_level_db = _parse_finite_float(m_peak.group(1), digits=2)
    m_rms = _ASTATS_PATTERNS["rms_level_db"].search(astats_block)
    if m_rms:
        rms_level_db = _parse_finite_float(m_rms.group(1), digits=2)
    m_flat = _ASTATS_PATTERNS["flat_factor"].search(astats_block)
    if m_flat:
        flat_factor = _parse_finite_float(m_flat.group(1), digits=4)
    m_clip = _ASTATS_PATTERNS["clipped_samples"].search(astats_block)
    if m_clip:
        clipped_samples = _parse_int(m_clip.group(1))

    out: dict[str, Any] = {
        "lufs": lufs,
        "true_peak_db": true_peak_db,
        "lra": lra,
        "peak_level_db": peak_level_db,
        "rms_level_db": rms_level_db,
        "flat_factor": flat_factor,
    }
    if clipped_samples is not None:
        out["clipped_samples"] = clipped_samples
    return out


def _extract_pcm_wav(
    src_path: Path,
    wav_path: Path,
    *,
    start: float = 0.0,
    duration: float | None = None,
) -> Path:
    cmd = [
        "ffmpeg",
        "-y",
        "-v", "error",
        *_ffmpeg_window_args(start, duration),
        "-i", str(src_path),
        "-vn",
        "-ac", "1",
        "-ar", "16000",
        "-c:a", "pcm_s16le",
        str(wav_path),
    ]
    res = subprocess.run(cmd, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, timeout=120)
    if res.returncode != 0 or not wav_path.is_file():
        raise RuntimeError(f"ffmpeg wav extract failed: {(res.stderr or '').strip()}")
    return wav_path


def _extract_listen_mp3_file(
    src_path: Path,
    out_mp3: Path,
    *,
    start: float = 0.0,
    duration: float | None = None,
) -> Path:
    out_mp3.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-v", "error",
        *_ffmpeg_window_args(start, duration),
        "-i", str(src_path),
        "-vn",
        "-ac", "1",
        "-ar", "16000",
        "-b:a", "64k",
        str(out_mp3),
    ]
    res = subprocess.run(cmd, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, timeout=120)
    if res.returncode != 0 or not out_mp3.is_file() or out_mp3.stat().st_size == 0:
        raise RuntimeError(f"ffmpeg listen mp3 extract failed: {(res.stderr or '').strip()}")
    return out_mp3


def _load_wav_mono_float32(wav_path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(wav_path), "rb") as wf:
        rate = wf.getframerate()
        raw = wf.readframes(wf.getnframes())
    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    return samples, rate


def _compute_vad_map(
    samples: np.ndarray,
    sample_rate: int,
    *,
    time_offset: float = 0.0,
) -> dict[str, Any]:
    """Compute Silero VAD speech segments, speech ratio, acoustic silence %, and 1s voice bins."""
    arr = np.asarray(samples, dtype=np.float32).reshape(-1)
    if arr.size == 0 or sample_rate <= 0:
        return {
            "backend": "empty",
            "speech_segments": [],
            "speech_ratio": 0.0,
            "silence_pct": 100.0,
            "voice_bins": [],
        }

    # Acoustic silence percentage over 100ms frames
    frame_len = max(1, int(sample_rate * 0.1))
    silent_frames = 0
    total_frames = 0
    for idx in range(0, arr.size, frame_len):
        chunk = arr[idx : idx + frame_len]
        if chunk.size == 0:
            continue
        rms = float(np.sqrt(np.mean(chunk ** 2)))
        db = max(-60.0, 20.0 * math.log10(rms + 1e-9))
        if db <= _SILENCE_DB_THRESHOLD:
            silent_frames += 1
        total_frames += 1
    silence_pct = round(100.0 * silent_frames / max(1, total_frames), 2)

    # 1-second bin ranges
    step = sample_rate
    bin_ranges: list[tuple[int, int]] = []
    for idx in range(0, arr.size, step):
        end_idx = min(arr.size, idx + step)
        if end_idx - idx >= step // 4 or not bin_ranges:
            bin_ranges.append((idx, end_idx))

    bin_dbs: list[float] = []
    for b_start, b_end in bin_ranges:
        chunk = arr[b_start:b_end]
        rms = float(np.sqrt(np.mean(chunk ** 2)))
        bin_dbs.append(round(max(-60.0, 20.0 * math.log10(rms + 1e-9)), 2))

    speech_segments: list[dict[str, float]] = []
    voice_ratios: list[float] = []
    backend = "silero_vad"

    try:
        from faster_whisper.vad import get_speech_timestamps

        raw_segs = get_speech_timestamps(arr, sampling_rate=sample_rate)
        spans: list[tuple[int, int]] = []
        speech_samples = 0
        for seg in raw_segs:
            s_i = max(0, int(seg.get("start", 0)))
            e_i = min(arr.size, int(seg.get("end", 0)))
            if e_i <= s_i:
                continue
            spans.append((s_i, e_i))
            speech_samples += e_i - s_i
            speech_segments.append({
                "start": round(time_offset + s_i / float(sample_rate), 3),
                "end": round(time_offset + e_i / float(sample_rate), 3),
            })

        for b_start, b_end in bin_ranges:
            b_len = float(max(1, b_end - b_start))
            overlap = 0.0
            for s_i, e_i in spans:
                if e_i <= b_start:
                    continue
                if s_i >= b_end:
                    break
                overlap += max(0.0, min(float(b_end), float(e_i)) - max(float(b_start), float(s_i)))
            voice_ratios.append(round(max(0.0, min(1.0, overlap / b_len)), 3))

        speech_ratio = round(max(0.0, min(1.0, speech_samples / float(arr.size))), 3)
    except Exception:  # noqa: BLE001
        backend = "spectral_fallback"
        speech_samples = 0
        active_start: int | None = None
        for idx_bin, (b_start, b_end) in enumerate(bin_ranges):
            chunk = arr[b_start:b_end]
            rms = float(np.sqrt(np.mean(chunk ** 2)))
            ratio = 0.0
            if rms >= 5e-3:
                spec = np.abs(np.fft.rfft(chunk))
                power = spec ** 2
                total_pow = float(np.sum(power))
                if total_pow > 1e-12:
                    freqs = np.fft.rfftfreq(chunk.size, d=1.0 / float(sample_rate))
                    speech_mask = (freqs >= 300.0) & (freqs <= 3400.0)
                    ratio = max(0.0, min(1.0, float(np.sum(power[speech_mask])) / total_pow))
            voice_ratios.append(round(ratio, 3))
            if ratio >= 0.5:
                speech_samples += b_end - b_start
                if active_start is None:
                    active_start = b_start
            else:
                if active_start is not None:
                    speech_segments.append({
                        "start": round(time_offset + active_start / float(sample_rate), 3),
                        "end": round(time_offset + b_start / float(sample_rate), 3),
                    })
                    active_start = None
            if idx_bin == len(bin_ranges) - 1 and active_start is not None:
                speech_segments.append({
                    "start": round(time_offset + active_start / float(sample_rate), 3),
                    "end": round(time_offset + b_end / float(sample_rate), 3),
                })
        speech_ratio = round(max(0.0, min(1.0, speech_samples / float(arr.size))), 3)

    t0 = int(round(time_offset))
    voice_bins = [
        {"t": t0 + i, "voice_ratio": voice_ratios[i], "db": bin_dbs[i]}
        for i in range(len(bin_ranges))
    ]
    return {
        "backend": backend,
        "speech_segments": speech_segments,
        "speech_ratio": speech_ratio,
        "silence_pct": silence_pct,
        "voice_bins": voice_bins,
    }


def _decode_asr(
    wav_path: Path,
    *,
    config: Config | None,
    time_offset: float,
    low_conf_threshold: float,
) -> dict[str, Any]:
    try:
        words: list[WordTiming] = transcribe_audio(
            wav_path,
            asr_config=config.asr if config is not None else None,
        )
    except Exception as exc:  # noqa: BLE001
        return {
            "enabled": True,
            "error": str(exc),
            "transcript": "",
            "word_count": 0,
            "avg_word_prob": 0.0,
            "low_confidence_words": [],
        }

    transcript = " ".join(w.word.strip() for w in words if w.word and w.word.strip())
    word_count = len(words)
    avg_prob = round(sum(float(w.prob) for w in words) / word_count, 3) if word_count > 0 else 0.0

    low_conf = [
        {
            "start": round(float(w.start) + time_offset, 3),
            "end": round(float(w.end) + time_offset, 3),
            "word": str(w.word),
            "prob": round(float(w.prob), 3),
        }
        for w in words
        if float(w.prob) < low_conf_threshold
    ]
    low_conf.sort(key=lambda item: (item["prob"], item["start"]))
    low_conf = low_conf[:_MAX_LOW_CONF_WORDS]

    return {
        "enabled": True,
        "transcript": transcript,
        "word_count": word_count,
        "avg_word_prob": avg_prob,
        "low_confidence_words": low_conf,
    }


def inspect_audio(
    source: str | Path,
    *,
    config: Config | None = None,
    start: float = 0.0,
    duration: float | None = None,
    transcribe: bool = True,
    low_conf_threshold: float = 0.75,
    extract_listen_mp3: str | Path | None = None,
) -> dict[str, Any]:
    """Decode stream specs, EBU R128 loudness/dynamics, Silero VAD map, and optional ASR confidence flags."""
    src_path = Path(source).expanduser().resolve()
    if not src_path.is_file():
        raise FileNotFoundError(f"Audio source file not found: {src_path}")

    start_sec = float(start)
    if start_sec < 0.0:
        raise ValueError("start must be >= 0.0")
    dur_sec: float | None = None
    if duration is not None:
        dur_sec = float(duration)
        if dur_sec <= 0.0:
            raise ValueError("duration must be > 0.0")
    conf_thresh = max(0.0, min(1.0, float(low_conf_threshold)))

    stream_info = _probe_audio_stream(src_path)
    loudness_info = _measure_loudness_and_dynamics(src_path, start=start_sec, duration=dur_sec)

    listen_audio_path: str | None = None
    tmp_dir = tempfile.TemporaryDirectory(prefix="quik_audio_decode_")
    try:
        wav_path = Path(tmp_dir.name) / "decode_16k.wav"
        _extract_pcm_wav(src_path, wav_path, start=start_sec, duration=dur_sec)
        samples, sample_rate = _load_wav_mono_float32(wav_path)
        vad_info = _compute_vad_map(samples, sample_rate, time_offset=start_sec)

        if transcribe:
            asr_info = _decode_asr(
                wav_path,
                config=config,
                time_offset=start_sec,
                low_conf_threshold=conf_thresh,
            )
        else:
            asr_info = {
                "enabled": False,
                "transcript": "",
                "word_count": 0,
                "avg_word_prob": 0.0,
                "low_confidence_words": [],
            }

        if extract_listen_mp3 is not None:
            out_mp3 = Path(extract_listen_mp3).expanduser().resolve()
            _extract_listen_mp3_file(src_path, out_mp3, start=start_sec, duration=dur_sec)
            listen_audio_path = str(out_mp3)
    finally:
        tmp_dir.cleanup()

    warnings: list[str] = []
    tp = loudness_info.get("true_peak_db")
    if isinstance(tp, (int, float)) and tp > -0.5:
        warnings.append(f"clipping: true_peak_db={tp:.2f} dBTP exceeds -0.5 dBTP")
    clipped = loudness_info.get("clipped_samples")
    if isinstance(clipped, int) and clipped > 0:
        warnings.append(f"clipping: {clipped} clipped sample(s) reported by astats")
    lufs = loudness_info.get("lufs")
    if isinstance(lufs, (int, float)) and abs(lufs + 14.0) > 2.5:
        warnings.append(f"off_target_loudness: lufs={lufs:.2f} LUFS (target -14.0 +/- 2.5 LUFS)")
    silence_pct = float(vad_info.get("silence_pct", 0.0))
    if silence_pct > 40.0:
        warnings.append(f"high_silence: silence_pct={silence_pct:.1f}% exceeds 40%")
    if asr_info.get("error"):
        warnings.append(f"asr_error: {asr_info['error']}")
    low_words = asr_info.get("low_confidence_words") or []
    if low_words:
        warnings.append(
            f"low_confidence_asr: {len(low_words)} word(s) below prob {conf_thresh:.2f}; "
            "add hotwords or run direct listen QA"
        )

    result: dict[str, Any] = {
        "ok": True,
        "source": str(src_path),
        "stream": stream_info,
        "loudness": loudness_info,
        "vad": vad_info,
        "asr": asr_info,
        "warnings": warnings,
    }
    if listen_audio_path is not None:
        result["listen_audio_path"] = listen_audio_path
    return result
