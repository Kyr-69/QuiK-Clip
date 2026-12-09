"""Post-ready Publish Kit generator (cover frame, caption/hashtags copy, CMX 3600 EDL, FCPXML 1.10, ZIP bundle)."""

from __future__ import annotations

import json
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

from .render import detect_credit_platform
from .signals import probe_video

_CREDIT_PLATFORM_LABELS: dict[str, str] = {
    "youtube": "YouTube",
    "twitch": "Twitch",
    "kick": "Kick",
}


def _frames_to_smpte(total_frames: int, fps: int = 30) -> str:
    """Format an integer frame count as non-drop-frame SMPTE timecode HH:MM:SS:FF."""
    eff_fps = max(1, int(fps))
    tf = max(0, int(total_frames))
    frames = tf % eff_fps
    total_sec = tf // eff_fps
    secs = total_sec % 60
    mins = (total_sec // 60) % 60
    hours = total_sec // 3600
    return f"{hours:02d}:{mins:02d}:{secs:02d}:{frames:02d}"


def _sec_to_smpte(sec: float, fps: int = 30) -> str:
    """Format seconds as non-drop-frame SMPTE timecode HH:MM:SS:FF."""
    eff_fps = max(1, int(fps))
    total_frames = max(0, int(round(max(0.0, float(sec)) * eff_fps)))
    return _frames_to_smpte(total_frames, eff_fps)


def write_cmx3600_edl(
    edl_path: Path,
    title: str,
    source_name: str,
    start_sec: float,
    end_sec: float,
    fps: int = 30,
    clip_relative: bool = True,
    has_audio: bool = True,
) -> Path:
    """Write a standard CMX 3600 EDL timeline for DaVinci Resolve / Premiere Pro / FCP."""
    edl_path.parent.mkdir(parents=True, exist_ok=True)
    eff_fps = max(1, int(fps))
    dur = max(0.5, float(end_sec) - float(start_sec))
    dur_frames = max(1, int(round(dur * eff_fps)))
    in_frames = 0 if clip_relative else max(0, int(round(max(0.0, float(start_sec)) * eff_fps)))
    out_frames = in_frames + dur_frames

    clean_title = "".join(ch for ch in (title or "QUIKCLIP").upper() if ch.isalnum() or ch in (" ", "_", "-"))[:40] or "QUIKCLIP"
    src_in = _frames_to_smpte(in_frames, eff_fps)
    src_out = _frames_to_smpte(out_frames, eff_fps)
    rec_in = _frames_to_smpte(0, eff_fps)
    rec_out = _frames_to_smpte(dur_frames, eff_fps)
    track_code = "AA/V" if has_audio else "V   "

    lines = [
        f"TITLE: {clean_title}",
        "FCM: NON-DROP FRAME",
        "",
        f"001  AX       {track_code}  C        {src_in} {src_out} {rec_in} {rec_out}",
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


def _probe_media_info(media_path: Path) -> dict[str, Any] | None:
    """Probe rendered media for fps, width, height, duration, audio presence, channels, and sample_rate."""
    if not media_path.is_file():
        return None
    try:
        res = subprocess.run(
            [
                "ffprobe",
                "-v", "error",
                "-print_format", "json",
                "-show_streams",
                "-show_format",
                str(media_path),
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return None
        data = json.loads(res.stdout)
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError, ValueError):
        return None

    streams = data.get("streams") or []
    vstream = next((s for s in streams if s.get("codec_type") == "video"), None)
    if vstream is None:
        return None

    width = int(vstream.get("width") or 0)
    height = int(vstream.get("height") or 0)
    if width <= 0 or height <= 0:
        return None

    fps_val = 0.0
    for key in ("avg_frame_rate", "r_frame_rate"):
        raw_rate = str(vstream.get(key) or "")
        if "/" in raw_rate:
            try:
                num, den = map(float, raw_rate.split("/", 1))
                if den > 0 and num > 0:
                    fps_val = num / den
                    break
            except ValueError:
                continue
    fps_int = max(1, int(round(fps_val))) if fps_val > 0 else 30

    dur_raw = vstream.get("duration") or (data.get("format") or {}).get("duration")
    try:
        duration = float(dur_raw) if dur_raw is not None else 0.0
    except (TypeError, ValueError):
        duration = 0.0

    astream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    has_audio = astream is not None
    channels = 0
    sample_rate = 48000
    if astream is not None:
        try:
            channels = max(1, int(astream.get("channels") or 2))
        except (TypeError, ValueError):
            channels = 2
        try:
            sr = int(astream.get("sample_rate") or 48000)
            if sr > 0:
                sample_rate = sr
        except (TypeError, ValueError):
            sample_rate = 48000

    return {
        "width": width,
        "height": height,
        "fps": fps_int,
        "duration": duration,
        "has_audio": has_audio,
        "channels": channels,
        "sample_rate": sample_rate,
    }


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
    has_audio: bool | None = None,
    audio_sample_rate: int | None = None,
) -> Path:
    """Write a valid FCPXML 1.10 timeline for DaVinci Resolve / Final Cut Pro / Premiere Pro."""
    fcpxml_path.parent.mkdir(parents=True, exist_ok=True)
    probed = _probe_media_info(media_path) if media_path.is_file() else None
    eff_fps = max(1, int(fps))
    eff_w = max(1, int(width))
    eff_h = max(1, int(height))

    if has_audio is None:
        eff_has_audio = bool(probed["has_audio"]) if probed is not None else True
    else:
        eff_has_audio = bool(has_audio)

    if audio_channels is not None:
        ch = max(1, int(audio_channels))
    elif probed is not None and eff_has_audio:
        ch = max(1, int(probed.get("channels") or 2))
    else:
        ch = _probe_audio_channels(media_path) if eff_has_audio else 0

    if audio_sample_rate is not None:
        eff_sr = max(8000, int(audio_sample_rate))
    elif probed is not None and eff_has_audio:
        eff_sr = max(8000, int(probed.get("sample_rate") or 48000))
    else:
        eff_sr = 48000

    audio_layout = "mono" if ch == 1 else "stereo"
    seq_rate = f"{eff_sr // 1000}k" if eff_sr % 1000 == 0 else str(eff_sr)
    frames = max(1, int(round(max(0.0, float(duration_sec)) * eff_fps)))
    dur_str = f"{frames}/{eff_fps}s"
    frame_dur = f"1/{eff_fps}s"
    clip_title = (title or media_path.stem or "QuiK-Clip").strip()
    media_uri = media_path.resolve().as_uri()
    fmt_name = "FFVideoFormatRateUndefined" if eff_h > eff_w else f"FFVideoFormat{eff_w}x{eff_h}p{eff_fps}"

    root = ET.Element("fcpxml", {"version": "1.10"})
    resources = ET.SubElement(root, "resources")
    ET.SubElement(
        resources,
        "format",
        {
            "id": "r1",
            "name": fmt_name,
            "frameDuration": frame_dur,
            "width": str(eff_w),
            "height": str(eff_h),
        },
    )
    asset_attrs: dict[str, str] = {
        "id": "r2",
        "name": media_path.name,
        "start": "0s",
        "duration": dur_str,
        "hasVideo": "1",
        "format": "r1",
    }
    if eff_has_audio:
        asset_attrs.update({
            "hasAudio": "1",
            "audioSources": "1",
            "audioChannels": str(max(1, ch)),
            "audioRate": str(eff_sr),
        })
    asset = ET.SubElement(resources, "asset", asset_attrs)
    ET.SubElement(asset, "media-rep", {"kind": "original-media", "src": media_uri})

    library = ET.SubElement(root, "library")
    event = ET.SubElement(library, "event", {"name": "QuiK-Clip"})
    project = ET.SubElement(event, "project", {"name": clip_title})
    seq_attrs: dict[str, str] = {
        "format": "r1",
        "duration": dur_str,
        "tcStart": "0s",
        "tcFormat": "NDF",
    }
    if eff_has_audio:
        seq_attrs["audioLayout"] = audio_layout
        seq_attrs["audioRate"] = seq_rate
    sequence = ET.SubElement(project, "sequence", seq_attrs)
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
    """Extract a crisp JPEG cover thumbnail using thumbnail=n=60 in [0.5s, min(2.0s, dur)] with seek fallback."""
    if not mp4_path.is_file():
        return None
    out = cover_path or mp4_path.with_suffix(".cover.jpg")
    out.parent.mkdir(parents=True, exist_ok=True)

    dur = 0.0
    if at_sec is None:
        try:
            dur = float(probe_video(mp4_path).duration)
        except Exception:  # noqa: BLE001
            dur = 2.0
        if dur > 0.6:
            win_start = 0.5
            win_end = min(2.0, dur)
            win_dur = max(0.2, win_end - win_start)
            thumb_cmd = [
                "ffmpeg",
                "-y",
                "-v", "error",
                "-ss", f"{win_start:.3f}",
                "-t", f"{win_dur:.3f}",
                "-i", str(mp4_path),
                "-vf", "thumbnail=n=60",
                "-frames:v", "1",
                "-q:v", "2",
                str(out),
            ]
            res_thumb = subprocess.run(thumb_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
            if res_thumb.returncode == 0 and out.is_file() and out.stat().st_size > 0:
                return out
        ts = min(1.5, max(0.2, dur * 0.2)) if dur > 0.5 else 0.0
    else:
        ts = float(at_sec)

    cmd = [
        "ffmpeg",
        "-y",
        "-v", "error",
        "-ss", f"{max(0.0, ts):.3f}",
        "-i", str(mp4_path),
        "-frames:v", "1",
        "-q:v", "2",
        str(out),
    ]
    res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    if res.returncode != 0 or not out.is_file() or out.stat().st_size == 0:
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


def _render_post_template(
    text: str,
    *,
    hook: str,
    credit: str,
    platform: str,
    handle: str,
) -> str:
    """Safely substitute {hook}/{credit}/{platform}/{handle} and collapse whitespace per line."""
    rendered = (
        str(text or "")
        .replace("{hook}", hook)
        .replace("{credit}", credit)
        .replace("{platform}", platform)
        .replace("{handle}", handle)
    )
    return " ".join(rendered.split())


def format_post_copy(
    hook: str,
    hashtags: list[str] | tuple[str, ...] = ("#shorts", "#gaming", "#clips"),
    music_credit: str | None = None,
    credit_text: str = "",
    credit_platform: str = "",
    description: str = "",
    extra_lines: list[str] | tuple[str, ...] = (),
    max_hashtags: int = 4,
    handle: str = "",
) -> str:
    """Format hook + optional description/extra lines + streamer/music credits + hashtags block."""
    clean_hook = (hook or "Watch till the end").strip()
    tag_cap = max(1, int(max_hashtags))
    tags: list[str] = []
    for raw in hashtags:
        t = str(raw).strip()
        if not t:
            continue
        if not t.startswith("#"):
            t = f"#{t}"
        if t not in tags:
            tags.append(t)
        if len(tags) >= tag_cap:
            break
    if not tags:
        tags = ["#shorts", "#gaming", "#clips"][:tag_cap]

    clean_credit = " ".join(str(credit_text or "").split())
    plat = detect_credit_platform(credit_platform)
    plat_label = _CREDIT_PLATFORM_LABELS.get(plat, "")
    clean_handle = " ".join(str(handle or "").split())

    lines = [clean_hook]
    rendered_desc = _render_post_template(
        description,
        hook=clean_hook,
        credit=clean_credit,
        platform=plat_label,
        handle=clean_handle,
    )
    if rendered_desc:
        lines.append(rendered_desc)

    raw_extras = (extra_lines,) if isinstance(extra_lines, str) else extra_lines
    for raw_line in raw_extras:
        rendered_extra = _render_post_template(
            str(raw_line or ""),
            hook=clean_hook,
            credit=clean_credit,
            platform=plat_label,
            handle=clean_handle,
        )
        if rendered_extra:
            lines.append(rendered_extra)

    if clean_credit:
        if plat_label:
            lines.append(f"Credit: {clean_credit} ({plat_label})")
        else:
            lines.append(f"Credit: {clean_credit}")
    if music_credit:
        clean_music = music_credit.strip()
        if clean_music:
            lines.append(clean_music)
    lines.append(" ".join(tags))
    return "\n".join(lines) + "\n"


def write_post_copy(
    post_path: Path,
    hook: str,
    hashtags: list[str] | tuple[str, ...] = ("#shorts", "#gaming", "#clips"),
    music_credit: str | None = None,
    credit_text: str = "",
    credit_platform: str = "",
    description: str = "",
    extra_lines: list[str] | tuple[str, ...] = (),
    max_hashtags: int = 4,
    handle: str = "",
) -> tuple[Path, str]:
    """Write ready-to-paste post copy text file and return (path, text)."""
    post_path.parent.mkdir(parents=True, exist_ok=True)
    text = format_post_copy(
        hook=hook,
        hashtags=hashtags,
        music_credit=music_credit,
        credit_text=credit_text,
        credit_platform=credit_platform,
        description=description,
        extra_lines=extra_lines,
        max_hashtags=max_hashtags,
        handle=handle,
    )
    post_path.write_text(text, encoding="utf-8")
    return post_path, text


def build_publish_kit(
    clip_entry: dict[str, Any],
    default_hashtags: list[str] | tuple[str, ...] = ("#shorts", "#gaming", "#clips"),
    fps: int = 30,
    credit_text: str = "",
    credit_platform: str = "",
    description: str = "",
    extra_lines: list[str] | tuple[str, ...] = (),
    max_hashtags: int = 4,
    handle: str = "",
) -> dict[str, Any]:
    """Generate cover image, post copy text, CMX 3600 EDL timeline, FCPXML 1.10, and ZIP publish kit."""
    raw_mp4 = clip_entry.get("clip") or clip_entry.get("mp4")
    if not raw_mp4:
        return {}
    mp4_path = Path(str(raw_mp4))
    if not mp4_path.is_file():
        return {}

    stem_base = mp4_path.with_suffix("")
    probed = _probe_media_info(mp4_path)
    cover_path = extract_cover_frame(mp4_path, Path(f"{stem_base}.cover.jpg"))

    entry_tags = clip_entry.get("hashtags")
    eff_hashtags = (
        entry_tags
        if isinstance(entry_tags, (list, tuple)) and len(entry_tags) > 0
        else default_hashtags
    )
    entry_desc = clip_entry.get("description")
    eff_description = (
        str(entry_desc)
        if isinstance(entry_desc, str) and entry_desc.strip()
        else description
    )
    entry_extra = clip_entry.get("extra_lines")
    if isinstance(entry_extra, (list, tuple)) and len(entry_extra) > 0:
        eff_extra_lines: list[str] | tuple[str, ...] = entry_extra
    elif isinstance(entry_extra, str) and entry_extra.strip():
        eff_extra_lines = (entry_extra,)
    else:
        eff_extra_lines = extra_lines
    eff_credit_text = str(credit_text or clip_entry.get("credit_text") or "").strip()
    eff_credit_platform = str(credit_platform or clip_entry.get("credit_platform") or "").strip()
    if not eff_credit_text or not eff_credit_platform:
        meta_cand: Path | None = None
        meta_raw_early = clip_entry.get("meta")
        if meta_raw_early and Path(str(meta_raw_early)).is_file():
            meta_cand = Path(str(meta_raw_early))
        else:
            sibling_meta = mp4_path.with_suffix(".meta.json")
            if sibling_meta.is_file():
                meta_cand = sibling_meta
        if meta_cand is not None:
            try:
                meta_data = json.loads(meta_cand.read_text(encoding="utf-8"))
                if isinstance(meta_data, dict):
                    if not eff_credit_text:
                        eff_credit_text = str(meta_data.get("credit_text") or "").strip()
                    if not eff_credit_platform:
                        eff_credit_platform = str(meta_data.get("credit_platform") or "").strip()
            except (OSError, json.JSONDecodeError, ValueError):
                pass
    post_path, post_text = write_post_copy(
        Path(f"{stem_base}.post.txt"),
        hook=str(clip_entry.get("hook") or ""),
        hashtags=eff_hashtags,
        music_credit=clip_entry.get("music_credit"),
        credit_text=eff_credit_text,
        credit_platform=eff_credit_platform,
        description=eff_description,
        extra_lines=eff_extra_lines,
        max_hashtags=max_hashtags,
        handle=handle,
    )

    start_sec = float(clip_entry.get("start") or 0.0)
    end_sec = float(clip_entry.get("end") or (start_sec + 30.0))
    fallback_dur = max(0.5, end_sec - start_sec)
    eff_dur = float(probed["duration"]) if (probed is not None and probed["duration"] > 0.0) else fallback_dur
    eff_fps = int(probed["fps"]) if probed is not None else int(clip_entry.get("fps") or fps or 30)
    eff_width = int(probed["width"]) if probed is not None else int(clip_entry.get("width") or 1080)
    eff_height = int(probed["height"]) if probed is not None else int(clip_entry.get("height") or 1920)
    eff_has_audio = bool(probed["has_audio"]) if probed is not None else True
    eff_channels = int(probed["channels"]) if (probed is not None and eff_has_audio) else None
    eff_sample_rate = int(probed["sample_rate"]) if (probed is not None and eff_has_audio) else None

    hook_text = str(clip_entry.get("hook") or "")
    clip_title = hook_text or mp4_path.stem
    edl_path = write_cmx3600_edl(
        Path(f"{stem_base}.edl"),
        title=clip_title,
        source_name=mp4_path.name,
        start_sec=0.0,
        end_sec=eff_dur,
        fps=eff_fps,
        clip_relative=True,
        has_audio=eff_has_audio,
    )
    fcpxml_path = write_fcpxml(
        Path(f"{stem_base}.fcpxml"),
        title=clip_title,
        media_path=mp4_path,
        duration_sec=eff_dur,
        fps=eff_fps,
        width=eff_width,
        height=eff_height,
        hook=hook_text,
        audio_channels=eff_channels,
        has_audio=eff_has_audio,
        audio_sample_rate=eff_sample_rate,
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

    srt_path: Path | None = None
    srt_raw = clip_entry.get("srt")
    if srt_raw and Path(str(srt_raw)).is_file():
        srt_path = Path(str(srt_raw))
    else:
        sibling_srt = mp4_path.with_suffix(".srt")
        if sibling_srt.is_file():
            srt_path = sibling_srt
    if srt_path is not None:
        bundle_files.append(srt_path)

    _STORED_EXTS = {".mp4", ".jpg", ".jpeg"}
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        seen: set[str] = set()
        for fpath in bundle_files:
            if fpath.name in seen:
                continue
            seen.add(fpath.name)
            comp = zipfile.ZIP_STORED if fpath.suffix.lower() in _STORED_EXTS else zipfile.ZIP_DEFLATED
            zf.write(fpath, arcname=fpath.name, compress_type=comp)

    kit: dict[str, Any] = {
        "cover": str(cover_path) if cover_path else None,
        "post_file": str(post_path),
        "post_text": post_text.strip(),
        "edl": str(edl_path),
        "fcpxml": str(fcpxml_path),
        "kit_path": str(zip_path),
    }
    if srt_path is not None:
        kit["srt"] = str(srt_path)
    return kit
