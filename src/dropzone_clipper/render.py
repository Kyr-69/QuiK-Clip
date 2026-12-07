"""ASS caption generation and single-pass NVENC + loudnorm FFmpeg renderer."""

from __future__ import annotations

import json
import math
import random
import re
import subprocess
import sys
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from .config import (
    BgMusicConfig,
    CaptionsConfig,
    RenderConfig,
    resolve_bg_music_config,
)
from .hw import detect_best_encoder, detect_encoder_chain, find_vaapi_device
from .paths import resolve_catalog_path, resolve_fonts_dir, resolve_hyperframes_bin
from .sfx import build_sfx_filter_chain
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
    base_preset = str(getattr(base, "preset", "wordpop") or "wordpop").strip().lower()
    raw_preset = preset if preset is not None else base_preset
    key = str(raw_preset or "wordpop").strip().lower()

    if key in CAPTION_PRESETS:
        spec = CAPTION_PRESETS[key]
        if key != base_preset:
            cfg = replace(base, preset=key, **spec)
        else:
            # Preserve explicit non-default field overrides on base while applying preset defaults
            updates = {
                k: v
                for k, v in spec.items()
                if getattr(base, k, None) == getattr(CaptionsConfig, k, None)
            }
            cfg = replace(base, preset=key, **updates) if updates else base
    else:
        cfg = base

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


def _build_ass_header_from_resolved(
    c: CaptionsConfig,
    r: RenderConfig,
    mode: str | None = None,
) -> str:
    if mode in ("split", "dual", "split_cam", "dual_fallback"):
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
        f"Style: HookBg,{c.font},{c.hook_font_size},&H24100C0B,&H24100C0B,&H40342C2A,&H00000000,0,0,0,0,100,100,0,0,1,2,0,7,0,0,0,1\n"
        f"Style: Credit,{c.font},30,&H00FFFFFF,&H00FFFFFF,&H40000000,&H400B0B10,-1,0,0,0,100,100,0,0,1,1,1,4,0,0,0,1\n"
        f"Style: CreditBg,{c.font},30,&H400B0B10,&H400B0B10,&H503A3634,&H00000000,0,0,0,0,100,100,0,0,1,1,0,7,0,0,0,1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )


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
    return _build_ass_header_from_resolved(c, r, mode=mode)


def _fmt_ass_time(sec: float) -> str:
    total_cs = max(0, round(float(sec) * 100.0))
    total_sec, cs = divmod(total_cs, 100)
    total_min, s = divmod(total_sec, 60)
    h, m = divmod(total_min, 60)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _sanitize_ass_text(text: str) -> str:
    """Strip ASS control characters (\\, {, }, CR, LF) and normalize whitespace."""
    cleaned = text.replace("\r", " ").replace("\n", " ")
    cleaned = cleaned.replace("\\", "").replace("{", "").replace("}", "")
    return " ".join(cleaned.split())


def _group_caption_chunks(
    words: list[WordTiming],
    max_words: int = 3,
    max_gap: float = 0.6,
    max_chars: int = 20,
) -> list[list[WordTiming]]:
    """Group words into <=max_words chunks within char-width budget, breaking early on pauses or punctuation."""
    chunks: list[list[WordTiming]] = []
    cur: list[WordTiming] = []
    for w in words:
        if cur:
            gap = w.start - cur[-1].end
            prev_punct = cur[-1].word.rstrip("\"')").endswith((".", "?", "!", ";", ":"))
            cur_len = sum(len(x.word) for x in cur) + max(0, len(cur) - 1)
            cand_len = cur_len + 1 + len(w.word)
            if (
                len(cur) >= max_words
                or gap > max_gap
                or prev_punct
                or (max_chars > 0 and cand_len > max_chars)
            ):
                chunks.append(cur)
                cur = []
        cur.append(w)
    if cur:
        chunks.append(cur)
    return chunks


def _ass_rounded_rect_path(w: float, h: float, r: float, ox: float = 0.0, oy: float = 0.0) -> str:
    """Generate an ASS \\p1 cubic-Bezier rounded rectangle path of size w x h with corner radius r offset by (ox, oy)."""
    wi = max(1, round(w))
    hi = max(1, round(h))
    ri = max(0, min(round(r), wi // 2, hi // 2))
    x0 = round(ox)
    y0 = round(oy)
    x1 = x0 + wi
    y1 = y0 + hi
    if ri == 0:
        return f"m {x0} {y0} l {x1} {y0} l {x1} {y1} l {x0} {y1}"
    c = round(ri * 0.55228475)
    return (
        f"m {x0 + ri} {y0} "
        f"l {x1 - ri} {y0} "
        f"b {x1 - ri + c} {y0} {x1} {y0 + ri - c} {x1} {y0 + ri} "
        f"l {x1} {y1 - ri} "
        f"b {x1} {y1 - ri + c} {x1 - ri + c} {y1} {x1 - ri} {y1} "
        f"l {x0 + ri} {y1} "
        f"b {x0 + ri - c} {y1} {x0} {y1 - ri + c} {x0} {y1 - ri} "
        f"l {x0} {y0 + ri} "
        f"b {x0} {y0 + ri - c} {x0 + ri - c} {y0} {x0 + ri} {y0}"
    )


def _ass_accent_bar_path(height: float, width: float = 6.0, ox: float = 0.0, oy: float = 0.0) -> str:
    """Generate an ASS \\p1 rounded vertical accent bar path offset by (ox, oy)."""
    bar_w = max(2.0, float(width))
    bar_h = max(bar_w, float(height))
    return _ass_rounded_rect_path(bar_w, bar_h, bar_w / 2.0, ox=ox, oy=oy)


def detect_credit_platform(url_or_extractor: str | None) -> str:
    """Normalize a URL, yt-dlp extractor, or platform label to 'youtube', 'twitch', 'kick', or ''."""
    raw = str(url_or_extractor or "").strip().lower()
    if not raw or raw in ("auto", "none"):
        return ""
    if raw in ("youtube", "yt") or "youtube" in raw or "youtu.be" in raw:
        return "youtube"
    if raw == "twitch" or "twitch" in raw:
        return "twitch"
    if (
        raw == "kick"
        or raw.startswith("kick:")
        or raw.startswith("kick_")
        or raw.startswith("kickvod")
        or "kick.com" in raw
    ):
        return "kick"
    return ""


def _ass_youtube_logo_paths(ox: float, oy: float, size: float) -> list[tuple[str, str]]:
    """Return ASS \\p1 layers [(bgr_color, path), ...] for a YouTube rounded play badge."""
    s = max(12.0, float(size))
    w = s
    h = max(8.0, round(s * 0.72))
    y_top = oy + (s - h) / 2.0
    r = max(2.0, h * 0.26)
    bg_path = _ass_rounded_rect_path(w, h, r, ox=ox, oy=y_top)
    tx0 = round(ox + w * 0.39)
    tx1 = round(ox + w * 0.68)
    ty0 = round(y_top + h * 0.24)
    ty1 = round(y_top + h * 0.76)
    ty_mid = round(y_top + h * 0.50)
    play_path = f"m {tx0} {ty0} l {tx1} {ty_mid} l {tx0} {ty1}"
    return [
        ("&H003300FF&", bg_path),
        ("&H00FFFFFF&", play_path),
    ]


def _ass_twitch_logo_paths(ox: float, oy: float, size: float) -> list[tuple[str, str]]:
    """Return ASS \\p1 layers [(bgr_color, path), ...] for a Twitch Glitch chat-box badge."""
    s = max(12.0, float(size))

    def _pt(nx: float, ny: float) -> str:
        return f"{round(ox + nx * s)} {round(oy + ny * s)}"

    outer_pts = (
        (0.16, 0.04),
        (0.96, 0.04),
        (0.96, 0.62),
        (0.74, 0.84),
        (0.52, 0.84),
        (0.36, 0.98),
        (0.36, 0.84),
        (0.14, 0.84),
        (0.04, 0.74),
        (0.04, 0.20),
    )
    bg_path = "m " + " l ".join(_pt(x, y) for x, y in outer_pts)

    def _eye_rect(x0: float, y0: float, x1: float, y1: float) -> str:
        return f"m {_pt(x0, y0)} l {_pt(x1, y0)} l {_pt(x1, y1)} l {_pt(x0, y1)}"

    eyes_path = f"{_eye_rect(0.42, 0.24, 0.54, 0.54)} {_eye_rect(0.66, 0.24, 0.78, 0.54)}"
    return [
        ("&H00FF4691&", bg_path),
        ("&H00FFFFFF&", eyes_path),
    ]


def _ass_kick_logo_paths(ox: float, oy: float, size: float) -> list[tuple[str, str]]:
    """Return ASS \\p1 layers [(bgr_color, path), ...] for a Kick neon green K badge."""
    s = max(12.0, float(size))
    bg_path = _ass_rounded_rect_path(s, s, max(2.0, s * 0.22), ox=ox, oy=oy)
    k_pts = (
        (0.22, 0.18),
        (0.42, 0.18),
        (0.42, 0.40),
        (0.56, 0.28),
        (0.56, 0.18),
        (0.80, 0.18),
        (0.80, 0.40),
        (0.64, 0.40),
        (0.64, 0.60),
        (0.80, 0.60),
        (0.80, 0.82),
        (0.56, 0.82),
        (0.56, 0.72),
        (0.42, 0.60),
        (0.42, 0.82),
        (0.22, 0.82),
    )
    k_path = "m " + " l ".join(f"{round(ox + nx * s)} {round(oy + ny * s)}" for nx, ny in k_pts)
    return [
        ("&H0018FC53&", bg_path),
        ("&H00100B0B&", k_path),
    ]


def _ass_credit_logo_paths(platform: str, ox: float, oy: float, size: float) -> list[tuple[str, str]]:
    if platform == "youtube":
        return _ass_youtube_logo_paths(ox, oy, size)
    if platform == "twitch":
        return _ass_twitch_logo_paths(ox, oy, size)
    if platform == "kick":
        return _ass_kick_logo_paths(ox, oy, size)
    return []


_WIDE_UPPER_GLYPHS: frozenset[str] = frozenset("WMQGOD")
_NARROW_GLYPHS: frozenset[str] = frozenset("ilI1jtrf.-_'|! ")


def _estimate_credit_char_width(ch: str, font_size: int = 30) -> float:
    eaw = unicodedata.east_asian_width(ch)
    if eaw in ("W", "F") or ord(ch) > 0x2000:
        return 0.96 * font_size
    if ch in _WIDE_UPPER_GLYPHS:
        return 0.76 * font_size
    if ch in _NARROW_GLYPHS:
        return 0.32 * font_size
    if ch.isupper():
        return 0.60 * font_size
    return 0.50 * font_size


def _estimate_credit_text_width(text: str, font_size: int = 30) -> int:
    """Estimate rendered pixel width of credit badge text using proportional glyph weights."""
    if not text:
        return 0
    return math.ceil(sum(_estimate_credit_char_width(ch, font_size) for ch in text))


def _truncate_credit_text(text: str, max_px: int, font_size: int = 30) -> str:
    """Truncate credit text to fit within max_px, appending '...' if shortened."""
    if _estimate_credit_text_width(text, font_size) <= max_px:
        return text
    ellipsis = "..."
    ellipsis_w = sum(_estimate_credit_char_width(ch, font_size) for ch in ellipsis)
    budget = max(0.0, float(max_px) - ellipsis_w)
    acc = 0.0
    kept: list[str] = []
    for ch in text:
        cw = _estimate_credit_char_width(ch, font_size)
        if kept and acc + cw > budget:
            break
        kept.append(ch)
        acc += cw
        if acc > budget:
            break
    prefix = "".join(kept).rstrip()
    if not prefix and text:
        prefix = text[0]
    return prefix + ellipsis


def _wrap_hook_text(text: str, max_line_chars: int = 18) -> str:
    """Wrap long hook banners onto 2 balanced lines using ASS \\N break."""
    cleaned = _sanitize_ass_text(text)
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
    credit_text: str = "",
    credit_platform: str = "",
) -> Path:
    """Generate ASS subtitles with kinetic word bounce, power-word emphasis, optional animated hook, and streamer credit badge."""
    c = resolve_caption_config(captions_config, preset=preset, safe_zone=safe_zone)
    r = render_config or RenderConfig()
    events: list[str] = []
    clip_dur = max(0.5, clip_end - clip_start)
    hook_bounds: tuple[int, int] | None = None

    if hook_text.strip():
        wrapped_hook = _wrap_hook_text(hook_text.strip(), max_line_chars=18)
        hook_end_sec = min(c.hook_duration_sec, clip_dur)
        if wrapped_hook and round(hook_end_sec * 100.0) > 0:
            lines = wrapped_hook.split("\\N")
            max_chars = max(len(line) for line in lines)
            pill_w = min(int(r.width * 0.86), max(280, int(max_chars * c.hook_font_size * 0.58) + 88))
            line_h = int(c.hook_font_size * 1.18)
            pill_h = line_h * len(lines) + 40
            cx = r.width // 2
            if mode in ("split", "split_cam"):
                cy = round(r.height * 0.35)
            elif mode in ("dual", "dual_fallback"):
                cy = r.height // 2
            else:
                cy = c.hook_margin_v + pill_h // 2
            hook_bounds = (cy - pill_h // 2, cy + pill_h // 2)

            pop_fx = r"\fad(100,220)\fscx86\fscy86\t(0,110,\fscx104\fscy104)\t(110,190,\fscx100\fscy100)"
            hook_start = _fmt_ass_time(0.0)
            hook_end = _fmt_ass_time(hook_end_sec)

            # Anchor both pill and accent bar at (cx, cy) via \an7 so \fscx/\fscy pop animation stays locked
            pill_r = min(24, pill_h // 4)
            pill_path = _ass_rounded_rect_path(pill_w, pill_h, pill_r, ox=-pill_w / 2.0, oy=-pill_h / 2.0)
            events.append(
                f"Dialogue: 1,{hook_start},{hook_end},HookBg,,0,0,0,,{{\\an7\\pos({cx},{cy}){pop_fx}\\p1}}{pill_path}{{\\p0}}"
            )

            bar_w = 6.0
            bar_h = max(24, pill_h - 36)
            bar_path = _ass_accent_bar_path(
                bar_h,
                width=bar_w,
                ox=-pill_w / 2.0 + 20.0 - bar_w / 2.0,
                oy=-bar_h / 2.0,
            )
            events.append(
                f"Dialogue: 2,{hook_start},{hook_end},HookBg,,0,0,0,,{{\\an7\\pos({cx},{cy})\\1c&H003300FF&\\bord0\\shad0\\1a&H00&{pop_fx}\\p1}}{bar_path}{{\\p0}}"
            )

            if len(lines) >= 2:
                hook_body = f"{lines[0]}\\N{{\\1c&H0026E0FF&}}{lines[1]}"
            else:
                hook_body = lines[0]
            events.append(
                f"Dialogue: 3,{hook_start},{hook_end},Hook,,0,0,0,,{{\\an5\\pos({cx},{cy}){pop_fx}}}{hook_body}"
            )

    eff_credit_text = (credit_text if credit_text else str(getattr(c, "credit_text", "") or "")).strip()
    if bool(getattr(c, "credit_enabled", True)) and eff_credit_text:
        raw_plat = str(credit_platform or "").strip().lower()
        if raw_plat == "none":
            eff_platform = ""
        elif raw_plat and raw_plat != "auto":
            eff_platform = detect_credit_platform(raw_plat)
        else:
            cfg_plat = str(getattr(c, "credit_platform", "auto") or "auto").strip().lower()
            eff_platform = "" if cfg_plat in ("", "auto", "none") else detect_credit_platform(cfg_plat)

        clean_credit = _sanitize_ass_text(eff_credit_text)
        if clean_credit:
            credit_pill_h = 48
            credit_x = max(52, min(68, c.margin_l))
            credit_y = max(124, c.hook_margin_v - 88)
            if hook_bounds is not None and mode not in ("split", "split_cam", "dual", "dual_fallback"):
                hook_top, hook_bottom = hook_bounds
                if credit_y + credit_pill_h + 12 > hook_top:
                    if hook_top >= credit_pill_h + 36:
                        credit_y = max(24, hook_top - credit_pill_h - 16)
                    else:
                        credit_y = hook_bottom + 18
            credit_y = min(credit_y, max(24, r.height - credit_pill_h - 24))
            credit_cy = credit_y + credit_pill_h // 2

            right_clear = max(c.margin_r, 140)
            max_pill_w = max(160, r.width - credit_x - right_clear)
            icon_size = 30
            pad_l = 14
            pad_r = 18
            icon_gap = 10
            logo_paths = _ass_credit_logo_paths(
                eff_platform,
                ox=pad_l,
                oy=(credit_pill_h - icon_size) / 2.0,
                size=icon_size,
            )
            credit_font_size = 30
            chrome_w = (pad_l + icon_size + icon_gap + pad_r) if logo_paths else (18 + pad_r)
            max_text_w = max(40, max_pill_w - chrome_w)
            clean_credit = _truncate_credit_text(clean_credit, max_text_w, font_size=credit_font_size)
            est_text_w = max(40, _estimate_credit_text_width(clean_credit, credit_font_size))
            if logo_paths:
                credit_pill_w = min(max_pill_w, max(140, chrome_w + est_text_w))
                text_x = credit_x + pad_l + icon_size + icon_gap
            else:
                credit_pill_w = min(max_pill_w, max(110, chrome_w + est_text_w))
                text_x = credit_x + 18

            credit_start = _fmt_ass_time(0.0)
            credit_end = _fmt_ass_time(clip_dur)
            credit_fade = r"\fad(180,180)"
            credit_pill_path = _ass_rounded_rect_path(
                credit_pill_w,
                credit_pill_h,
                credit_pill_h / 2.0,
                ox=0.0,
                oy=0.0,
            )
            events.append(
                f"Dialogue: 4,{credit_start},{credit_end},CreditBg,,0,0,0,,{{\\an7\\pos({credit_x},{credit_y}){credit_fade}\\p1}}{credit_pill_path}{{\\p0}}"
            )
            for layer_offset, (logo_color, logo_path) in enumerate(logo_paths):
                events.append(
                    f"Dialogue: {5 + layer_offset},{credit_start},{credit_end},CreditBg,,0,0,0,,{{\\an7\\pos({credit_x},{credit_y})\\1c{logo_color}\\bord0\\shad0\\1a&H00&{credit_fade}\\p1}}{logo_path}{{\\p0}}"
                )
            events.append(
                f"Dialogue: 7,{credit_start},{credit_end},Credit,,0,0,0,,{{\\an4\\pos({text_x},{credit_cy}){credit_fade}}}{clean_credit}"
            )

    kinetic = bool(getattr(c, "kinetic_bounce", True))
    usable_w = max(320, r.width - c.margin_l - c.margin_r)
    char_budget = max(12, min(26, int(usable_w / max(1.0, c.font_size * 0.56 * (1.12 if kinetic else 1.0)))))
    in_window = [w for w in merge_subwords(words) if w.end > clip_start and w.start < clip_end]
    for chunk in _group_caption_chunks(
        in_window,
        max_words=c.max_words,
        max_gap=c.max_gap_sec,
        max_chars=char_budget,
    ):
        c_start = max(0.0, chunk[0].start - clip_start)
        c_end = min(clip_dur, chunk[-1].end - clip_start)
        if c_end <= c_start:
            continue
        chunk_tokens: list[tuple[str, str]] = []
        valid_words: list[WordTiming] = []
        for w in chunk:
            clean = _sanitize_ass_text(w.word)
            if not clean:
                continue
            txt = clean.upper() if c.uppercase else clean
            chunk_tokens.append((clean, txt))
            valid_words.append(w)
        if not valid_words:
            continue

        n_words = len(valid_words)
        step_cursor = c_start
        for idx, _w in enumerate(valid_words):
            step_start = step_cursor
            if idx + 1 < n_words:
                next_start = max(step_start, min(c_end, valid_words[idx + 1].start - clip_start))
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
            start_cs = max(0, round(step_start * 100.0))
            end_cs = max(0, round(step_end * 100.0))
            if start_cs >= end_cs:
                continue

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
    header = _build_ass_header_from_resolved(c, r, mode=mode)
    ass_path.write_text(header + "\n".join(events) + "\n", encoding="utf-8")
    return ass_path


def render_hyperframes_overlay(
    project_dir: Path,
    output_webm: Path,
    hook_text: str,
    handle: str = "@dropzoneclips",
    fps: int = 60,
    quality: str = "looks",
    timeout: float = 120.0,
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
    subprocess.run(
        cmd,
        check=True,
        cwd=str(eff_dir),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        timeout=timeout,
    )
    return output_webm


def _escape_filter_path(path: Path) -> str:
    """Two-level escape a filesystem path for FFmpeg libavfilter option values (ass, sendcmd)."""
    s = path.as_posix()
    # Level 1 (filter option value): escape \, ', :
    s = s.replace("\\", "\\\\").replace("'", "\\'").replace(":", "\\:")
    # Level 2 (filtergraph description): escape \, ', [, ], ,, ;, =
    for ch in ("\\", "'", "[", "]", ",", ";", "="):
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
    credit_text: str = "",
    credit_platform: str = "",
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
    clean_credit = str(credit_text or "").strip()
    if clean_credit:
        payload["credit_text"] = clean_credit
    norm_platform = detect_credit_platform(credit_platform)
    if norm_platform:
        payload["credit_platform"] = norm_platform
    meta_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return meta_path


def _encoder_args(encoder: str, cq: int | None, render_cfg: RenderConfig | None = None) -> list[str]:
    r = render_cfg or RenderConfig()
    eff_cq = int(cq) if cq is not None else r.cq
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


_HDR_TRANSFERS = {"smpte2084", "arib-std-b67"}
_HDR_TONEMAP_CHAIN = (
    "zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
    "tonemap=tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p"
)
_LOUDNORM_JSON_RE = re.compile(r"\{[^{}]*\"input_i\"[^{}]*\}", re.DOTALL)


def _is_hdr_video(video_path: Path) -> bool:
    """Return True if the video stream uses PQ (smpte2084) or HLG (arib-std-b67) HDR transfer."""
    try:
        res = subprocess.run(
            [
                "ffprobe", "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=color_transfer", "-of", "csv=p=0",
                str(video_path),
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
        if res.returncode == 0:
            trc = res.stdout.strip().lower()
            return trc in _HDR_TRANSFERS
    except (OSError, subprocess.SubprocessError):
        pass
    return False


def _measure_loudnorm_stats(
    video_path: Path,
    start: float,
    duration: float,
    ren_cfg: RenderConfig,
) -> dict[str, float] | None:
    """Run a fast audio-only pass to measure EBU R128 stats for 2-pass linear loudnorm."""
    cmd = [
        "ffmpeg", "-hide_banner",
        "-ss", f"{start:.3f}",
        "-t", f"{duration:.3f}",
        "-i", str(video_path),
        "-vn",
        "-af", (
            f"asetpts=PTS-STARTPTS,"
            f"aformat=sample_rates={ren_cfg.audio_sample_rate}:channel_layouts=stereo,"
            f"loudnorm=I={ren_cfg.loudnorm_i}:TP={ren_cfg.loudnorm_tp}:LRA={ren_cfg.loudnorm_lra}:print_format=json"
        ),
        "-f", "null", "-",
    ]
    try:
        res = subprocess.run(cmd, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, timeout=60)
        if res.returncode != 0 or not res.stderr:
            return None
        match = _LOUDNORM_JSON_RE.search(res.stderr)
        if not match:
            return None
        data = json.loads(match.group(0))
        keys = ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")
        stats: dict[str, float] = {}
        for k in keys:
            val = float(data[k])
            if not math.isfinite(val):
                return None
            stats[k] = val
        if stats["input_i"] <= -70.0:
            return None
        return stats
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError, KeyError, TypeError, ValueError):
        return None


def render_clip_nvenc(
    video_path: Path,
    start: float,
    duration: float,
    layout_filter: str,
    ass_path: Path | None,
    output_path: Path,
    fps: int | None = None,
    cq: int | None = None,
    overlay_path: Path | None = None,
    cutout_path: Path | None = None,
    cutout_xy: tuple[str, str] = ("0", "H-h"),
    bg_music_config: BgMusicConfig | None = None,
    render_config: RenderConfig | None = None,
    bg_music_path: Path | None = None,
    captions_enabled: bool = True,
    on_process_start: Callable[[subprocess.Popen[str]], None] | None = None,
    on_process_end: Callable[[subprocess.Popen[str]], None] | None = None,
    pip_assets: dict[str, Any] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    dynamic_segments: list[dict[str, Any]] | None = None,
    dynamic_cam_box: tuple[int, int, int, int] | None = None,
    sfx_enabled: bool = False,
    sfx_preset: str = "subtle",
    sfx_hook_time: float | None = 0.08,
    sfx_impact_times: Sequence[float] = (),
) -> Path:
    """Single-pass FFmpeg render with encoder-chain fallback, static PNG PiP or legacy cutout, HDR->SDR tonemap, 2-pass loudnorm, limiter, and auto-ducked BG music."""
    if cancel_check is not None and cancel_check():
        raise RuntimeError("Render cancelled")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    ren_cfg = render_config or RenderConfig()
    eff_fps = int(fps) if fps is not None else (ren_cfg.fps if render_config is not None else 60)
    eff_cq = int(cq) if cq is not None else (ren_cfg.cq if render_config is not None else 19)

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
    has_pip = (
        not has_cutout
        and pip_assets is not None
        and Path(pip_assets["alpha_png"]).exists()
        and Path(pip_assets["bezel_png"]).exists()
    )
    has_overlay = overlay_path is not None and overlay_path.exists()
    fullscreen_ranges: list[tuple[float, float]] = []
    if dynamic_segments and dynamic_cam_box is not None:
        for seg in dynamic_segments:
            if isinstance(seg, dict):
                seg_mode = str(seg.get("mode", "")).strip().lower()
                seg_s = float(seg.get("start", 0.0))
                seg_e = float(seg.get("end", 0.0))
            else:
                seg_mode = str(getattr(seg, "mode", "")).strip().lower()
                seg_s = float(getattr(seg, "start", 0.0))
                seg_e = float(getattr(seg, "end", 0.0))
            if seg_mode in ("fullscreen", "cam", "track") and seg_e > seg_s:
                fullscreen_ranges.append((max(0.0, seg_s), seg_e))
    has_dynamic = bool(fullscreen_ranges) and dynamic_cam_box is not None
    dynamic_cam_filter = ""
    dynamic_enable_expr = ""
    if has_dynamic and dynamic_cam_box is not None:
        from .reframe import build_fullscreen_cam_filter

        dynamic_cam_filter = build_fullscreen_cam_filter(
            dynamic_cam_box,
            width=ren_cfg.width,
            height=ren_cfg.height,
        )
        dynamic_enable_expr = "+".join(
            f"between(t,{seg_s:.3f},{seg_e:.3f})" for seg_s, seg_e in fullscreen_ranges
        )
    src_has_audio = has_audio_stream(video_path)
    is_hdr = _is_hdr_video(video_path)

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

    sfx_chain: str | None = None
    if sfx_enabled and (src_has_audio or has_bg):
        sfx_chain = build_sfx_filter_chain(
            duration,
            preset=sfx_preset,
            hook_time=sfx_hook_time,
            impact_times=sfx_impact_times,
            sample_rate=ren_cfg.audio_sample_rate,
            out_label="sfx_bed",
        )
    has_sfx = sfx_chain is not None

    bg_start_ss = 0.0
    if has_bg_file and bg_cfg is not None and bg_cfg.random_start_offset:
        try:
            bg_dur = probe_video(active_bg).duration  # type: ignore[arg-type]
            if bg_dur > duration + 1.0:
                bg_start_ss = round(random.uniform(0.0, bg_dur - duration), 3)
        except (subprocess.CalledProcessError, OSError, json.JSONDecodeError, KeyError, ValueError, TypeError) as exc:
            sys.stderr.write(f"[warn] failed to probe bg track duration for {active_bg}: {exc}\n")
            bg_start_ss = 0.0

    loudnorm_f = "anull"
    if src_has_audio and ren_cfg.loudnorm_enabled:
        ln_stats = _measure_loudnorm_stats(video_path, start, duration, ren_cfg)
        if ln_stats is not None:
            loudnorm_f = (
                f"loudnorm=I={ren_cfg.loudnorm_i}:TP={ren_cfg.loudnorm_tp}:LRA={ren_cfg.loudnorm_lra}"
                f":measured_I={ln_stats['input_i']:.2f}:measured_TP={ln_stats['input_tp']:.2f}"
                f":measured_LRA={ln_stats['input_lra']:.2f}:measured_thresh={ln_stats['input_thresh']:.2f}"
                f":offset={ln_stats['target_offset']:.2f}:linear=true"
            )
        else:
            loudnorm_f = f"loudnorm=I={ren_cfg.loudnorm_i}:TP={ren_cfg.loudnorm_tp}:LRA={ren_cfg.loudnorm_lra}"

    aformat_f = f"aformat=sample_rates={ren_cfg.audio_sample_rate}:channel_layouts=stereo"
    limiter_f = f"alimiter=limit={ren_cfg.limiter_limit:.3f}" if ren_cfg.limiter_enabled else ""
    pre_v = f"setpts=PTS-STARTPTS,fps={eff_fps}"
    if is_hdr:
        pre_v = f"{pre_v},{_HDR_TONEMAP_CHAIN}"

    def _run_with_encoder(encoder: str) -> None:
        cmd = ["ffmpeg", "-y"]
        if encoder == "h264_vaapi":
            cmd.extend(["-vaapi_device", find_vaapi_device() or "/dev/dri/renderD128"])
        cmd.extend([
            "-ss", f"{start:.3f}",
            "-i", str(video_path),
        ])
        use_fc = has_cutout or has_pip or has_dynamic or has_overlay or has_bg or has_sfx
        if use_fc:
            chains: list[str] = []
            next_input_idx = 1
            if has_pip and has_dynamic:
                chains.append(f"[0:v]{pre_v},split=3[vmain][vcam][vdyn]")
                chains.append(f"[vmain]{layout_filter}[base]")
            elif has_pip:
                chains.append(f"[0:v]{pre_v},split=2[vmain][vcam]")
                chains.append(f"[vmain]{layout_filter}[base]")
            elif has_dynamic:
                chains.append(f"[0:v]{pre_v},split=2[vmain][vdyn]")
                chains.append(f"[vmain]{layout_filter}[base]")
            else:
                chains.append(f"[0:v]{pre_v},{layout_filter}[base]")
            cur_label = "[base]"

            if has_pip and pip_assets is not None:
                alpha_idx = next_input_idx
                bezel_idx = next_input_idx + 1
                next_input_idx += 2
                cmd.extend([
                    "-loop", "1", "-i", str(pip_assets["alpha_png"]),
                    "-loop", "1", "-i", str(pip_assets["bezel_png"]),
                ])
                cx_p = int(pip_assets["cx"])
                cy_p = int(pip_assets["cy"])
                cw_p = int(pip_assets["cw"])
                ch_p = int(pip_assets["ch"])
                out_w_p = int(pip_assets["out_w"])
                out_h_p = int(pip_assets["out_h"])
                canvas_w_p = int(pip_assets["canvas_w"])
                canvas_h_p = int(pip_assets["canvas_h"])
                pad_l_p = int(pip_assets["pad_left"])
                pad_t_p = int(pip_assets["pad_top"])
                chains.append(
                    f"[vcam]crop={cw_p}:{ch_p}:{cx_p}:{cy_p},hqdn3d=1.2:0.9:2.5:2.0,"
                    f"scale={out_w_p}:{out_h_p}:flags=lanczos,cas=0.22,"
                    f"pad={canvas_w_p}:{canvas_h_p}:{pad_l_p}:{pad_t_p}:color=black,format=rgba[cam_pad]"
                )
                chains.append(f"[{alpha_idx}:v]format=gray[pip_alpha]")
                chains.append(f"[{bezel_idx}:v]format=rgba[pip_bezel]")
                chains.append("[cam_pad][pip_alpha]alphamerge=shortest=1[cam_alpha]")
                chains.append("[cam_alpha][pip_bezel]overlay=0:0:shortest=1:format=auto[pip_layer]")
                cx_expr, cy_expr = cutout_xy
                out_lbl = (
                    "[with_pip]"
                    if (has_dynamic or has_overlay or ass_filter)
                    else "[outv]"
                )
                chains.append(
                    f"{cur_label}[pip_layer]overlay=x={cx_expr}:y={cy_expr}:shortest=1:format=auto{out_lbl}"
                )
                cur_label = out_lbl

            if has_cutout:
                cmd.extend(["-i", str(cutout_path)])
                cx_expr, cy_expr = cutout_xy
                out_lbl = (
                    "[with_cut]"
                    if (has_dynamic or has_overlay or ass_filter)
                    else "[outv]"
                )
                chains.append(
                    f"{cur_label}[{next_input_idx}:v]overlay=x={cx_expr}:y={cy_expr}:eof_action=pass:format=auto{out_lbl}"
                )
                cur_label = out_lbl
                next_input_idx += 1

            if has_dynamic and dynamic_cam_filter:
                chains.append(f"[vdyn]{dynamic_cam_filter}[v_cam_full]")
                out_lbl = "[with_dyn]" if (has_overlay or ass_filter) else "[outv]"
                chains.append(
                    f"{cur_label}[v_cam_full]overlay=0:0:enable='{dynamic_enable_expr}'{out_lbl}"
                )
                cur_label = out_lbl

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
                    bg_steps = [
                        f"[{bg_idx}:a]asetpts=PTS-STARTPTS",
                        f"atrim=0:{duration:.3f}",
                        aformat_f,
                    ]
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
                    bg_steps = [
                        f"[{bg_idx}:a]asetpts=PTS-STARTPTS",
                        aformat_f,
                        f"lowpass=f={amb.lowpass_hz}",
                    ]
                bg_steps.extend([
                    f"afade=t=in:st=0:d={bg_cfg.fade_in_sec:.3f}",
                    f"afade=t=out:st={fade_out_start:.3f}:d={bg_cfg.fade_out_sec:.3f}[bg_prep]",
                ])
                chains.append(",".join(bg_steps))
                if src_has_audio:
                    if has_sfx and sfx_chain is not None:
                        chains.append(f"[0:a]asetpts=PTS-STARTPTS,{aformat_f}[main_a]")
                        if bg_cfg.ducking.enabled:
                            chains.append("[main_a]asplit=2[main_sc][main_mix]")
                            chains.append(
                                f"[bg_prep][main_sc]sidechaincompress=threshold={bg_cfg.ducking.threshold}:ratio={bg_cfg.ducking.ratio}:attack={bg_cfg.ducking.attack_ms}:release={bg_cfg.ducking.release_ms}[bg_ducked]"
                            )
                            chains.append("[main_mix][bg_ducked]amix=inputs=2:duration=first:normalize=0[mixed_a]")
                        else:
                            chains.append("[main_a][bg_prep]amix=inputs=2:duration=first:normalize=0[mixed_a]")
                        chains.append(sfx_chain)
                        chains.append(
                            "[mixed_a][sfx_bed]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[mixed_sfx]"
                        )
                        post_steps: list[str] = []
                        if ren_cfg.loudnorm_enabled:
                            post_steps.append(loudnorm_f)
                        if limiter_f:
                            post_steps.append(limiter_f)
                        if post_steps:
                            chains.append(f"[mixed_sfx]{','.join(post_steps)}[outa]")
                        else:
                            chains.append("[mixed_sfx]anull[outa]")
                        audio_map = ["-map", "[outa]"]
                    else:
                        voice_steps = ["asetpts=PTS-STARTPTS", aformat_f]
                        if ren_cfg.loudnorm_enabled:
                            voice_steps.append(loudnorm_f)
                        chains.append(f"[0:a]{','.join(voice_steps)}[main_a]")
                        if bg_cfg.ducking.enabled:
                            chains.append("[main_a]asplit=2[main_sc][main_mix]")
                            chains.append(
                                f"[bg_prep][main_sc]sidechaincompress=threshold={bg_cfg.ducking.threshold}:ratio={bg_cfg.ducking.ratio}:attack={bg_cfg.ducking.attack_ms}:release={bg_cfg.ducking.release_ms}[bg_ducked]"
                            )
                            chains.append("[main_mix][bg_ducked]amix=inputs=2:duration=first:normalize=0[mixed_a]")
                        else:
                            chains.append("[main_a][bg_prep]amix=inputs=2:duration=first:normalize=0[mixed_a]")
                        if limiter_f:
                            chains.append(f"[mixed_a]{limiter_f}[outa]")
                        else:
                            chains.append("[mixed_a]anull[outa]")
                        audio_map = ["-map", "[outa]"]
                else:
                    if has_sfx and sfx_chain is not None:
                        chains.append(sfx_chain)
                        chains.append(
                            "[bg_prep][sfx_bed]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[mixed_sfx]"
                        )
                        if limiter_f:
                            chains.append(f"[mixed_sfx]{limiter_f}[outa]")
                            audio_map = ["-map", "[outa]"]
                        else:
                            audio_map = ["-map", "[mixed_sfx]"]
                    elif limiter_f:
                        chains.append(f"[bg_prep]{limiter_f}[outa]")
                        audio_map = ["-map", "[outa]"]
                    else:
                        audio_map = ["-map", "[bg_prep]"]
            elif src_has_audio:
                if has_sfx and sfx_chain is not None:
                    chains.append(f"[0:a]asetpts=PTS-STARTPTS,{aformat_f}[main_a]")
                    chains.append(sfx_chain)
                    chains.append(
                        "[main_a][sfx_bed]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[mixed_sfx]"
                    )
                    post_steps = []
                    if ren_cfg.loudnorm_enabled:
                        post_steps.append(loudnorm_f)
                    if limiter_f:
                        post_steps.append(limiter_f)
                    if post_steps:
                        chains.append(f"[mixed_sfx]{','.join(post_steps)}[outa]")
                        audio_map = ["-map", "[outa]"]
                    else:
                        audio_map = ["-map", "[mixed_sfx]"]
                else:
                    voice_steps = ["asetpts=PTS-STARTPTS", aformat_f]
                    if ren_cfg.loudnorm_enabled:
                        voice_steps.append(loudnorm_f)
                    if limiter_f:
                        voice_steps.append(limiter_f)
                    chains.append(f"[0:a]{','.join(voice_steps)}[outa]")
                    audio_map = ["-map", "[outa]"]

            fc = ";".join(chains)
            cmd.extend([
                "-t", f"{duration:.3f}",
                "-filter_complex", fc,
                "-map", final_v,
                *audio_map,
            ])
        else:
            vf = f"{pre_v},{layout_filter}{ass_filter}"
            if encoder == "h264_vaapi":
                vf += ",format=nv12,hwupload"
            cmd.extend([
                "-t", f"{duration:.3f}",
                "-vf", vf,
            ])
            if src_has_audio:
                af_steps = ["asetpts=PTS-STARTPTS", aformat_f]
                if ren_cfg.loudnorm_enabled:
                    af_steps.append(loudnorm_f)
                if limiter_f:
                    af_steps.append(limiter_f)
                cmd.extend(["-af", ",".join(af_steps)])

        cmd.extend(_encoder_args(encoder, eff_cq, ren_cfg))
        cmd.extend([
            "-g", str(eff_fps * 2),
            "-profile:v", "high",
            "-colorspace", "bt709",
            "-color_primaries", "bt709",
            "-color_trc", "bt709",
            "-color_range", "tv",
        ])
        if src_has_audio or has_bg or has_sfx:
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

    if ren_cfg.encoder == "auto":
        encoder_chain = detect_encoder_chain("auto", ren_cfg.fallback_encoder)
    else:
        encoder_chain = [ren_cfg.encoder]
        if ren_cfg.fallback_encoder and ren_cfg.fallback_encoder != ren_cfg.encoder:
            encoder_chain.append(ren_cfg.fallback_encoder)

    for idx, enc in enumerate(encoder_chain):
        if cancel_check is not None and cancel_check():
            raise RuntimeError("Render cancelled")
        try:
            _run_with_encoder(enc)
            return output_path
        except subprocess.CalledProcessError as exc:
            if cancel_check is not None and cancel_check():
                raise
            if idx + 1 < len(encoder_chain):
                nxt = encoder_chain[idx + 1]
                sys.stderr.write(
                    f"[warn] encoder {enc} failed, falling back to {nxt}: "
                    f"{exc.stderr[-300:] if exc.stderr else exc}\n"
                )
                continue
            raise
    return output_path
