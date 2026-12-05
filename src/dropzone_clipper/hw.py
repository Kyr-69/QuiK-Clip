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


def _ctranslate2_cuda_available() -> bool:
    try:
        import ctranslate2

        return int(ctranslate2.get_cuda_device_count()) > 0
    except Exception:  # noqa: BLE001
        return _torch_cuda_available()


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


def find_vaapi_device() -> str | None:
    """Scan /dev/dri/renderD* and return the first usable Linux DRM render node, or None."""
    default_dev = Path("/dev/dri/renderD128")
    if default_dev.exists():
        return str(default_dev)
    dri_dir = Path("/dev/dri")
    if not dri_dir.exists():
        return None
    try:
        for cand in sorted(dri_dir.glob("renderD*")):
            if cand.exists():
                return str(cand)
    except OSError:
        return None
    return None


@functools.lru_cache(maxsize=8)
def detect_available_encoders(ffmpeg_bin: str = "ffmpeg") -> tuple[str, ...]:
    """Query FFmpeg for supported H.264 encoders; falls back to ('libx264',) on error."""
    try:
        res = subprocess.run(
            [ffmpeg_bin, "-hide_banner", "-encoders"],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
        if res.returncode != 0:
            return ("libx264",)
        tokens: set[str] = set()
        for line in res.stdout.splitlines():
            parts = line.split()
            if len(parts) >= 2:
                tokens.add(parts[1])
            elif len(parts) == 1:
                tokens.add(parts[0])
        found = tuple(enc for enc in _KNOWN_H264_ENCODERS if enc in tokens)
        return found if found else ("libx264",)
    except (OSError, subprocess.SubprocessError):
        return ("libx264",)


@functools.lru_cache(maxsize=16)
def _probe_encoder_works(encoder: str) -> bool:
    """Verify an H.264 encoder initializes and encodes 1 synthetic frame via FFmpeg."""
    if not encoder:
        return False
    if encoder == "h264_vaapi":
        dev = find_vaapi_device()
        if not dev:
            return False
        cmd = [
            "ffmpeg", "-hide_banner", "-v", "error",
            "-vaapi_device", dev,
            "-f", "lavfi", "-i", "color=c=black:s=256x256:d=0.05",
            "-vf", "format=nv12,hwupload",
            "-frames:v", "1", "-c:v", "h264_vaapi",
            "-f", "null", "-",
        ]
    else:
        cmd = [
            "ffmpeg", "-hide_banner", "-v", "error",
            "-f", "lavfi", "-i", "color=c=black:s=256x256:d=0.05",
            "-frames:v", "1", "-c:v", encoder,
            "-pix_fmt", "yuv420p",
            "-f", "null", "-",
        ]
    try:
        res = subprocess.run(
            cmd,
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
        return res.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


_ORIG_TORCH_CUDA_AVAILABLE = _torch_cuda_available
_ORIG_CT2_CUDA_AVAILABLE = _ctranslate2_cuda_available
_ORIG_DETECT_AVAILABLE_ENCODERS = detect_available_encoders
_ORIG_PROBE_ENCODER_WORKS = _probe_encoder_works


def _should_probe_encoders(probe: bool | None) -> bool:
    if probe is not None:
        return probe
    if _probe_encoder_works is not _ORIG_PROBE_ENCODER_WORKS:
        return True
    return detect_available_encoders is _ORIG_DETECT_AVAILABLE_ENCODERS


def detect_encoder_chain(
    preferred: str = "auto",
    fallback: str = "libx264",
    probe: bool | None = None,
) -> list[str]:
    """Return ordered list of usable H.264 encoders ending with fallback ('libx264')."""
    pref = (preferred or "").strip()
    fb = (fallback or "libx264").strip() or "libx264"
    if pref and pref != "auto":
        chain = [pref]
        if fb and fb not in chain:
            chain.append(fb)
        return chain

    available = set(detect_available_encoders())
    candidates: list[str] = []
    if "h264_nvenc" in available and _has_nvidia_gpu():
        candidates.append("h264_nvenc")
    if "h264_videotoolbox" in available and sys.platform == "darwin":
        candidates.append("h264_videotoolbox")
    if "h264_amf" in available and os.name == "nt":
        candidates.append("h264_amf")
    if "h264_qsv" in available:
        candidates.append("h264_qsv")
    if (
        "h264_vaapi" in available
        and sys.platform.startswith("linux")
        and find_vaapi_device() is not None
    ):
        candidates.append("h264_vaapi")

    if _should_probe_encoders(probe):
        working = [enc for enc in candidates if _probe_encoder_works(enc)]
    else:
        working = candidates

    if fb and fb not in working:
        working.append(fb)
    return working if working else ["libx264"]


def detect_best_encoder(preferred: str = "auto", fallback: str = "libx264") -> str:
    """Resolve the best available H.264 encoder for the current platform/GPU."""
    return detect_encoder_chain(preferred=preferred, fallback=fallback)[0]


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
    wants_cuda = pref in ("auto", "cuda") or pref.startswith("cuda:")
    if not wants_cuda:
        return ("cpu", "int8")
    if (
        _torch_cuda_available is not _ORIG_TORCH_CUDA_AVAILABLE
        and _ctranslate2_cuda_available is _ORIG_CT2_CUDA_AVAILABLE
    ):
        has_cuda = _torch_cuda_available()
    else:
        has_cuda = _ctranslate2_cuda_available()
    if has_cuda:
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
