"""Cross-platform hardware acceleration detection for FFmpeg, PyTorch, and faster-whisper."""

from __future__ import annotations

import functools
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

_KNOWN_H264_ENCODERS: tuple[str, ...] = (
    "h264_nvenc",
    "h264_videotoolbox",
    "h264_amf",
    "h264_qsv",
    "h264_vaapi",
    "libx264",
)


def _torch_cuda_available() -> bool:
    try:
        import torch

        return bool(torch.cuda.is_available())
    except Exception:  # noqa: BLE001
        return False


def _torch_mps_available() -> bool:
    try:
        import torch

        mps_backend = getattr(torch.backends, "mps", None)
        return bool(mps_backend is not None and mps_backend.is_available())
    except Exception:  # noqa: BLE001
        return False


def _has_nvidia_gpu() -> bool:
    smi = shutil.which("nvidia-smi")
    if smi:
        try:
            res = subprocess.run(
                [smi],
                check=False,
                capture_output=True,
                timeout=5,
            )
            if res.returncode == 0:
                return True
        except (OSError, subprocess.SubprocessError):
            pass
    return _torch_cuda_available()


@functools.lru_cache(maxsize=8)
def detect_available_encoders(ffmpeg_bin: str = "ffmpeg") -> list[str]:
    """Query FFmpeg for supported H.264 encoders; falls back to ['libx264'] on error."""
    try:
        res = subprocess.run(
            [ffmpeg_bin, "-hide_banner", "-encoders"],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
        if res.returncode != 0:
            return ["libx264"]
        tokens: set[str] = set()
        for line in res.stdout.splitlines():
            parts = line.split()
            if len(parts) >= 2:
                tokens.add(parts[1])
            elif len(parts) == 1:
                tokens.add(parts[0])
        found = [enc for enc in _KNOWN_H264_ENCODERS if enc in tokens]
        return found if found else ["libx264"]
    except (OSError, subprocess.SubprocessError):
        return ["libx264"]


def detect_best_encoder(preferred: str = "auto", fallback: str = "libx264") -> str:
    """Resolve the best available H.264 encoder for the current platform/GPU."""
    pref = (preferred or "").strip()
    if pref and pref != "auto":
        return pref

    available = set(detect_available_encoders())
    if "h264_nvenc" in available and _has_nvidia_gpu():
        return "h264_nvenc"
    if "h264_videotoolbox" in available and sys.platform == "darwin":
        return "h264_videotoolbox"
    if "h264_amf" in available and os.name == "nt":
        return "h264_amf"
    if "h264_qsv" in available:
        return "h264_qsv"
    if (
        "h264_vaapi" in available
        and sys.platform.startswith("linux")
        and Path("/dev/dri/renderD128").exists()
    ):
        return "h264_vaapi"
    return fallback


def detect_torch_device(preferred: str = "auto") -> str:
    """Detect the best available PyTorch device ('cuda', 'mps', or 'cpu')."""
    has_cuda = _torch_cuda_available()
    has_mps = _torch_mps_available()
    best = "cuda" if has_cuda else ("mps" if has_mps else "cpu")

    pref = (preferred or "auto").strip().lower()
    if not pref or pref == "auto":
        return best
    if pref == "cuda" or pref.startswith("cuda:"):
        if has_cuda:
            return pref
        return "mps" if has_mps else "cpu"
    if pref == "mps":
        return "mps" if has_mps else "cpu"
    return pref


def resolve_whisper_device(
    preferred_device: str = "auto",
    preferred_compute: str = "int8_float16",
) -> tuple[str, str]:
    """Resolve CTranslate2 / faster-whisper (device, compute_type) pair (CUDA or CPU only)."""
    pref = (preferred_device or "auto").strip().lower()
    if pref in ("auto", "cuda") and _torch_cuda_available():
        return ("cuda", preferred_compute)
    return ("cpu", "int8")


def probe_hardware_summary() -> dict[str, Any]:
    """Return a concise cross-platform hardware capability summary."""
    whisper_dev, _ = resolve_whisper_device()
    return {
        "platform": sys.platform,
        "best_encoder": detect_best_encoder(),
        "available_encoders": list(detect_available_encoders()),
        "torch_device": detect_torch_device(),
        "whisper_device": whisper_dev,
    }
