"""Post-ready Publish Kit generator (cover frame, caption/hashtags copy, CMX 3600 EDL, FCPXML 1.10, ZIP bundle)."""

from __future__ import annotations

import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

from .signals import probe_video


def _sec_to_smpte(sec: float, fps: int = 30) -> str:
    """Format seconds as non-drop-frame SMPTE timecode HH:MM:SS:FF."""
    eff_fps = max(1, int(fps))
    total_frames = max(0, int(round(max(0.0, float(sec)) * eff_fps)))
    frames = total_frames % eff_fps
    total_sec = total_frames // eff_fps
    secs = total_sec % 60
    mins = (total_sec // 60) % 60
    hours = total_sec // 3600
    return f"{hours:02d}:{mins:02d}:{secs:02d}:{frames:02d}"


def write_cmx3600_edl(
    edl_path: Path,
    title: str,
    source_name: str,
    start_sec: float,
    end_sec: float,
    fps: int = 30,
) -> Path:
    """Write a standard CMX 3600 EDL timeline for DaVinci Resolve / Premiere Pro / FCP."""
    edl_path.parent.mkdir(parents=True, exist_ok=True)
    dur = max(0.5, float(end_sec) - float(start_sec))
    clean_title = "".join(ch for ch in (title or "QUIKCLIP").upper() if ch.isalnum() or ch in (" ", "_", "-"))[:40] or "QUIKCLIP"
    src_in = _sec_to_smpte(start_sec, fps)
    src_out = _sec_to_smpte(start_sec + dur, fps)
    rec_in = _sec_to_smpte(0.0, fps)
    rec_out = _sec_to_smpte(dur, fps)

    lines = [
        f"TITLE: {clean_title}",
        "FCM: NON-DROP FRAME",
        "",
        f"001  AX       AA/V  C        {src_in} {src_out} {rec_in} {rec_out}",
        f"* FROM CLIP NAME: {source_name}",
        "",
    ]
    edl_path.write_text("\n".join(lines), encoding="utf-8")
    return edl_path


def _probe_audio_channels(media_path: Path) -> int:
    """Probe audio channel count via ffprobe, falling back to 2 on missing/invalid audio."""
    if not media_path.is_file():
        return 2
    try:
        res = subprocess.run(
            [
                "ffprobe",
                "-v", "error",
                "-select_streams", "a:0",
                "-show_entries", "stream=channels",
                "-of", "csv=p=0",
                str(media_path),
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        if res.returncode == 0:
            lines = [ln.strip() for ln in res.stdout.splitlines() if ln.strip()]
            if lines:
                ch = int(lines[0])
                if ch >= 1:
                    return ch
    except (OSError, ValueError):
        pass
    return 2


def write_fcpxml(
    fcpxml_path: Path,
    title: str,
    media_path: Path,
    duration_sec: float,
    fps: int = 30,
    width: int = 1080,
    height: int = 1920,
    hook: str = "",
    audio_channels: int | None = None,
) -> Path:
    """Write a valid FCPXML 1.10 timeline for DaVinci Resolve / Final Cut Pro / Premiere Pro."""
    fcpxml_path.parent.mkdir(parents=True, exist_ok=True)
    eff_fps = max(1, int(fps))
    eff_w = max(1, int(width))
    eff_h = max(1, int(height))
    ch = _probe_audio_channels(media_path) if audio_channels is None else max(1, int(audio_channels))
    audio_layout = "mono" if ch == 1 else "stereo"
    frames = max(1, int(round(max(0.0, float(duration_sec)) * eff_fps)))
    dur_str = f"{frames}/{eff_fps}s"
    frame_dur = f"1/{eff_fps}s"
    clip_title = (title or media_path.stem or "QuiK-Clip").strip()
    media_uri = media_path.resolve().as_uri()

    root = ET.Element("fcpxml", {"version": "1.10"})
    resources = ET.SubElement(root, "resources")
    ET.SubElement(
        resources,
        "format",
        {
            "id": "r1",
            "name": f"FFVideoFormat{eff_w}x{eff_h}p{eff_fps}",
            "frameDuration": frame_dur,
            "width": str(eff_w),
            "height": str(eff_h),
        },
    )
    asset = ET.SubElement(
        resources,
        "asset",
        {
            "id": "r2",
            "name": media_path.name,
            "start": "0s",
            "duration": dur_str,
            "hasVideo": "1",
            "format": "r1",
            "hasAudio": "1",
            "audioSources": "1",
            "audioChannels": str(ch),
            "audioRate": "48000",
        },
    )
    ET.SubElement(asset, "media-rep", {"kind": "original-media", "src": media_uri})

    library = ET.SubElement(root, "library")
    event = ET.SubElement(library, "event", {"name": "QuiK-Clip"})
    project = ET.SubElement(event, "project", {"name": clip_title})
    sequence = ET.SubElement(
        project,
        "sequence",
        {
            "format": "r1",
            "duration": dur_str,
            "tcStart": "0s",
            "tcFormat": "NDF",
            "audioLayout": audio_layout,
            "audioRate": "48k",
        },
    )
    spine = ET.SubElement(sequence, "spine")
    asset_clip = ET.SubElement(
        spine,
        "asset-clip",
        {
            "ref": "r2",
            "offset": "0s",
            "name": clip_title,
            "start": "0s",
            "duration": dur_str,
            "tcFormat": "NDF",
        },
    )
    clean_hook = (hook or "").strip()
    if clean_hook:
        ET.SubElement(asset_clip, "marker", {"start": "0s", "duration": "1s", "value": clean_hook})

    ET.indent(root, space="  ")
    xml_text = '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n' + ET.tostring(root, encoding="unicode") + "\n"
    fcpxml_path.write_text(xml_text, encoding="utf-8")
    return fcpxml_path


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
    fps: int = 30,
) -> dict[str, Any]:
    """Generate cover image, post copy text, CMX 3600 EDL timeline, and ZIP publish kit."""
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
    start_sec = float(clip_entry.get("start") or 0.0)
    end_sec = float(clip_entry.get("end") or (start_sec + 30.0))
    eff_fps = int(clip_entry.get("fps") or fps or 30)
    eff_width = int(clip_entry.get("width") or 1080)
    eff_height = int(clip_entry.get("height") or 1920)
    hook_text = str(clip_entry.get("hook") or "")
    clip_title = hook_text or mp4_path.stem
    edl_path = write_cmx3600_edl(
        Path(f"{stem_base}.edl"),
        title=clip_title,
        source_name=mp4_path.name,
        start_sec=start_sec,
        end_sec=end_sec,
        fps=eff_fps,
    )
    fcpxml_path = write_fcpxml(
        Path(f"{stem_base}.fcpxml"),
        title=clip_title,
        media_path=mp4_path,
        duration_sec=max(0.5, end_sec - start_sec),
        fps=eff_fps,
        width=eff_width,
        height=eff_height,
        hook=hook_text,
    )

    zip_path = Path(f"{stem_base}.kit.zip")
    bundle_files: list[Path] = [mp4_path, post_path, edl_path, fcpxml_path]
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

    return {
        "cover": str(cover_path) if cover_path else None,
        "post_file": str(post_path),
        "post_text": post_text.strip(),
        "edl": str(edl_path),
        "fcpxml": str(fcpxml_path),
        "kit_path": str(zip_path),
    }
