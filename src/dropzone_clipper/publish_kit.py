"""Post-ready Publish Kit generator (cover frame, caption/hashtags copy, ZIP bundle)."""

from __future__ import annotations

import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any

from .signals import probe_video


def extract_cover_frame(
    mp4_path: Path,
    cover_path: Path | None = None,
    at_sec: float | None = None,
) -> Path | None:
    """Extract a single crisp JPEG cover thumbnail from a rendered MP4 clip."""
    if not mp4_path.is_file():
        return None
    out = cover_path or mp4_path.with_suffix(".cover.jpg")
    out.parent.mkdir(parents=True, exist_ok=True)

    ts = at_sec
    if ts is None:
        try:
            meta = probe_video(mp4_path)
            ts = min(1.5, max(0.2, meta.duration * 0.2)) if meta.duration > 0.5 else 0.0
        except Exception:  # noqa: BLE001
            ts = 0.5

    cmd = [
        "ffmpeg",
        "-y",
        "-v", "error",
        "-ss", f"{max(0.0, float(ts)):.3f}",
        "-i", str(mp4_path),
        "-frames:v", "1",
        "-q:v", "2",
        str(out),
    ]
    res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    if res.returncode != 0 or not out.is_file():
        # Retry at t=0.0 for ultra-short clips
        cmd_zero = [
            "ffmpeg",
            "-y",
            "-v", "error",
            "-i", str(mp4_path),
            "-frames:v", "1",
            "-q:v", "2",
            str(out),
        ]
        res2 = subprocess.run(cmd_zero, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        if res2.returncode != 0 or not out.is_file():
            sys.stderr.write(f"[warn] cover extraction failed for {mp4_path.name}: {res2.stderr[-200:]}\n")
            return None
    return out


def format_post_copy(
    hook: str,
    hashtags: list[str] | tuple[str, ...] = ("#shorts", "#gaming", "#clips"),
    music_credit: str | None = None,
) -> str:
    """Format one combined description + hashtags block (capped at 4 hashtags)."""
    clean_hook = (hook or "Watch till the end").strip()
    tags: list[str] = []
    for raw in hashtags:
        t = str(raw).strip()
        if not t:
            continue
        if not t.startswith("#"):
            t = f"#{t}"
        if t not in tags:
            tags.append(t)
        if len(tags) >= 4:
            break
    if not tags:
        tags = ["#shorts", "#gaming", "#clips"]

    lines = [clean_hook]
    if music_credit:
        lines.append(music_credit.strip())
    lines.append(" ".join(tags))
    return "\n".join(lines) + "\n"


def write_post_copy(
    post_path: Path,
    hook: str,
    hashtags: list[str] | tuple[str, ...] = ("#shorts", "#gaming", "#clips"),
    music_credit: str | None = None,
) -> tuple[Path, str]:
    """Write ready-to-paste post copy text file and return (path, text)."""
    post_path.parent.mkdir(parents=True, exist_ok=True)
    text = format_post_copy(hook=hook, hashtags=hashtags, music_credit=music_credit)
    post_path.write_text(text, encoding="utf-8")
    return post_path, text


def build_publish_kit(
    clip_entry: dict[str, Any],
    default_hashtags: list[str] | tuple[str, ...] = ("#shorts", "#gaming", "#clips"),
) -> dict[str, Any]:
    """Generate cover image, post copy text, and ZIP publish kit for a rendered clip dict."""
    raw_mp4 = clip_entry.get("clip") or clip_entry.get("mp4")
    if not raw_mp4:
        return {}
    mp4_path = Path(str(raw_mp4))
    if not mp4_path.is_file():
        return {}

    stem_base = mp4_path.with_suffix("")
    cover_path = extract_cover_frame(mp4_path, Path(f"{stem_base}.cover.jpg"))
    post_path, post_text = write_post_copy(
        Path(f"{stem_base}.post.txt"),
        hook=str(clip_entry.get("hook") or ""),
        hashtags=default_hashtags,
        music_credit=clip_entry.get("music_credit"),
    )

    zip_path = Path(f"{stem_base}.kit.zip")
    bundle_files: list[Path] = [mp4_path, post_path]
    if cover_path is not None and cover_path.is_file():
        bundle_files.append(cover_path)
    meta_raw = clip_entry.get("meta")
    if meta_raw and Path(str(meta_raw)).is_file():
        bundle_files.append(Path(str(meta_raw)))
    ass_raw = clip_entry.get("ass")
    if ass_raw and Path(str(ass_raw)).is_file():
        bundle_files.append(Path(str(ass_raw)))

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        seen: set[str] = set()
        for fpath in bundle_files:
            if fpath.name in seen:
                continue
            seen.add(fpath.name)
            zf.write(fpath, arcname=fpath.name)

    kit_info: dict[str, Any] = {
        "cover": str(cover_path) if cover_path else None,
        "post_file": str(post_path),
        "post_text": post_text.strip(),
        "kit_path": str(zip_path),
    }
    return kit_info
