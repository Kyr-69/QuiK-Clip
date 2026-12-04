"""ASS caption generation and single-pass NVENC + loudnorm FFmpeg renderer."""

from __future__ import annotations

import json
import random
import subprocess
import sys
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

from .config import (
    BgMusicConfig,
    CaptionsConfig,
    RenderConfig,
    resolve_bg_music_config,
)
from .hw import detect_best_encoder
from .paths import resolve_catalog_path, resolve_fonts_dir, resolve_hyperframes_bin
from .signals import WordTiming, has_audio_stream, merge_subwords, probe_video

_FONTS_DIR = resolve_fonts_dir() or (Path(__file__).resolve().parents[2] / "assets" / "fonts")
_AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".ogg", ".flac", ".aac"}

CAPTION_PRESETS: dict[str, dict[str, Any]] = {
    "wordpop": {
        "primary_color": "&H0000FFFF",
        "secondary_color": "&H00FFFFFF",
        "outline_color": "&H00000000",
        "back_color": "&H80000000",
        "outline": 6,
        "shadow": 2,
        "font_size": 74,
        "margin_v": 500,
        "max_words": 3,
        "uppercase": True,
    },
    "hormozi": {
        "primary_color": "&H0038FF6B",
        "secondary_color": "&H00FFFFFF",
        "outline_color": "&H00000000",
        "back_color": "&H80000000",
        "outline": 8,
        "shadow": 3,
        "font_size": 82,
        "margin_v": 520,
        "max_words": 3,
        "uppercase": True,
    },
    "mrbeast": {
        "primary_color": "&H0000D4FF",
        "secondary_color": "&H00FFFFFF",
        "outline_color": "&H00000000",
        "back_color": "&H80000000",
        "outline": 9,
        "shadow": 4,
        "font_size": 88,
        "margin_v": 480,
        "max_words": 2,
        "uppercase": True,
    },
    "minimal": {
        "primary_color": "&H00FFD97D",
        "secondary_color": "&H00FFFFFF",
        "outline_color": "&H00000000",
        "back_color": "&H80000000",
        "outline": 3,
        "shadow": 1,
        "font_size": 62,
        "margin_v": 440,
        "max_words": 4,
        "uppercase": False,
    },
    "neon": {
        "primary_color": "&H00FF3DF5",
        "secondary_color": "&H00FFF066",
        "outline_color": "&H00330022",
        "back_color": "&H80000000",
        "outline": 7,
        "shadow": 3,
        "font_size": 76,
        "margin_v": 500,
        "max_words": 3,
        "uppercase": True,
    },
}


SAFE_ZONE_PROFILES: dict[str, dict[str, Any]] = {
    "none": {},
    "universal": {
        "margin_v": 680,
        "margin_l": 64,
        "margin_r": 192,
        "hook_margin_v": 296,
        "cutout_xy": ("24", "H-h-220"),
    },
    "tiktok": {
        "margin_v": 580,
        "margin_l": 64,
        "margin_r": 148,
        "hook_margin_v": 250,
        "cutout_xy": ("24", "H-h-220"),
    },
    "shorts": {
        "margin_v": 680,
        "margin_l": 56,
        "margin_r": 196,
        "hook_margin_v": 296,
        "cutout_xy": ("24", "H-h-220"),
    },
    "reels": {
        "margin_v": 680,
        "margin_l": 68,
        "margin_r": 84,
        "hook_margin_v": 276,
        "cutout_xy": ("24", "H-h-220"),
    },
}

POWER_WORDS: frozenset[str] = frozenset({
    "clutch",
    "insane",
    "crazy",
    "ace",
    "dead",
    "win",
    "won",
    "bro",
    "what",
    "wtf",
    "no",
    "never",
    "hacking",
    "impossible",
    "million",
    "billion",
    "god",
    "cooked",
    "fried",
    "actually",
    "literally",
    "wait",
})
_POWER_WORD_COLOR = "&H003B4BFF"


def resolve_safe_zone_cutout_xy(
    safe_zone: str | None,
    default_xy: tuple[str, str],
) -> tuple[str, str]:
    """Return profile cutout_xy when an active 9:16 platform safe zone is selected, else default_xy."""
    key = str(safe_zone or "none").strip().lower()
    if key != "none" and key in SAFE_ZONE_PROFILES:
        xy = SAFE_ZONE_PROFILES[key].get("cutout_xy")
        if isinstance(xy, tuple) and len(xy) >= 2:
            return (str(xy[0]), str(xy[1]))
    return default_xy


def _ass_color_tag(color: str) -> str:
    val = color.strip()
    return val if val.endswith("&") else f"{val}&"


def _is_power_word(raw_word: str) -> bool:
    tok = raw_word.strip()
    if not tok:
        return False
    if tok.rstrip("\"')").endswith(("!", "?")) or any(ch.isdigit() for ch in tok):
        return True
    core = tok.strip(".,!?;:\"'()[]{}—–-").lower()
    return core in POWER_WORDS


def resolve_caption_config(
    captions: CaptionsConfig | None,
    preset: str | None = None,
    safe_zone: str | None = None,
) -> CaptionsConfig:
    """Apply caption style preset and optional platform safe-zone margins onto CaptionsConfig."""
    base = captions or CaptionsConfig()
    raw_preset = preset if preset is not None else getattr(base, "preset", "wordpop")
    key = str(raw_preset or "wordpop").strip().lower()
    cfg = base if (key == "wordpop" or key not in CAPTION_PRESETS) else replace(base, **CAPTION_PRESETS[key])

    eff_sz = str(
        (safe_zone if safe_zone is not None else getattr(base, "safe_zone", "none")) or "none"
    ).strip().lower()
    if eff_sz != "none" and eff_sz in SAFE_ZONE_PROFILES:
        prof = SAFE_ZONE_PROFILES[eff_sz]
        sz_overrides = {
            k: prof[k]
            for k in ("margin_v", "margin_l", "margin_r", "hook_margin_v")
            if k in prof
        }
        if sz_overrides:
            cfg = replace(cfg, **sz_overrides)
    return cfg


def build_ass_header(
    captions: CaptionsConfig | None = None,
    render: RenderConfig | None = None,
    mode: str | None = None,
    preset: str | None = None,
    safe_zone: str | None = None,
) -> str:
    """Build ASS script header from CaptionsConfig, RenderConfig, and layout mode."""
    c = resolve_caption_config(captions, preset=preset, safe_zone=safe_zone)
    r = render or RenderConfig()
    if mode in ("split", "dual"):
        hook_align = 5
        hook_margin_v = 0
    else:
        hook_align = 8
        hook_margin_v = c.hook_margin_v
    return (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {r.width}\n"
        f"PlayResY: {r.height}\n"
        "WrapStyle: 0\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: WordPop,{c.font},{c.font_size},{c.primary_color},{c.secondary_color},{c.outline_color},{c.back_color},-1,0,0,0,100,100,0,0,1,{c.outline},{c.shadow},2,{c.margin_l},{c.margin_r},{c.margin_v},1\n"
        f"Style: Hook,{c.font},{c.hook_font_size},&H00FFFFFF,&H00FFFFFF,{c.outline_color},&H70000000,-1,0,0,0,100,100,1,0,1,3,2,{hook_align},80,80,{hook_margin_v},1\n"
        f"Style: HookBg,{c.font},{c.hook_font_size},&H24100C0B,&H24100C0B,&H40342C2A,&H00000000,0,0,0,0,100,100,0,0,1,2,0,7,0,0,0,1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )


def _fmt_ass_time(sec: float) -> str:
    sec = max(0.0, sec)
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def _group_caption_chunks(
    words: list[WordTiming],
    max_words: int = 3,
    max_gap: float = 0.6,
) -> list[list[WordTiming]]:
    """Group words into <=max_words chunks, breaking early on speech pauses or sentence punctuation."""
    chunks: list[list[WordTiming]] = []
    cur: list[WordTiming] = []
    for w in words:
        if cur:
            gap = w.start - cur[-1].end
            prev_punct = cur[-1].word.rstrip("\"')").endswith((".", "?", "!", ";", ":"))
            if len(cur) >= max_words or gap > max_gap or prev_punct:
                chunks.append(cur)
                cur = []
        cur.append(w)
    if cur:
        chunks.append(cur)
    return chunks


def _ass_rounded_rect_path(w: float, h: float, r: float) -> str:
    """Generate an ASS \\p1 cubic-Bezier rounded rectangle path of size w x h with corner radius r."""
    wi = max(1, round(w))
    hi = max(1, round(h))
    ri = max(0, min(round(r), wi // 2, hi // 2))
    if ri == 0:
        return f"m 0 0 l {wi} 0 l {wi} {hi} l 0 {hi}"
    c = round(ri * 0.55228475)
    return (
        f"m {ri} 0 "
        f"l {wi - ri} 0 "
        f"b {wi - ri + c} 0 {wi} {ri - c} {wi} {ri} "
        f"l {wi} {hi - ri} "
        f"b {wi} {hi - ri + c} {wi - ri + c} {hi} {wi - ri} {hi} "
        f"l {ri} {hi} "
        f"b {ri - c} {hi} 0 {hi - ri + c} 0 {hi - ri} "
        f"l 0 {ri} "
        f"b 0 {ri - c} {ri - c} 0 {ri} 0"
    )


def _ass_accent_bar_path(height: float, width: float = 6.0) -> str:
    """Generate an ASS \\p1 rounded vertical accent bar path."""
    bar_w = max(2.0, float(width))
    bar_h = max(bar_w, float(height))
    return _ass_rounded_rect_path(bar_w, bar_h, bar_w / 2.0)


def _wrap_hook_text(text: str, max_line_chars: int = 18) -> str:
    """Wrap long hook banners onto 2 balanced lines using ASS \\N break."""
    cleaned = text.replace("{", "").replace("}", "").strip()
    if len(cleaned) <= max_line_chars or " " not in cleaned:
        return cleaned
    words = cleaned.split()
    if len(words) < 2:
        return cleaned
    best_split = 1
    best_diff = 10**9
    for i in range(1, len(words)):
        l1 = " ".join(words[:i])
        l2 = " ".join(words[i:])
        diff = abs(len(l1) - len(l2))
        if diff < best_diff:
            best_diff = diff
            best_split = i
    return f"{' '.join(words[:best_split])}\\N{' '.join(words[best_split:])}"


def write_ass_captions(
    words: list[WordTiming],
    clip_start: float,
    clip_end: float,
    ass_path: Path,
    hook_text: str = "",
    captions_config: CaptionsConfig | None = None,
    render_config: RenderConfig | None = None,
    mode: str | None = None,
    preset: str | None = None,
    safe_zone: str | None = None,
) -> Path:
    """Generate ASS subtitles with kinetic word bounce, power-word emphasis, and optional animated hook."""
    c = resolve_caption_config(captions_config, preset=preset, safe_zone=safe_zone)
    r = render_config or RenderConfig()
    events: list[str] = []
    clip_dur = max(0.5, clip_end - clip_start)

    if hook_text.strip():
        wrapped_hook = _wrap_hook_text(hook_text.strip(), max_line_chars=18)
        if wrapped_hook:
            lines = wrapped_hook.split("\\N")
            max_chars = max(len(line) for line in lines)
            pill_w = min(int(r.width * 0.86), max(280, int(max_chars * c.hook_font_size * 0.58) + 88))
            line_h = int(c.hook_font_size * 1.18)
            pill_h = line_h * len(lines) + 40
            cx = r.width // 2
            cy = r.height // 2 if mode in ("split", "dual") else c.hook_margin_v + pill_h // 2

            pop_fx = r"\fad(100,220)\fscx86\fscy86\t(0,110,\fscx104\fscy104)\t(110,190,\fscx100\fscy100)"
            hook_start = _fmt_ass_time(0.0)
            hook_end = _fmt_ass_time(min(c.hook_duration_sec, clip_dur))

            pill_r = min(24, pill_h // 4)
            pill_path = _ass_rounded_rect_path(pill_w, pill_h, pill_r)
            events.append(
                f"Dialogue: 1,{hook_start},{hook_end},HookBg,,0,0,0,,{{\\an5\\pos({cx},{cy}){pop_fx}\\p1}}{pill_path}{{\\p0}}"
            )

            bar_h = max(24, pill_h - 36)
            bar_x = cx - pill_w // 2 + 20
            bar_path = _ass_accent_bar_path(bar_h, width=6.0)
            events.append(
                f"Dialogue: 2,{hook_start},{hook_end},HookBg,,0,0,0,,{{\\an5\\pos({bar_x},{cy})\\1c&H003300FF&\\bord0\\shad0\\1a&H00&{pop_fx}\\p1}}{bar_path}{{\\p0}}"
            )

            if len(lines) >= 2:
                hook_body = f"{lines[0]}\\N{{\\1c&H0026E0FF&}}{lines[1]}"
            else:
                hook_body = lines[0]
            events.append(
                f"Dialogue: 3,{hook_start},{hook_end},Hook,,0,0,0,,{{\\an5\\pos({cx},{cy}){pop_fx}}}{hook_body}"
            )

    kinetic = bool(getattr(c, "kinetic_bounce", True))
    in_window = [w for w in merge_subwords(words) if w.end > clip_start and w.start < clip_end]
    for chunk in _group_caption_chunks(in_window, max_words=c.max_words, max_gap=c.max_gap_sec):
        c_start = max(0.0, chunk[0].start - clip_start)
        c_end = min(clip_dur, chunk[-1].end - clip_start)
        if c_end <= c_start:
            continue
        chunk_tokens: list[tuple[str, str]] = []
        for w in chunk:
            clean = w.word.replace("{", "").replace("}", "")
            txt = clean.upper() if c.uppercase else clean
            chunk_tokens.append((clean, txt))

        n_words = len(chunk)
        step_cursor = c_start
        for idx, _w in enumerate(chunk):
            step_start = step_cursor
            if idx + 1 < n_words:
                next_start = max(step_start, min(c_end, chunk[idx + 1].start - clip_start))
                if next_start <= step_start:
                    remaining = c_end - step_start
                    step_end = min(c_end, step_start + remaining / float(n_words - idx))
                else:
                    step_end = next_start
            else:
                step_end = c_end
            if step_end <= step_start:
                continue
            step_cursor = step_end

            parts: list[str] = []
            for j, (raw_tok, disp_tok) in enumerate(chunk_tokens):
                if j == idx:
                    active_col = _POWER_WORD_COLOR if _is_power_word(raw_tok) else c.primary_color
                    tag = f"\\1c{_ass_color_tag(active_col)}"
                    if kinetic:
                        tag += r"\fscx112\fscy112\t(0,110,\fscx100\fscy100)"
                    parts.append(f"{{{tag}}}{disp_tok}")
                else:
                    tag = f"\\1c{_ass_color_tag(c.secondary_color)}"
                    if kinetic:
                        tag += r"\fscx100\fscy100"
                    parts.append(f"{{{tag}}}{disp_tok}")
            line_text = " ".join(parts)
            events.append(
                f"Dialogue: 0,{_fmt_ass_time(step_start)},{_fmt_ass_time(step_end)},WordPop,,0,0,0,,{line_text}"
            )

    ass_path.parent.mkdir(parents=True, exist_ok=True)
    header = build_ass_header(c, render_config, mode=mode, preset=preset, safe_zone=safe_zone)
    ass_path.write_text(header + "\n".join(events) + "\n", encoding="utf-8")
    return ass_path


def render_hyperframes_overlay(
    project_dir: Path,
    output_webm: Path,
    hook_text: str,
    handle: str = "@dropzoneclips",
    fps: int = 60,
    quality: str = "looks",
) -> Path:
    """Render a transparent VP9 WebM motion overlay via HyperFrames."""
    hf_bin, resolved_dir = resolve_hyperframes_bin(project_dir.parent)
    if hf_bin is None:
        local_bin = project_dir / "node_modules" / ".bin" / "hyperframes"
        if not local_bin.exists():
            raise FileNotFoundError(f"HyperFrames binary not found at {local_bin}")
        hf_bin = local_bin
    eff_dir = resolved_dir or project_dir
    if not eff_dir.is_dir():
        raise FileNotFoundError(f"HyperFrames project directory not found at {eff_dir}")
    output_webm.parent.mkdir(parents=True, exist_ok=True)
    variables = json.dumps({"hookText": hook_text or "WAIT FOR IT", "handle": handle})
    cmd = [
        str(hf_bin), "render", str(eff_dir),
        "--format", "webm",
        "--fps", str(fps),
        "--quality", quality,
        "--variables", variables,
        "--output", str(output_webm),
    ]
    subprocess.run(cmd, check=True, cwd=str(eff_dir), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    return output_webm


def _escape_filter_path(path: Path) -> str:
    """Escape a filesystem path for FFmpeg libavfilter option values."""
    s = path.as_posix()
    for ch in ("\\", ":", "'", ",", ";", "[", "]", "="):
        s = s.replace(ch, f"\\{ch}")
    return s


def list_bg_music_tracks(track_dir: Path, preset: str = "") -> list[Path]:
    """List audio files in track_dir/<preset> first, else track_dir root."""
    if not track_dir.exists() or not track_dir.is_dir():
        return []
    if preset:
        sub = track_dir / preset
        if sub.exists() and sub.is_dir():
            sub_tracks = sorted(p for p in sub.iterdir() if p.is_file() and p.suffix.lower() in _AUDIO_EXTS)
            if sub_tracks:
                return sub_tracks
        if preset == "ambient_brown":
            return []
    return sorted(p for p in track_dir.iterdir() if p.is_file() and p.suffix.lower() in _AUDIO_EXTS)


def select_bg_music_track(
    track_dir: Path,
    selection: str = "random",
    preset: str = "",
    track: str = "",
    round_robin_idx: int = 0,
) -> Path | None:
    """Select a background music track from track_dir[/preset], or None if unavailable."""
    if selection == "specific" and track:
        candidates = [Path(track), track_dir / track]
        if preset:
            candidates.insert(1, track_dir / preset / track)
        for cand in candidates:
            if cand.exists() and cand.is_file():
                return cand
        return None

    tracks = list_bg_music_tracks(track_dir, preset=preset)
    if not tracks:
        return None
    if selection == "random":
        return random.choice(tracks)
    if selection == "round_robin":
        return tracks[round_robin_idx % len(tracks)]
    return tracks[0]


def lookup_music_credit(track_path: Path | None, track_dir: Path) -> str | None:
    """Look up attribution credit for track_path from track_dir/CATALOG.json or bundled catalog."""
    if track_path is None:
        return None
    catalog_path = resolve_catalog_path(track_dir)
    if catalog_path is None or not catalog_path.exists():
        return None
    try:
        data = json.loads(catalog_path.read_text(encoding="utf-8"))
        stem_low = track_path.stem.lower()
        parent_name = track_path.parent.name
        packs = data.get("packs", [])
        for pack in packs:
            keywords = [str(k).lower() for k in pack.get("tracks", [])]
            if any(kw in stem_low for kw in keywords):
                tmpl = str(pack.get("credit_template", ""))
                if tmpl:
                    return tmpl.format(track=track_path.stem)
        for pack in packs:
            if bool(pack.get("subdir")) and parent_name == pack.get("subdir"):
                tmpl = str(pack.get("credit_template", ""))
                if tmpl:
                    return tmpl.format(track=track_path.stem)
    except (OSError, json.JSONDecodeError, KeyError, ValueError, TypeError, AttributeError) as exc:
        sys.stderr.write(f"[warn] failed to read music catalog {catalog_path}: {exc}\n")
        return None
    return None


def write_clip_metadata(
    output_path: Path,
    start: float,
    end: float,
    score: float,
    hook: str,
    title: str = "",
    hashtags: list[str] | None = None,
    bg_track: str | None = None,
    music_credit: str | None = None,
) -> Path:
    """Write per-clip {stem}.meta.json alongside the rendered video."""
    meta_path = output_path.with_suffix(".meta.json")
    payload: dict[str, Any] = {
        "clip": str(output_path),
        "title": title or hook or output_path.stem,
        "hook": hook,
        "hashtags": hashtags if hashtags is not None else ["#shorts", "#gaming", "#clips"],
        "start": round(float(start), 3),
        "end": round(float(end), 3),
        "score": round(float(score), 3),
    }
    if bg_track is not None:
        payload["bg_track"] = bg_track
    if music_credit is not None:
        payload["music_credit"] = music_credit
    meta_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return meta_path


def _encoder_args(encoder: str, cq: int, render_cfg: RenderConfig | None = None) -> list[str]:
    r = render_cfg or RenderConfig()
    eff_cq = cq if render_cfg is None else r.cq
    if encoder == "h264_nvenc":
        return [
            "-c:v", "h264_nvenc", "-preset", r.nvenc_preset, "-tune", r.nvenc_tune,
            "-rc", "vbr", "-cq", str(eff_cq), "-b:v", "0",
            "-maxrate", r.maxrate, "-bufsize", r.bufsize,
            "-rc-lookahead", "32", "-spatial-aq", "1", "-temporal-aq", "1", "-aq-strength", "8",
            "-pix_fmt", "yuv420p",
        ]
    if encoder == "h264_videotoolbox":
        q_v = max(25, min(95, int(round(100 - eff_cq * 1.5))))
        return [
            "-c:v", "h264_videotoolbox",
            "-q:v", str(q_v),
            "-allow_sw", "1",
            "-realtime", "0",
            "-pix_fmt", "yuv420p",
        ]
    if encoder == "h264_amf":
        return [
            "-c:v", "h264_amf",
            "-quality", "quality",
            "-rc", "cqp",
            "-qp_i", str(eff_cq),
            "-qp_p", str(eff_cq),
            "-pix_fmt", "yuv420p",
        ]
    if encoder == "h264_qsv":
        return [
            "-c:v", "h264_qsv",
            "-global_quality", str(eff_cq),
            "-pix_fmt", "yuv420p",
        ]
    if encoder == "h264_vaapi":
        return [
            "-c:v", "h264_vaapi",
            "-qp", str(eff_cq),
        ]
    return [
        "-c:v", encoder,
        "-preset", r.x264_preset,
        "-crf", str(eff_cq),
        "-pix_fmt", "yuv420p",
    ]


def render_clip_nvenc(
    video_path: Path,
    start: float,
    duration: float,
    layout_filter: str,
    ass_path: Path | None,
    output_path: Path,
    fps: int = 60,
    cq: int = 25,
    overlay_path: Path | None = None,
    cutout_path: Path | None = None,
    cutout_xy: tuple[str, str] = ("0", "H-h"),
    bg_music_config: BgMusicConfig | None = None,
    render_config: RenderConfig | None = None,
    bg_music_path: Path | None = None,
    captions_enabled: bool = True,
    on_process_start: Callable[[subprocess.Popen[str]], None] | None = None,
    on_process_end: Callable[[subprocess.Popen[str]], None] | None = None,
) -> Path:
    """Single-pass FFmpeg render with NVENC/libx264 fallback, optional cutout/overlay/ASS, loudnorm, limiter, and auto-ducked BG music or ambient fallback."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    ren_cfg = render_config or RenderConfig()
    eff_fps = fps if render_config is None else (fps or ren_cfg.fps)

    ass_filter = ""
    if captions_enabled and ass_path is not None and ass_path.exists():
        escaped = _escape_filter_path(ass_path)
        fonts_dir = resolve_fonts_dir() or _FONTS_DIR
        if fonts_dir and fonts_dir.exists():
            escaped_fonts = _escape_filter_path(fonts_dir)
            ass_filter = f",ass={escaped}:fontsdir={escaped_fonts}"
        else:
            ass_filter = f",ass={escaped}"

    has_cutout = cutout_path is not None and cutout_path.exists()
    has_overlay = overlay_path is not None and overlay_path.exists()
    src_has_audio = has_audio_stream(video_path)

    bg_cfg = resolve_bg_music_config(bg_music_config) if bg_music_config is not None else None
    active_bg: Path | None = bg_music_path
    if active_bg is None and bg_cfg is not None and bg_cfg.enabled:
        mood_dir = bg_cfg.presets[bg_cfg.preset].mood_dir if bg_cfg.preset in bg_cfg.presets else bg_cfg.preset
        active_bg = select_bg_music_track(
            Path(bg_cfg.track_dir),
            selection=bg_cfg.selection,
            preset=mood_dir,
            track=bg_cfg.track,
        )
    has_bg_file = active_bg is not None and active_bg.exists()
    use_ambient = (
        bg_cfg is not None
        and bg_cfg.enabled
        and not has_bg_file
        and bg_cfg.ambient_fallback.enabled
        and bg_cfg.ambient_fallback.type in ("brown", "pink", "white")
    )
    has_bg = has_bg_file or use_ambient

    bg_start_ss = 0.0
    if has_bg_file and bg_cfg is not None and bg_cfg.random_start_offset:
        try:
            bg_dur = probe_video(active_bg).duration  # type: ignore[arg-type]
            if bg_dur > duration + 1.0:
                bg_start_ss = round(random.uniform(0.0, bg_dur - duration), 3)
        except (subprocess.CalledProcessError, OSError, json.JSONDecodeError, KeyError, ValueError, TypeError) as exc:
            sys.stderr.write(f"[warn] failed to probe bg track duration for {active_bg}: {exc}\n")
            bg_start_ss = 0.0

    loudnorm_f = (
        f"loudnorm=I={ren_cfg.loudnorm_i}:TP={ren_cfg.loudnorm_tp}:LRA={ren_cfg.loudnorm_lra}"
        if ren_cfg.loudnorm_enabled
        else "anull"
    )

    def _run_with_encoder(encoder: str) -> None:
        cmd = ["ffmpeg", "-y"]
        if encoder == "h264_vaapi":
            cmd.extend(["-vaapi_device", "/dev/dri/renderD128"])
        cmd.extend([
            "-ss", f"{start:.3f}",
            "-i", str(video_path),
        ])
        use_fc = has_cutout or has_overlay or has_bg
        if use_fc:
            chains = [f"[0:v]{layout_filter},fps={eff_fps}[base]"]
            cur_label = "[base]"
            next_input_idx = 1

            if has_cutout:
                cmd.extend(["-i", str(cutout_path)])
                cx_expr, cy_expr = cutout_xy
                out_lbl = "[with_cut]" if has_overlay else ("[pre_ass]" if ass_filter else "[outv]")
                chains.append(
                    f"{cur_label}[{next_input_idx}:v]overlay=x={cx_expr}:y={cy_expr}:eof_action=pass:format=auto{out_lbl}"
                )
                cur_label = out_lbl
                next_input_idx += 1

            if has_overlay:
                cmd.extend(["-c:v", "libvpx-vp9", "-i", str(overlay_path)])
                out_lbl = "[pre_ass]" if ass_filter else "[outv]"
                chains.append(
                    f"{cur_label}[{next_input_idx}:v]overlay=0:0:eof_action=repeat{out_lbl}"
                )
                cur_label = out_lbl
                next_input_idx += 1

            if ass_filter:
                chains.append(f"{cur_label}{ass_filter.lstrip(',')}[outv]")
                final_v = "[outv]"
            else:
                final_v = cur_label
            if encoder == "h264_vaapi":
                chains[-1] = chains[-1][: -len(final_v)] + f",format=nv12,hwupload{final_v}"

            audio_map: list[str] = []
            if has_bg and bg_cfg is not None:
                bg_idx = next_input_idx
                fade_out_start = max(0.0, duration - bg_cfg.fade_out_sec)
                if has_bg_file:
                    if bg_start_ss > 0.0:
                        cmd.extend(["-ss", f"{bg_start_ss:.3f}"])
                    cmd.extend(["-stream_loop", "-1", "-i", str(active_bg)])
                    bg_steps = [f"[{bg_idx}:a]atrim=0:{duration:.3f}", "asetpts=PTS-STARTPTS"]
                    if bg_cfg.eq.enabled:
                        bg_steps.append(f"highpass=f={bg_cfg.eq.highpass_hz}")
                        bg_steps.append(f"lowpass=f={bg_cfg.eq.lowpass_hz}")
                    if bg_cfg.normalize_track:
                        bg_steps.append("loudnorm=I=-18:TP=-2.0:LRA=11")
                    bg_steps.append(f"volume={bg_cfg.base_volume:.4f}")
                else:
                    amb = bg_cfg.ambient_fallback
                    cmd.extend([
                        "-f", "lavfi", "-i",
                        f"anoisesrc=color={amb.type}:sample_rate={ren_cfg.audio_sample_rate}:amplitude={amb.volume:.4f}:duration={duration:.3f}",
                    ])
                    bg_steps = [f"[{bg_idx}:a]lowpass=f={amb.lowpass_hz}"]
                bg_steps.extend([
                    f"afade=t=in:st=0:d={bg_cfg.fade_in_sec:.3f}",
                    f"afade=t=out:st={fade_out_start:.3f}:d={bg_cfg.fade_out_sec:.3f}[bg_prep]",
                ])
                chains.append(",".join(bg_steps))
                if src_has_audio:
                    chains.append(f"[0:a]{loudnorm_f}[main_a]")
                    if bg_cfg.ducking.enabled:
                        chains.append("[main_a]asplit=2[main_sc][main_mix]")
                        chains.append(
                            f"[bg_prep][main_sc]sidechaincompress=threshold={bg_cfg.ducking.threshold}:ratio={bg_cfg.ducking.ratio}:attack={bg_cfg.ducking.attack_ms}:release={bg_cfg.ducking.release_ms}[bg_ducked]"
                        )
                        chains.append("[main_mix][bg_ducked]amix=inputs=2:duration=first:normalize=0[mixed_a]")
                    else:
                        chains.append("[main_a][bg_prep]amix=inputs=2:duration=first:normalize=0[mixed_a]")
                    if ren_cfg.limiter_enabled:
                        chains.append(f"[mixed_a]alimiter=limit={ren_cfg.limiter_limit:.3f}[outa]")
                    else:
                        chains.append("[mixed_a]anull[outa]")
                    audio_map = ["-map", "[outa]"]
                else:
                    audio_map = ["-map", "[bg_prep]"]
            elif src_has_audio:
                chains.append(f"[0:a]{loudnorm_f}[outa]")
                audio_map = ["-map", "[outa]"]

            fc = ";".join(chains)
            cmd.extend([
                "-t", f"{duration:.3f}",
                "-filter_complex", fc,
                "-map", final_v,
                *audio_map,
            ])
        else:
            vf = f"{layout_filter},fps={eff_fps}{ass_filter}"
            if encoder == "h264_vaapi":
                vf += ",format=nv12,hwupload"
            cmd.extend([
                "-t", f"{duration:.3f}",
                "-vf", vf,
            ])
            if src_has_audio and ren_cfg.loudnorm_enabled:
                cmd.extend(["-af", loudnorm_f])

        cmd.extend(_encoder_args(encoder, cq, ren_cfg))
        if src_has_audio or has_bg:
            cmd.extend(["-c:a", "aac", "-ar", str(ren_cfg.audio_sample_rate), "-b:a", ren_cfg.audio_bitrate])
        cmd.extend([
            "-movflags", "+faststart",
            "-map_metadata", "-1", "-map_chapters", "-1",
            str(output_path),
        ])
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        if on_process_start is not None:
            on_process_start(proc)
        try:
            _, stderr_out = proc.communicate()
        finally:
            if on_process_end is not None:
                on_process_end(proc)
        if proc.returncode != 0:
            raise subprocess.CalledProcessError(proc.returncode, cmd, output="", stderr=stderr_out)

    preferred = (
        detect_best_encoder(ren_cfg.encoder, ren_cfg.fallback_encoder)
        if ren_cfg.encoder == "auto"
        else ren_cfg.encoder
    )
    fallback = ren_cfg.fallback_encoder
    try:
        _run_with_encoder(preferred)
    except subprocess.CalledProcessError as exc:
        if preferred != fallback and fallback:
            sys.stderr.write(f"[warn] encoder {preferred} failed, falling back to {fallback}: {exc.stderr[-300:] if exc.stderr else exc}\n")
            _run_with_encoder(fallback)
        else:
            raise
    return output_path
