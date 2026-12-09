"""Decoupled, stdout-clean clipping pipeline returning structured dicts."""

from __future__ import annotations

import concurrent.futures
import contextlib
import gc
import hashlib
import json
import re
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from . import reframe as _reframe
from .clip_polish import (
    plan_speech_keep_segments,
    proofread_low_confidence_words,
    remap_words_for_keep_segments,
    trim_source_segment,
    write_srt_captions,
)
from .config import Config, apply_overrides, resolve_bg_music_config
from .hw import probe_hardware_summary
from .paths import (
    get_cache_root,
    get_install_mode,
    get_version,
    resolve_fonts_dir,
    resolve_hyperframes_bin,
)
from .publish_kit import build_publish_kit
from .resume import clear_pipeline_cache
from .reframe import (
    build_blur_stack_filter,
    build_punch_zoom_keyframes,
    detect_facecam_regions,
    plan_track_sendcmd,
)
from .render import (
    detect_credit_platform,
    lookup_music_credit,
    render_clip_nvenc,
    render_hyperframes_overlay,
    resolve_safe_zone_cutout_xy,
    select_bg_music_track,
    write_ass_captions,
    write_clip_metadata,
)
from .selector import (
    apply_virality_highlights,
    derive_hook_text,
    llm_configured,
    rank_and_highlight_candidates,
    score_windows,
    select_chat_spike_windows,
    select_heatmap_peak_windows,
    select_highlights_with_llm,
)
from .signals import (
    VideoMeta,
    WordTiming,
    compute_audio_bins,
    compute_chat_bins,
    download_twitch_chat,
    download_video_section,
    extract_chat_streamer_metadata,
    extract_twitch_vod_id,
    find_chat_file,
    find_twitch_downloader_cli,
    harvest_asr_glossary,
    has_audio_stream,
    ingest_audio_and_chat,
    load_chat_messages,
    load_or_extract_signals,
    load_yt_heatmap,
    merge_subwords,
    probe_url_metadata,
    probe_video,
    transcribe_audio,
)


class PipelineCancelledError(RuntimeError):
    """Raised when an active pipeline job is cancelled mid-execution."""


def log_err(msg: str) -> None:
    """Write diagnostic logs to stderr only so stdio MCP remains uncorrupted."""
    sys.stderr.write(f"{msg.rstrip()}\n")
    sys.stderr.flush()


def is_url(source: str) -> bool:
    return "://" in source


def _resolve_streamer_credit(
    source: str,
    cfg: Config,
    explicit_credit: str | None = None,
    explicit_platform: str | None = None,
    info_json: Path | str | None = None,
    chat_path: Path | str | None = None,
    probe_meta: dict[str, Any] | None = None,
) -> tuple[str, str]:
    """Resolve (credit_text, credit_platform) with priority: explicit -> config -> info_json -> probe_meta -> chat."""
    clean_explicit = str(explicit_credit or "").strip()
    if not cfg.captions.credit_enabled and not clean_explicit:
        return ("", "")

    info_data: dict[str, Any] = {}
    if info_json is not None:
        info_p = Path(info_json)
        if info_p.is_file():
            try:
                loaded = json.loads(info_p.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    info_data = loaded
            except (OSError, json.JSONDecodeError):
                pass

    chat_meta: dict[str, str] = {}
    if chat_path is not None:
        chat_p = Path(chat_path)
        if chat_p.is_file():
            chat_meta = extract_chat_streamer_metadata(chat_p)

    pmeta = probe_meta if isinstance(probe_meta, dict) else {}

    credit_text = (
        clean_explicit
        or str(cfg.captions.credit_text or "").strip()
        or str(info_data.get("channel") or info_data.get("uploader") or "").strip()
        or str(pmeta.get("channel") or pmeta.get("uploader") or "").strip()
        or str(chat_meta.get("channel") or "").strip()
    )
    if not credit_text:
        return ("", "")

    raw_explicit_plat = str(explicit_platform or "").strip().lower()
    raw_cfg_plat = str(cfg.captions.credit_platform or "").strip().lower()
    if raw_explicit_plat == "none":
        return (credit_text, "")
    if raw_explicit_plat and raw_explicit_plat != "auto":
        return (credit_text, detect_credit_platform(raw_explicit_plat))
    if raw_cfg_plat == "none":
        return (credit_text, "")
    if raw_cfg_plat and raw_cfg_plat != "auto":
        return (credit_text, detect_credit_platform(raw_cfg_plat))

    for candidate in (
        info_data.get("extractor_key"),
        info_data.get("extractor"),
        info_data.get("webpage_url"),
        info_data.get("original_url"),
        pmeta.get("extractor_key"),
        pmeta.get("url"),
        pmeta.get("webpage_url"),
        source if is_url(source) else "",
        chat_meta.get("platform"),
    ):
        detected = detect_credit_platform(str(candidate or ""))
        if detected:
            return (credit_text, detected)
    return (credit_text, "")


def _should_use_heatmap_fast_path(meta_info: dict[str, Any]) -> bool:
    """Use zero-OOM YouTube heatmap fast-path for long VODs (>1h w/o live chat, or >2h with heatmap)."""
    if not meta_info:
        return False
    dur = float(meta_info.get("duration") or 0.0)
    heatmap = meta_info.get("heatmap") or []
    if not heatmap or dur <= 3600.0:
        return False
    has_live_chat = bool(meta_info.get("has_live_chat", False))
    return (dur > 7200.0) or (not has_live_chat)


def _safe_stem(raw: str, fallback: str = "vod") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", (raw or "").strip()).strip("_")
    return cleaned[:64] if cleaned else fallback


VALID_MODES: frozenset[str] = frozenset(
    {"greenscreen", "pip", "track", "split", "blur", "dual", "dynamic"}
)


def _normalize_mode(mode: str | None) -> str | None:
    """Normalize layout mode aliases (e.g. 'pip' -> 'greenscreen')."""
    if mode is None:
        return None
    clean = mode.strip().lower()
    return "greenscreen" if clean == "pip" else clean


def _parse_box_arg(
    raw: str | tuple[int, int, int, int] | None,
    name: str,
) -> tuple[tuple[int, int, int, int] | None, str | None]:
    """Parse an optional x,y,w,h box string or 4-int tuple."""
    if raw is None or raw == "":
        return None, None
    if isinstance(raw, (tuple, list)):
        try:
            parts = [int(x) for x in raw]
        except (TypeError, ValueError):
            return None, f"{name} must be 4 integers: x,y,w,h"
    elif isinstance(raw, str):
        try:
            parts = [int(x.strip()) for x in raw.split(",")]
        except (TypeError, ValueError):
            return None, f"{name} must be 4 integers: x,y,w,h"
    else:
        return None, f"{name} must be 4 integers: x,y,w,h"
    if len(parts) != 4 or parts[0] < 0 or parts[1] < 0 or parts[2] <= 0 or parts[3] <= 0:
        return None, f"{name} must be 4 valid integers: x,y,w,h (x>=0, y>=0, w>0, h>0)"
    return (parts[0], parts[1], parts[2], parts[3]), None


def validate_source(source: str, require_absolute_local: bool = False) -> tuple[bool, str]:
    """Validate http/https URL or local file path."""
    s = (source or "").strip()
    if not s:
        return False, "Source cannot be empty"
    if is_url(s):
        parsed = urlparse(s)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return False, f"Unsupported URL scheme or host: {s}"
        return True, ""
    p = Path(s)
    if require_absolute_local and not p.is_absolute():
        return False, f"Local source path must be absolute: {s}"
    if not p.exists():
        return False, f"Source not found: {s}"
    return True, ""


def check_environment(config: Config | None = None) -> dict[str, Any]:
    """Verify GPU, FFmpeg, and installed CLI dependencies without writing to stdout."""
    cfg = config or Config()
    try:
        import ctranslate2
        import scenedetect
        import torch
        import ultralytics

        cuda_avail = bool(torch.cuda.is_available())
        gpu_name = torch.cuda.get_device_name(0) if cuda_avail else None
        tools: dict[str, Any] = {}
        for name, cmd in [
            ("auto_editor", ["auto-editor", "--version"]),
            ("yt_dlp", ["yt-dlp", "--version"]),
            ("ffmpeg", ["ffmpeg", "-version"]),
        ]:
            try:
                res = subprocess.run(cmd, check=False, capture_output=True, text=True)
                tools[name] = {
                    "ok": res.returncode == 0,
                    "version": (res.stdout.splitlines()[0].strip() if res.stdout else ""),
                }
            except FileNotFoundError:
                tools[name] = {"ok": False, "version": "", "error": f"{cmd[0]} not found on PATH"}
        hf_bin, _hf_dir = resolve_hyperframes_bin(cfg.root_dir)
        if hf_bin is not None and hf_bin.exists():
            res = subprocess.run([str(hf_bin), "--version"], check=False, capture_output=True, text=True)
            tools["hyperframes"] = {"ok": res.returncode == 0, "version": res.stdout.strip()}

        fonts_dir = resolve_fonts_dir(cfg.root_dir)
        det_model = cfg.resolve_model(cfg.reframe.det_model)
        seg_model = cfg.resolve_model(cfg.reframe.seg_model)

        all_ok = all(t["ok"] for t in tools.values())
        return {
            "ok": all_ok,
            "version": get_version(),
            "install_mode": get_install_mode(),
            "data_root": str(cfg.root_dir),
            "cache_root": str(get_cache_root()),
            "fonts_dir": str(fonts_dir) if fonts_dir else None,
            "twitch_downloader_cli": find_twitch_downloader_cli() or "",
            "models": {
                "det": {"path": str(det_model), "cached": det_model.is_file()},
                "seg": {"path": str(seg_model), "cached": seg_model.is_file()},
            },
            "torch": torch.__version__,
            "cuda": cuda_avail,
            "gpu": gpu_name,
            "ctranslate2_cuda_devices": ctranslate2.get_cuda_device_count(),
            "scenedetect": scenedetect.__version__,
            "ultralytics": ultralytics.__version__,
            "hardware": probe_hardware_summary(),
            "tools": tools,
        }
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}


def _cleanup_paths(paths: list[Path | None]) -> None:
    for p in paths:
        if p is not None and p.exists() and p.is_file():
            try:
                p.unlink()
            except OSError:
                pass


def _parse_section_start_sec(section: str) -> float:
    """Parse yt-dlp --download-sections start offset (e.g. '*815-850' or '*13:35-14:10') in seconds."""
    s = (section or "").strip()
    if not s:
        return 0.0
    if s.startswith("*"):
        s = s[1:].strip()
    start_part = s.split("-", 1)[0].strip()
    if not start_part:
        return 0.0
    parts = start_part.split(":")
    try:
        if len(parts) == 1:
            return max(0.0, float(parts[0]))
        if len(parts) == 2:
            return max(0.0, float(parts[0]) * 60.0 + float(parts[1]))
        if len(parts) == 3:
            return max(0.0, float(parts[0]) * 3600.0 + float(parts[1]) * 60.0 + float(parts[2]))
    except ValueError:
        return 0.0
    return 0.0


def _serialize_candidates(candidates: list[Any], highlight_top_k: int) -> list[dict[str, Any]]:
    raw = [
        {
            "start": c.start,
            "end": c.end,
            "peak": c.peak,
            "score": c.score,
            "score_breakdown": c.score_breakdown,
            **({"hook": c.hook} if c.hook else {}),
            **({"reason": c.reason} if c.reason else {}),
        }
        for c in candidates
    ]
    return apply_virality_highlights(raw, highlight_top_k=highlight_top_k)


def _sync_clip_meta_highlights(item: dict[str, Any]) -> None:
    meta_raw = item.get("meta")
    if not isinstance(meta_raw, str) or not meta_raw:
        return
    meta_p = Path(meta_raw)
    if not meta_p.is_file():
        return
    try:
        meta_payload = json.loads(meta_p.read_text(encoding="utf-8"))
        if not isinstance(meta_payload, dict):
            return
        meta_payload["virality"] = item.get("virality", 0.0)
        meta_payload["virality_rank"] = item.get("virality_rank", 0)
        meta_payload["highlighted"] = bool(item.get("highlighted", False))
        meta_payload["badge"] = str(item.get("badge", ""))
        meta_p.write_text(json.dumps(meta_payload, indent=2), encoding="utf-8")
    except (OSError, json.JSONDecodeError):
        pass


def _select_candidates(
    *,
    duration: float,
    scenes: list[float],
    audio_bins: list[dict[str, float]],
    words: list[WordTiming],
    heatmap: list[dict[str, float]],
    chat_bins: list[dict[str, float]],
    chat_bin_sec: float,
    clip_len: float,
    top_k: int,
    detection: Any,
) -> list[Any]:
    """Hybrid selector: use LLM story arcs when configured and backfill remaining slots from score_windows + voice bookmarks."""
    unlimited = int(top_k) <= 0
    merged_words = merge_subwords(words) if words else []
    llm_cands: list[Any] | None = None
    if llm_configured() and merged_words:
        llm_cands = select_highlights_with_llm(
            merged_words,
            duration,
            clip_len=clip_len,
            max_clips=top_k,
            scenes=scenes,
            audio_bins=audio_bins,
            chat_bins=chat_bins,
            detection=detection,
        )
    if not llm_cands:
        return score_windows(
            duration=duration,
            scenes=scenes,
            audio_bins=audio_bins,
            words=words,
            heatmap=heatmap,
            chat_bins=chat_bins,
            chat_bin_sec=chat_bin_sec,
            clip_len=clip_len,
            top_k=top_k,
            detection=detection,
        )
    selected = list(llm_cands) if unlimited else list(llm_cands[:top_k])
    if unlimited or len(selected) < top_k:
        min_gap = float(getattr(detection, "min_gap_sec", 45.0))
        fallback_cands = score_windows(
            duration=duration,
            scenes=scenes,
            audio_bins=audio_bins,
            words=words,
            heatmap=heatmap,
            chat_bins=chat_bins,
            chat_bin_sec=chat_bin_sec,
            clip_len=clip_len,
            top_k=top_k,
            detection=detection,
        )
        for cand in fallback_cands:
            if not unlimited and len(selected) >= top_k:
                break
            if any(
                not (cand.end + min_gap <= ex.start or ex.end + min_gap <= cand.start)
                for ex in selected
            ):
                continue
            selected.append(cand)
        selected.sort(key=lambda c: c.start)
    return selected


_SCRATCH_PATTERNS: tuple[str, ...] = (
    "*.wav",
    "*_cutout.mkv",
    "*_active.mp4",
    "*.trimmed.mp4",
    "*.ass",
    "*.sendcmd",
    "*_hf_overlay.webm",
    "*_pip_alpha.png",
    "*_pip_bezel.png",
    "*_signals.json",
    "*.pipeline_stamp.json",
    "*_manifest.json",
)


def _is_protected_work_file(path: Path) -> bool:
    name = path.name
    if name.startswith("dropzone_jobs.db"):
        return True
    if name.startswith("watcher_state") and name.endswith(".json"):
        return True
    return False


def clean_work_dir(
    work_dir: Path,
    *,
    max_age_days: float = 7.0,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Remove stale scratch artifacts from work_dir while preserving SQLite DB and watcher state."""
    wdir = Path(work_dir).expanduser().resolve()
    if not wdir.is_dir():
        return {
            "ok": True,
            "work_dir": str(wdir),
            "dry_run": bool(dry_run),
            "max_age_days": float(max_age_days),
            "removed_count": 0,
            "freed_bytes": 0,
            "removed": [],
        }

    cutoff = time.time() - max(0.0, float(max_age_days)) * 86400.0 if float(max_age_days) > 0 else float("inf")
    seen: set[Path] = set()
    candidates: list[Path] = []

    for pattern in _SCRATCH_PATTERNS:
        for p in wdir.glob(pattern):
            if p not in seen:
                seen.add(p)
                candidates.append(p)

    for subdir_name in ("sections", "ingest"):
        subdir = wdir / subdir_name
        if subdir.is_dir():
            for p in subdir.rglob("*"):
                if p not in seen:
                    seen.add(p)
                    candidates.append(p)

    removed: list[str] = []
    freed_bytes = 0
    for p in sorted(candidates):
        if _is_protected_work_file(p):
            continue
        try:
            if p.is_symlink() or not p.is_file():
                continue
            resolved = p.resolve()
            if not resolved.is_relative_to(wdir):
                continue
            st = resolved.stat()
        except OSError:
            continue
        if st.st_mtime > cutoff:
            continue
        size = int(st.st_size)
        if not dry_run:
            try:
                resolved.unlink()
            except OSError:
                continue
        removed.append(str(resolved))
        freed_bytes += size

    return {
        "ok": True,
        "work_dir": str(wdir),
        "dry_run": bool(dry_run),
        "max_age_days": float(max_age_days),
        "removed_count": len(removed),
        "freed_bytes": freed_bytes,
        "removed": removed,
    }


def _resolve_twitch_vod_chat(
    source: str,
    tw_vod_id: str,
    wdir: Path,
    chat_path: str = "",
    fresh: bool = False,
) -> tuple[Path | None, str | None]:
    """Resolve or download Twitch VOD chat JSON for chat_only fast-path without full VOD download."""
    if chat_path:
        explicit = Path(chat_path)
        if explicit.is_file() and explicit.stat().st_size > 0:
            return explicit, None
        return None, f"chat_only chat file not found or empty: {explicit}"

    chat_out = wdir / "ingest" / f"twitch_{tw_vod_id}.chat.json"
    if not fresh and chat_out.is_file() and chat_out.stat().st_size > 0:
        return chat_out, None

    if not find_twitch_downloader_cli():
        return (
            None,
            f"chat_only on Twitch VOD ({tw_vod_id}) requires TwitchDownloaderCLI on PATH or an explicit --chat file",
        )

    downloaded = download_twitch_chat(source, chat_out)
    if downloaded is None:
        return None, f"Failed to download Twitch chat for VOD {tw_vod_id} via TwitchDownloaderCLI"
    dl_path = Path(downloaded)
    if not dl_path.is_file() or dl_path.stat().st_size <= 0:
        return None, f"Downloaded Twitch chat file for VOD {tw_vod_id} is missing or empty: {dl_path}"
    return dl_path, None


def detect_highlights(
    source: str,
    config: Config,
    work_dir: Path | None = None,
    max_clips: int | None = None,
    whisper_model: str | None = None,
    no_asr: bool = False,
    chat_path: str = "",
    chat_only: bool = False,
    chat_bin: float | None = None,
    pre_roll: float | None = None,
    clip_len: float | None = None,
    trim_idle: bool = False,
    require_absolute_local: bool = False,
    fresh: bool = False,
) -> dict[str, Any]:
    """Analyze VOD/video signals and return ranked highlight candidates without rendering."""
    ok, err = validate_source(source, require_absolute_local=require_absolute_local)
    if not ok:
        return {"error": err}

    wdir = (work_dir or config.resolve_path(config.paths.work_dir)).resolve()
    wdir.mkdir(parents=True, exist_ok=True)
    eff_max_clips = max(0, int(max_clips)) if max_clips is not None else max(0, int(config.detection.max_clips))
    eff_chat_bin = config.detection.chat_bin_sec if chat_bin is None else chat_bin
    eff_pre_roll = config.detection.chat_pre_roll_sec if pre_roll is None else pre_roll
    eff_asr = config.asr if whisper_model is None else replace(config.asr, model=whisper_model)
    target_len = clip_len if clip_len is not None else min(
        config.detection.max_duration_sec,
        max(config.detection.min_duration_sec, config.detection.clip_len_sec),
    )

    temp_files: list[Path | None] = []
    try:
        if trim_idle and chat_only:
            return {"error": "chat_only cannot be combined with trim_idle"}

        url_mode = is_url(source)
        analysis_src: Path | None = None
        info_json: Path | None = None
        resolved_chat: Path | None = None
        meta_probe: VideoMeta | None = None
        twitch_chat_fast_path = False

        if url_mode and not chat_only:
            probe_meta = probe_url_metadata(source, lag_shift_sec=config.detection.heatmap_lag_shift_sec)
            if _should_use_heatmap_fast_path(probe_meta):
                fast_dur = float(probe_meta["duration"])
                log_err(
                    f"[pipeline] long VOD ({fast_dur / 3600.0:.2f}h) + YouTube heatmap detected — "
                    "using zero-OOM heatmap fast-path"
                )
                candidates = select_heatmap_peak_windows(
                    probe_meta["heatmap"],
                    duration=fast_dur,
                    top_k=eff_max_clips,
                    clip_len=target_len,
                    min_gap_sec=config.detection.min_gap_sec,
                    min_virality_score=config.detection.min_virality_score,
                )
                ranked_cands = _serialize_candidates(candidates, config.detection.highlight_top_k)
                return {
                    "ok": True,
                    "source": source,
                    "duration": fast_dur,
                    "is_url": True,
                    "unlimited": eff_max_clips <= 0,
                    "highlight_top_k": config.detection.highlight_top_k,
                    "candidates": ranked_cands,
                    "highlighted_clips": [c for c in ranked_cands if c.get("highlighted")],
                }
        if url_mode and chat_only and extract_twitch_vod_id(source):
            tw_vod_id = extract_twitch_vod_id(source)
            assert tw_vod_id is not None
            resolved_chat, chat_err = _resolve_twitch_vod_chat(source, tw_vod_id, wdir, chat_path, fresh=fresh)
            if chat_err is not None or resolved_chat is None:
                return {"error": chat_err or "chat_only requires a Twitch chat JSON file"}
            twitch_chat_fast_path = True
            tw_probe = probe_url_metadata(source, lag_shift_sec=config.detection.heatmap_lag_shift_sec)
            meta_probe = VideoMeta(width=0, height=0, fps=0.0, duration=float(tw_probe.get("duration") or 0.0))
        if url_mode and not twitch_chat_fast_path:
            ingested = ingest_audio_and_chat(source, wdir / "ingest")
            analysis_src = Path(ingested["audio_path"])
            info_json = ingested.get("info_json")
            resolved_chat = Path(chat_path) if chat_path else ingested.get("chat_path")
            temp_files.append(analysis_src)
        elif not url_mode:
            analysis_src = Path(source)
            if trim_idle:
                trimmed = wdir / f"{analysis_src.stem}_active.mp4"
                subprocess.run(
                    [
                        "auto-editor", str(analysis_src),
                        "--edit", "motion:threshold=2%",
                        "--margin", "0.4sec",
                        "-o", str(trimmed),
                    ],
                    check=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                )
                analysis_src = trimmed
                info_json = None
                resolved_chat = None
                temp_files.append(trimmed)
            else:
                info_json = analysis_src.with_suffix(".info.json")
                resolved_chat = find_chat_file(analysis_src, chat_path)

        heatmap = (
            []
            if trim_idle or info_json is None
            else load_yt_heatmap(Path(info_json), lag_shift_sec=config.detection.heatmap_lag_shift_sec)
        )
        chat_messages: list[dict[str, Any]] | None = None
        chat_bins: list[dict[str, float]] = []
        if resolved_chat is not None and Path(resolved_chat).exists():
            chat_messages = load_chat_messages(Path(resolved_chat))
            if meta_probe is None and analysis_src is not None:
                meta_probe = probe_video(analysis_src)
            if meta_probe is None:
                inferred_dur = max((float(m["t"]) for m in chat_messages), default=0.0) + eff_chat_bin
                meta_probe = VideoMeta(width=0, height=0, fps=0.0, duration=inferred_dur)
            elif meta_probe.duration <= 0.0 and chat_messages:
                inferred_dur = max(float(m["t"]) for m in chat_messages) + eff_chat_bin
                meta_probe = VideoMeta(
                    width=meta_probe.width,
                    height=meta_probe.height,
                    fps=meta_probe.fps,
                    duration=inferred_dur,
                )
            chat_bins = compute_chat_bins(chat_messages, duration=meta_probe.duration, bin_sec=eff_chat_bin)
            log_err(f"[info] loaded {len(chat_messages)} chat messages from {Path(resolved_chat).name}")

        if chat_only:
            if not chat_bins or meta_probe is None:
                return {"error": "chat_only requires a chat JSON file"}
            meta = meta_probe
            scenes: list[float] = []
            audio_bins: list[dict[str, float]] = []
            words: list[WordTiming] = []
            candidates = select_chat_spike_windows(
                chat_bins=chat_bins,
                duration=meta.duration,
                clip_len=target_len,
                pre_roll=eff_pre_roll,
                top_k=eff_max_clips,
                bin_sec=eff_chat_bin,
                min_gap_sec=config.detection.min_gap_sec,
                min_virality_score=config.detection.min_virality_score,
                audio_bins=audio_bins or None,
                words=words or None,
                scenes=scenes or None,
                min_duration_sec=config.detection.min_duration_sec,
                max_duration_sec=config.detection.max_duration_sec,
                snap_to_sentence=config.detection.snap_to_sentence,
            )
        else:
            eff_info_json = Path(info_json) if info_json is not None and Path(info_json).exists() else None
            meta, scenes, audio_bins, words = load_or_extract_signals(
                source=analysis_src,
                work_dir=wdir,
                whisper_model=eff_asr.model,
                no_asr=no_asr,
                asr_config=eff_asr,
                detection_config=config.detection,
                extra_hotwords=eff_asr.hotwords,
                ocr_vocab=eff_asr.ocr_vocab,
                info_json=eff_info_json,
                chat_messages=chat_messages,
            )
            candidates = _select_candidates(
                duration=meta.duration,
                scenes=scenes,
                audio_bins=audio_bins,
                words=words,
                heatmap=heatmap,
                chat_bins=chat_bins,
                chat_bin_sec=eff_chat_bin,
                clip_len=target_len,
                top_k=eff_max_clips,
                detection=config.detection,
            )

        ranked_cands = _serialize_candidates(candidates, config.detection.highlight_top_k)
        return {
            "ok": True,
            "source": source,
            "duration": meta.duration,
            "is_url": url_mode,
            "unlimited": eff_max_clips <= 0,
            "highlight_top_k": config.detection.highlight_top_k,
            "candidates": ranked_cands,
            "highlighted_clips": [c for c in ranked_cands if c.get("highlighted")],
        }
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}
    finally:
        if config.queue.cleanup_temp:
            _cleanup_paths(temp_files)


def _remap_timestamps_for_keep_segments(
    timestamps: Sequence[float],
    clip_start: float,
    keep_segments: Sequence[tuple[float, float]],
) -> list[float]:
    valid_segs = sorted((float(s), float(e)) for s, e in keep_segments if float(e) > float(s))
    if not valid_segs:
        return []
    seg_offsets: list[tuple[float, float, float]] = []
    out_cursor = 0.0
    for ks, ke in valid_segs:
        seg_offsets.append((ks, ke, out_cursor))
        out_cursor += ke - ks
    remapped: list[float] = []
    for ts in timestamps:
        rel = float(ts) - float(clip_start)
        for ks, ke, out_off in seg_offsets:
            if ks <= rel <= ke:
                remapped.append(round(out_off + (rel - ks), 3))
                break
    return remapped


def _remap_audio_bins_for_keep_segments(
    audio_bins: Sequence[dict[str, float]],
    clip_start: float,
    keep_segments: Sequence[tuple[float, float]],
) -> list[dict[str, float]]:
    valid_segs = sorted((float(s), float(e)) for s, e in keep_segments if float(e) > float(s))
    if not valid_segs:
        return []
    seg_offsets: list[tuple[float, float, float]] = []
    out_cursor = 0.0
    for ks, ke in valid_segs:
        seg_offsets.append((ks, ke, out_cursor))
        out_cursor += ke - ks
    remapped: list[dict[str, float]] = []
    for b in audio_bins:
        if "t" not in b:
            continue
        rel = float(b["t"]) - float(clip_start)
        for ks, ke, out_off in seg_offsets:
            if ks <= rel <= ke:
                remapped.append({**b, "t": round(out_off + (rel - ks), 3)})
                break
    return remapped


def _extract_impact_times(keyframes: Sequence[tuple[float, float]]) -> list[float]:
    """Extract peak timestamps from (t, zoom) keyframes where zoom > 1.01."""
    impacts: list[float] = []
    best_t: float | None = None
    best_z = 1.01
    prev_t: float | None = None
    for t_val, z_val in keyframes:
        t_f = float(t_val)
        z_f = float(z_val)
        if z_f > 1.01:
            if best_t is not None and prev_t is not None and (t_f - prev_t) > 1.0:
                impacts.append(round(best_t, 3))
                best_t = t_f
                best_z = z_f
            elif best_t is None or z_f > best_z + 1e-6:
                best_t = t_f
                best_z = z_f
            prev_t = t_f
        else:
            if best_t is not None:
                impacts.append(round(best_t, 3))
                best_t = None
                best_z = 1.01
            prev_t = None
    if best_t is not None:
        impacts.append(round(best_t, 3))
    return impacts


def _render_one_clip(
    video_path: Path,
    clip_start: float,
    clip_end: float,
    out_mp4: Path,
    work_dir: Path,
    config: Config,
    mode: str | None = None,
    hook: str = "",
    bg_music: bool | None = None,
    cam_box_tuple: tuple[int, int, int, int] | None = None,
    logo_box_tuple: tuple[int, int, int, int] | None = None,
    words: list[WordTiming] | None = None,
    scenes: list[float] | None = None,
    audio_bins: list[dict[str, float]] | None = None,
    score: float = 0.0,
    peak: float | None = None,
    overlay: str | None = None,
    handle: str | None = None,
    yolo_det: Any = None,
    yolo_seg: Any = None,
    model_path: Path | None = None,
    seg_model_path: Path | None = None,
    fps_override: int | None = None,
    clip_index: int = 0,
    export_kits: bool = False,
    on_process_start: Callable[[subprocess.Popen[str]], None] | None = None,
    on_process_end: Callable[[subprocess.Popen[str]], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    score_breakdown: dict[str, float] | None = None,
    virality: float | None = None,
    virality_rank: int | None = None,
    highlighted: bool = False,
    badge: str = "",
    layout_cuts: str | None = None,
    yolo_lock: threading.Lock | None = None,
    credit_text: str = "",
    credit_platform: str = "",
) -> dict[str, Any]:
    meta = probe_video(video_path)
    dur = max(0.5, round(clip_end - clip_start, 3))
    fps = fps_override or config.render.fps
    eff_mode = _normalize_mode(mode if mode is not None else config.reframe.default_mode) or "split"
    eff_overlay = overlay if overlay is not None else config.reframe.overlay
    eff_handle = handle if handle is not None else config.reframe.handle
    clip_words = words or []
    clip_scenes = scenes or []
    m_path = model_path or config.resolve_model(config.reframe.det_model)
    del seg_model_path, yolo_seg

    clip_hook = hook or derive_hook_text(
        clip_words,
        clip_start,
        clip_end,
        peak=peak,
        audio_bins=audio_bins,
        detection=config.detection,
    )
    temp_paths: list[Path | None] = []
    ass_path: Path | None = None
    srt_path: Path | None = None
    result_item: dict[str, Any] | None = None
    silence_trimmed_sec: float | None = None
    lock_ctx = yolo_lock if yolo_lock is not None else contextlib.nullcontext()
    try:
        if config.render.trim_silence:
            keep_segs = plan_speech_keep_segments(
                video_path,
                clip_start,
                dur,
                words=clip_words,
                min_silence_sec=config.render.min_silence_sec,
            )
            kept_dur = sum(max(0.0, e - s) for s, e in keep_segs)
            if keep_segs and (len(keep_segs) > 1 or (dur - kept_dur) >= 0.3):
                orig_dur = dur
                trimmed_path = work_dir / f"{out_mp4.stem}.trimmed.mp4"
                temp_paths.append(trimmed_path)
                trimmed_path, new_dur = trim_source_segment(
                    video_path,
                    clip_start,
                    keep_segs,
                    trimmed_path,
                    fps=fps,
                )
                clip_words = remap_words_for_keep_segments(clip_words, clip_start, keep_segs)
                if clip_scenes:
                    clip_scenes = _remap_timestamps_for_keep_segments(clip_scenes, clip_start, keep_segs)
                if audio_bins:
                    audio_bins = _remap_audio_bins_for_keep_segments(audio_bins, clip_start, keep_segs)
                video_path = trimmed_path
                clip_start = 0.0
                clip_end = max(0.5, float(new_dur))
                dur = clip_end
                silence_trimmed_sec = round(orig_dur - new_dur, 3)

        overlay_webm: Path | None = None
        if eff_overlay == "hyperframes":
            hf_bin, hf_dir = resolve_hyperframes_bin(config.root_dir)
            if hf_bin is None or hf_dir is None:
                log_err("[warn] hyperframes binary/project not available; falling back to ASS hook banner")
            else:
                overlay_webm = render_hyperframes_overlay(
                    project_dir=hf_dir,
                    output_webm=work_dir / f"{out_mp4.stem}_hf_overlay.webm",
                    hook_text=clip_hook,
                    handle=eff_handle,
                    fps=fps,
                )
                temp_paths.append(overlay_webm)

        pip_assets: dict[str, Any] | None = None
        effective_mode = eff_mode
        split_variant: str | None = None
        active_cam_box: tuple[int, int, int, int] | None = None
        all_cams: list[tuple[int, int, int, int]] = []
        dynamic_segments: list[dict[str, Any]] | None = None
        dynamic_cam_box: tuple[int, int, int, int] | None = None

        if eff_mode in ("track", "greenscreen", "split", "dynamic"):
            with lock_ctx:
                detected_primary, all_cams = detect_facecam_regions(
                    video_path=video_path,
                    start=clip_start,
                    duration=dur,
                    src_w=meta.width,
                    src_h=meta.height,
                    model_path=m_path,
                    model=yolo_det,
                )
            active_cam_box = cam_box_tuple or detected_primary
            if active_cam_box is None and effective_mode in ("greenscreen", "dynamic", "split"):
                log_err(f"[info] {out_mp4.stem}: no stationary facecam detected; falling back to blur mode")
                effective_mode = "blur"
            if cam_box_tuple and cam_box_tuple not in all_cams:
                all_cams = [cam_box_tuple, *all_cams]

        if effective_mode in ("greenscreen", "dynamic") and active_cam_box is not None:
            sendcmd_path = work_dir / f"{out_mp4.stem}.sendcmd"
            temp_paths.append(sendcmd_path)
            with lock_ctx:
                layout_filter = plan_track_sendcmd(
                    video_path=video_path,
                    start=clip_start,
                    duration=dur,
                    src_w=meta.width,
                    src_h=meta.height,
                    scenes=clip_scenes,
                    model_path=m_path,
                    sendcmd_path=sendcmd_path,
                    sample_fps=config.reframe.track_sample_fps,
                    output_fps=fps,
                    exclude_boxes=all_cams,
                    primary_cam_box=active_cam_box,
                    out_w=config.render.width,
                    out_h=config.render.height,
                    shift_thresh=config.reframe.shift_thresh,
                    min_hold_sec=config.reframe.min_hold_sec,
                    model=yolo_det,
                    audio_bins=audio_bins,
                    punch_zoom=config.reframe.punch_zoom,
                    punch_zoom_factor=config.reframe.punch_zoom_factor,
                    logo_box=logo_box_tuple,
                    logo_protect=config.reframe.logo_protect,
                )
            pip_assets = _reframe.render_pip_overlay_assets(
                active_cam_box,
                work_dir,
                out_mp4.stem,
                target_height=config.reframe.cutout_target_height,
            )
            if isinstance(pip_assets, dict):
                for asset_key in ("alpha_png", "bezel_png"):
                    asset_path = pip_assets.get(asset_key)
                    if isinstance(asset_path, (str, Path)):
                        temp_paths.append(Path(asset_path))
            if effective_mode == "dynamic":
                planned = _reframe.plan_dynamic_layout_segments(
                    video_path,
                    clip_start,
                    dur,
                    cam_box=active_cam_box,
                    audio_bins=audio_bins,
                    words=clip_words,
                    manual_cuts=layout_cuts,
                )
                dynamic_segments = [
                    seg.to_dict() if hasattr(seg, "to_dict") else dict(seg)
                    for seg in planned
                ]
                dynamic_cam_box = active_cam_box
        elif effective_mode == "track":
            sendcmd_path = work_dir / f"{out_mp4.stem}.sendcmd"
            temp_paths.append(sendcmd_path)
            with lock_ctx:
                layout_filter = plan_track_sendcmd(
                    video_path=video_path,
                    start=clip_start,
                    duration=dur,
                    src_w=meta.width,
                    src_h=meta.height,
                    scenes=clip_scenes,
                    model_path=m_path,
                    sendcmd_path=sendcmd_path,
                    sample_fps=config.reframe.track_sample_fps,
                    output_fps=fps,
                    exclude_boxes=all_cams,
                    out_w=config.render.width,
                    out_h=config.render.height,
                    shift_thresh=config.reframe.shift_thresh,
                    min_hold_sec=config.reframe.min_hold_sec,
                    model=yolo_det,
                    audio_bins=audio_bins,
                    punch_zoom=config.reframe.punch_zoom,
                    punch_zoom_factor=config.reframe.punch_zoom_factor,
                    logo_box=logo_box_tuple,
                    logo_protect=config.reframe.logo_protect,
                )
        elif effective_mode in ("split", "dual"):
            prefer_dual = effective_mode == "dual"
            game_track: str | None = None
            if not prefer_dual and active_cam_box is not None:
                split_cam_h = round(config.render.height * 0.35) & ~1
                split_game_h = config.render.height - split_cam_h
                crop_w_override = min(
                    meta.width & ~1,
                    round(meta.height * (config.render.width / float(split_game_h))) & ~1,
                )
                sendcmd_path = work_dir / f"{out_mp4.stem}.sendcmd"
                temp_paths.append(sendcmd_path)
                with lock_ctx:
                    game_track = plan_track_sendcmd(
                        video_path=video_path,
                        start=clip_start,
                        duration=dur,
                        src_w=meta.width,
                        src_h=meta.height,
                        scenes=clip_scenes,
                        model_path=m_path,
                        sendcmd_path=sendcmd_path,
                        sample_fps=config.reframe.track_sample_fps,
                        output_fps=fps,
                        exclude_boxes=all_cams,
                        crop_w_override=crop_w_override,
                        out_w=config.render.width,
                        out_h=split_game_h,
                        shift_thresh=config.reframe.shift_thresh,
                        min_hold_sec=config.reframe.min_hold_sec,
                        model=yolo_det,
                        audio_bins=audio_bins,
                        punch_zoom=config.reframe.punch_zoom,
                        punch_zoom_factor=config.reframe.punch_zoom_factor,
                        logo_box=logo_box_tuple,
                        logo_protect=config.reframe.logo_protect,
                    )
            with lock_ctx:
                layout_filter, resolved_mode, used_cam_box = _reframe.build_smart_split_filter(
                    video_path,
                    clip_start,
                    dur,
                    cam_box=None if prefer_dual else active_cam_box,
                    game_track_filter=game_track,
                    width=config.render.width,
                    height=config.render.height,
                    det_model=yolo_det,
                    prefer_dual=prefer_dual,
                    blur_radius=config.reframe.blur_radius,
                    blur_brightness=config.reframe.blur_brightness,
                )
            if resolved_mode == "blur_fallback":
                effective_mode = "blur"
                split_variant = None
                active_cam_box = None
            else:
                effective_mode = "split"
                split_variant = resolved_mode
                active_cam_box = used_cam_box
        else:
            layout_filter = build_blur_stack_filter(
                width=config.render.width,
                height=config.render.height,
                blur_radius=config.reframe.blur_radius,
                blur_brightness=config.reframe.blur_brightness,
            )

        if config.captions.enabled and config.captions.llm_proofread and clip_words:
            clip_words = proofread_low_confidence_words(
                clip_words,
                hotwords=config.asr.hotwords,
            )

        ass_hook = "" if overlay_webm is not None else clip_hook
        eff_credit_text = str(credit_text or "").strip()
        eff_credit_platform = str(credit_platform or "").strip()
        has_credit_badge = bool(eff_credit_text and config.captions.credit_enabled)
        if config.captions.enabled or has_credit_badge:
            ass_credit_platform = eff_credit_platform if eff_credit_platform else ("none" if eff_credit_text else "")
            ass_path = write_ass_captions(
                words=(clip_words if config.captions.enabled else []),
                clip_start=clip_start,
                clip_end=clip_end,
                ass_path=work_dir / f"{out_mp4.stem}.ass",
                hook_text=(ass_hook if config.captions.enabled else ""),
                captions_config=config.captions,
                render_config=config.render,
                mode=(split_variant if split_variant is not None else effective_mode),
                credit_text=eff_credit_text,
                credit_platform=ass_credit_platform,
            )
            temp_paths.append(ass_path)

        use_bg = config.bg_music.enabled if bg_music is None else bool(bg_music)
        resolved_bg = resolve_bg_music_config(config.bg_music)
        bg_track: Path | None = None
        music_credit: str | None = None
        if use_bg:
            track_dir = config.resolve_path(resolved_bg.track_dir)
            mood_dir = (
                resolved_bg.presets[resolved_bg.preset].mood_dir
                if resolved_bg.preset in resolved_bg.presets
                else resolved_bg.preset
            )
            bg_track = select_bg_music_track(
                track_dir,
                selection=resolved_bg.selection,
                preset=mood_dir,
                track=resolved_bg.track,
                round_robin_idx=clip_index,
            )
            if bg_track is not None and resolved_bg.credit_in_meta:
                music_credit = lookup_music_credit(bg_track, track_dir)

        eff_cutout_xy = resolve_safe_zone_cutout_xy(config.captions.safe_zone, config.reframe.cutout_xy)
        dynamic_kwargs: dict[str, Any] = (
            {"dynamic_segments": dynamic_segments, "dynamic_cam_box": dynamic_cam_box}
            if dynamic_segments is not None
            else {}
        )
        sfx_kwargs: dict[str, Any] = {}
        if config.render.sfx_enabled:
            impact_times: list[float] = []
            if config.reframe.punch_zoom and audio_bins:
                pz_kfs = build_punch_zoom_keyframes(
                    duration=dur,
                    audio_bins=audio_bins,
                    clip_start=clip_start,
                    peak_zoom=config.reframe.punch_zoom_factor,
                    output_fps=fps,
                )
                impact_times = _extract_impact_times(pz_kfs)
            sfx_kwargs = {
                "sfx_enabled": True,
                "sfx_preset": config.render.sfx_preset,
                "sfx_hook_time": (0.08 if clip_hook.strip() else None),
                "sfx_impact_times": impact_times,
            }
        render_clip_nvenc(
            video_path=video_path,
            start=clip_start,
            duration=dur,
            layout_filter=layout_filter,
            ass_path=ass_path,
            output_path=out_mp4,
            fps=fps,
            overlay_path=overlay_webm,
            cutout_path=None,
            cutout_xy=eff_cutout_xy,
            pip_assets=pip_assets,
            bg_music_config=resolved_bg if use_bg else None,
            render_config=config.render,
            bg_music_path=bg_track,
            captions_enabled=(config.captions.enabled or has_credit_badge),
            on_process_start=on_process_start,
            on_process_end=on_process_end,
            cancel_check=cancel_check,
            **dynamic_kwargs,
            **sfx_kwargs,
        )
        if config.captions.enabled and config.captions.export_srt:
            srt_path = write_srt_captions(
                clip_words,
                clip_start,
                clip_end,
                out_mp4.with_suffix(".srt"),
                max_words=config.captions.max_words,
                max_gap_sec=config.captions.max_gap_sec,
            )
        meta_path = write_clip_metadata(
            output_path=out_mp4,
            start=clip_start,
            end=clip_end,
            score=score,
            hook=clip_hook,
            hashtags=list(config.render.default_hashtags),
            bg_track=str(bg_track) if bg_track is not None else None,
            music_credit=music_credit,
            credit_text=eff_credit_text,
            credit_platform=eff_credit_platform,
        )
        eff_virality: float | None = (
            round(float(virality), 1)
            if virality is not None
            else (
                round(float(score_breakdown["virality"]), 1)
                if isinstance(score_breakdown, dict) and score_breakdown.get("virality") is not None
                else None
            )
        )
        if meta_path.is_file():
            try:
                meta_payload = json.loads(meta_path.read_text(encoding="utf-8"))
                meta_payload["mode"] = effective_mode
                if split_variant is not None:
                    meta_payload["split_variant"] = split_variant
                meta_payload["cam_box"] = list(active_cam_box) if active_cam_box else None
                if score_breakdown:
                    meta_payload["score_breakdown"] = score_breakdown
                if eff_virality is not None:
                    meta_payload["virality"] = eff_virality
                if virality_rank is not None:
                    meta_payload["virality_rank"] = int(virality_rank)
                meta_payload["highlighted"] = bool(highlighted)
                meta_payload["badge"] = str(badge)
                if dynamic_segments is not None:
                    meta_payload["layout_segments"] = dynamic_segments
                if srt_path is not None and srt_path.is_file():
                    meta_payload["srt"] = str(srt_path)
                if silence_trimmed_sec is not None:
                    meta_payload["silence_trimmed_sec"] = silence_trimmed_sec
                meta_path.write_text(json.dumps(meta_payload, indent=2), encoding="utf-8")
            except (OSError, json.JSONDecodeError):
                pass
        result_item = {
            "clip": str(out_mp4),
            "meta": str(meta_path),
            "start": clip_start,
            "end": clip_end,
            "peak": peak,
            "score": score,
            "hook": clip_hook,
            "mode": effective_mode,
            "width": config.render.width,
            "height": config.render.height,
            "fps": fps,
            "cam_box": list(active_cam_box) if active_cam_box else None,
            "bg_track": str(bg_track) if bg_track is not None else None,
            "music_credit": music_credit,
            "highlighted": bool(highlighted),
            "badge": str(badge),
        }
        if eff_virality is not None:
            result_item["virality"] = eff_virality
        if virality_rank is not None:
            result_item["virality_rank"] = int(virality_rank)
        if score_breakdown:
            result_item["score_breakdown"] = score_breakdown
        if split_variant is not None:
            result_item["split_variant"] = split_variant
        if dynamic_segments is not None:
            result_item["layout_segments"] = dynamic_segments
        if ass_path is not None and ass_path.is_file():
            result_item["ass"] = str(ass_path)
        if srt_path is not None and srt_path.is_file():
            result_item["srt"] = str(srt_path)
        if silence_trimmed_sec is not None:
            result_item["silence_trimmed_sec"] = silence_trimmed_sec
        if eff_credit_text:
            result_item["credit_text"] = eff_credit_text
        if eff_credit_platform:
            result_item["credit_platform"] = eff_credit_platform
        if export_kits:
            kit = build_publish_kit(
                result_item,
                default_hashtags=config.render.default_hashtags,
                fps=fps,
                credit_text=eff_credit_text,
                credit_platform=eff_credit_platform,
                description=config.render.post_description,
                extra_lines=config.render.post_extra_lines,
                max_hashtags=config.render.max_hashtags,
                handle=config.reframe.handle,
            )
            result_item.update(kit)

        return result_item
    finally:
        if config.queue.cleanup_temp:
            _cleanup_paths(temp_paths)
        if result_item is not None and (ass_path is None or not ass_path.exists()):
            result_item.pop("ass", None)


def render_segment(
    source: str,
    start: float,
    end: float,
    config: Config,
    mode: str | None = None,
    hook: str = "",
    bg_music: bool | None = None,
    output_dir: Path | None = None,
    work_dir: Path | None = None,
    require_absolute_local: bool = False,
    overrides: dict[str, Any] | None = None,
    no_asr: bool = False,
    export_kits: bool = False,
    logo_box: str | tuple[int, int, int, int] | None = None,
    layout_cuts: str | None = None,
    cam_box: str | tuple[int, int, int, int] | None = None,
    credit_text: str | None = None,
    credit_platform: str | None = None,
    no_credit: bool = False,
) -> dict[str, Any]:
    """Render a single [start, end] segment from a local video or URL."""
    ok, err = validate_source(source, require_absolute_local=require_absolute_local)
    if not ok:
        return {"error": err}
    if end <= start:
        return {"error": f"Invalid segment range: end ({end}) must be greater than start ({start})"}

    cam_box_tuple, cam_err = _parse_box_arg(cam_box, "cam_box")
    if cam_err is not None:
        return {"error": cam_err}
    logo_box_tuple, logo_err = _parse_box_arg(logo_box, "logo_box")
    if logo_err is not None:
        return {"error": logo_err}

    cfg = apply_overrides(config, overrides)
    wdir = (work_dir or cfg.resolve_path(cfg.paths.work_dir)).resolve()
    odir = (output_dir or cfg.resolve_path(cfg.paths.output_dir)).resolve()
    wdir.mkdir(parents=True, exist_ok=True)
    odir.mkdir(parents=True, exist_ok=True)

    downloaded_seg: Path | None = None
    seg_wav: Path | None = None
    salt = hashlib.sha1(f"{source}:{start}:{end}:{time.time_ns()}".encode("utf-8")).hexdigest()[:8]
    try:
        seg_probe_meta: dict[str, Any] | None = None
        if is_url(source):
            downloaded_seg = download_video_section(
                source,
                start,
                end,
                wdir / "sections",
                stem=f"seg_{int(start)}_{int(end)}_{salt}",
            )
            video_path = downloaded_seg
            rel_start = 0.0
            rel_end = end - start
            seg_info_json: Path | None = None
            seg_chat_path: Path | None = None
            if (
                not no_credit
                and cfg.captions.credit_enabled
                and not (str(credit_text or "").strip() or str(cfg.captions.credit_text or "").strip())
            ):
                try:
                    seg_probe_meta = probe_url_metadata(source)
                except Exception:  # noqa: BLE001
                    seg_probe_meta = None
        else:
            video_path = Path(source)
            rel_start = start
            rel_end = end
            cand_info = video_path.with_suffix(".info.json")
            seg_info_json = cand_info if cand_info.exists() else None
            seg_chat_path = find_chat_file(video_path)

        if no_credit:
            cfg = apply_overrides(cfg, {"captions": {"credit_enabled": False}})
            resolved_credit_text, resolved_credit_platform = ("", "")
        else:
            resolved_credit_text, resolved_credit_platform = _resolve_streamer_credit(
                source,
                cfg,
                explicit_credit=credit_text,
                explicit_platform=credit_platform,
                info_json=seg_info_json,
                chat_path=seg_chat_path,
                probe_meta=seg_probe_meta,
            )
            if (credit_text or "").strip() and not cfg.captions.credit_enabled:
                cfg = apply_overrides(cfg, {"captions": {"credit_enabled": True}})

        seg_words: list[WordTiming] = []
        seg_audio_bins: list[dict[str, float]] | None = None
        if cfg.asr.enabled and not no_asr and has_audio_stream(video_path):
            seg_dur = max(0.5, rel_end - rel_start)
            seg_wav = wdir / f"{video_path.stem}_{int(start)}_{int(end)}_{salt}_seg.wav"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-ss", f"{rel_start:.3f}", "-t", f"{seg_dur:.3f}",
                    "-i", str(video_path), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le",
                    str(seg_wav),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            if _normalize_mode(mode) == "dynamic":
                seg_audio_bins = [
                    {**b, "t": round(float(b["t"]) + rel_start, 3)}
                    for b in compute_audio_bins(seg_wav)
                    if "t" in b
                ]
            glossary = harvest_asr_glossary(
                video_path,
                info_json=seg_info_json,
                extra_hotwords=cfg.asr.hotwords,
                ocr_vocab=cfg.asr.ocr_vocab,
                start=rel_start,
                duration=seg_dur,
            )
            raw_words = transcribe_audio(seg_wav, asr_config=cfg.asr, hotwords=glossary)
            seg_words = [
                WordTiming(
                    start=round(w.start + rel_start, 3),
                    end=round(w.end + rel_start, 3),
                    word=w.word,
                    prob=w.prob,
                )
                for w in raw_words
            ]

        out_mp4 = odir / f"{video_path.stem}_{int(start)}_{int(end)}s.mp4"
        res = _render_one_clip(
            video_path=video_path,
            clip_start=rel_start,
            clip_end=rel_end,
            out_mp4=out_mp4,
            work_dir=wdir,
            config=cfg,
            mode=_normalize_mode(mode),
            hook=hook,
            bg_music=bg_music,
            cam_box_tuple=cam_box_tuple,
            logo_box_tuple=logo_box_tuple,
            words=seg_words,
            audio_bins=seg_audio_bins,
            export_kits=export_kits,
            layout_cuts=layout_cuts,
            credit_text=resolved_credit_text,
            credit_platform=resolved_credit_platform,
        )
        res["start"] = start
        res["end"] = end
        return {"ok": True, **res}
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}
    finally:
        if cfg.queue.cleanup_temp:
            _cleanup_paths([downloaded_seg, seg_wav])


def run_pipeline(
    source: str,
    config: Config,
    mode: str | None = None,
    max_clips: int | None = None,
    section: str = "",
    cam_box: str = "",
    logo_box: str | tuple[int, int, int, int] | None = None,
    clip_len: float | None = None,
    fps: int | None = None,
    whisper_model: str | None = None,
    hook: str = "",
    overlay: str | None = None,
    handle: str | None = None,
    no_asr: bool = False,
    trim_idle: bool = False,
    chat_path: str = "",
    chat_only: bool = False,
    chat_bin: float | None = None,
    pre_roll: float | None = None,
    work_dir: Path | None = None,
    output_dir: Path | None = None,
    require_absolute_local: bool = False,
    export_kits: bool = False,
    fresh: bool = False,
    progress_cb: Callable[[str, float, float | None], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    on_process_start: Callable[[subprocess.Popen[str]], None] | None = None,
    on_process_end: Callable[[subprocess.Popen[str]], None] | None = None,
    on_clip_done: Callable[[dict[str, Any]], None] | None = None,
    layout_cuts: str | None = None,
    credit_text: str | None = None,
    credit_platform: str | None = None,
    no_credit: bool = False,
) -> dict[str, Any]:
    """Run the full highlight detection and vertical clip rendering pipeline."""
    def _report(stage: str, pct: float, eta: float | None = None) -> None:
        if progress_cb is not None:
            progress_cb(stage, pct, eta)

    def _check_cancel() -> None:
        if cancel_check is not None and cancel_check():
            raise PipelineCancelledError("Cancelled by user")

    ok, err = validate_source(source, require_absolute_local=require_absolute_local)
    if not ok:
        return {"error": err}
    if trim_idle and chat_only:
        return {"error": "chat_only cannot be combined with trim_idle"}
    _report("probing", 0.05)
    _check_cancel()

    cfg = config
    if max_clips is not None:
        cfg = apply_overrides(cfg, {"detection": {"max_clips": max(0, int(max_clips))}})
    eff_max_clips = max(0, int(cfg.detection.max_clips))

    eff_mode = _normalize_mode(mode if mode is not None else cfg.reframe.default_mode) or "split"
    eff_overlay = overlay if overlay is not None else cfg.reframe.overlay
    eff_handle = handle if handle is not None else cfg.reframe.handle
    eff_chat_bin = cfg.detection.chat_bin_sec if chat_bin is None else chat_bin
    eff_pre_roll = cfg.detection.chat_pre_roll_sec if pre_roll is None else pre_roll
    eff_asr = cfg.asr if whisper_model is None else replace(cfg.asr, model=whisper_model)

    wdir = (work_dir or cfg.resolve_path(cfg.paths.work_dir)).resolve()
    odir = (output_dir or cfg.resolve_path(cfg.paths.output_dir)).resolve()
    wdir.mkdir(parents=True, exist_ok=True)
    odir.mkdir(parents=True, exist_ok=True)

    cam_box_tuple, cam_err = _parse_box_arg(cam_box, "cam_box")
    if cam_err is not None:
        return {"error": cam_err}
    logo_box_tuple, logo_err = _parse_box_arg(logo_box, "logo_box")
    if logo_err is not None:
        return {"error": logo_err}

    target_len = clip_len if clip_len is not None else min(
        cfg.detection.max_duration_sec,
        max(cfg.detection.min_duration_sec, cfg.detection.clip_len_sec),
    )

    url_mode = is_url(source)
    section_offset = 0.0
    src_stem = ""
    temp_root_files: list[Path | None] = []
    yolo_det = None
    yolo_seg = None

    try:
        heatmap_fast_path = False
        twitch_chat_fast_path = False
        fast_meta_info: dict[str, Any] = {}
        probe_meta_info: dict[str, Any] = {}
        analysis_src: Path | None = None
        info_json: Path | None = None
        resolved_chat: Path | None = None
        meta_probe: VideoMeta | None = None
        if url_mode and not section:
            if chat_only and extract_twitch_vod_id(source):
                tw_vod_id = extract_twitch_vod_id(source)
                assert tw_vod_id is not None
                resolved_chat, chat_err = _resolve_twitch_vod_chat(source, tw_vod_id, wdir, chat_path, fresh=fresh)
                if chat_err is not None or resolved_chat is None:
                    return {"error": chat_err or "chat_only requires a Twitch chat JSON file"}
                twitch_chat_fast_path = True
                probe_meta_info = probe_url_metadata(source, lag_shift_sec=cfg.detection.heatmap_lag_shift_sec)
                src_stem = _safe_stem(str(probe_meta_info.get("id") or f"twitch_{tw_vod_id}"))
                meta_probe = VideoMeta(
                    width=0,
                    height=0,
                    fps=0.0,
                    duration=float(probe_meta_info.get("duration") or 0.0),
                )
            elif not chat_only:
                probe_meta = probe_url_metadata(source, lag_shift_sec=cfg.detection.heatmap_lag_shift_sec)
                probe_meta_info = probe_meta
                if _should_use_heatmap_fast_path(probe_meta):
                    heatmap_fast_path = True
                    fast_meta_info = probe_meta
                    fast_dur = float(probe_meta["duration"])
                    log_err(
                        f"[pipeline] long VOD ({fast_dur / 3600.0:.2f}h) + YouTube heatmap detected — "
                        "using zero-OOM heatmap fast-path"
                    )
                    src_stem = _safe_stem(str(probe_meta.get("id") or probe_meta.get("title") or "vod"))
                    fast_info_dir = wdir / "ingest"
                    fast_info_dir.mkdir(parents=True, exist_ok=True)
                    info_json = fast_info_dir / f"{src_stem}.info.json"
                    info_json.write_text(
                        json.dumps({
                            "id": probe_meta.get("id", ""),
                            "title": probe_meta.get("title", ""),
                            "channel": probe_meta.get("channel", ""),
                            "uploader": probe_meta.get("uploader", ""),
                            "extractor_key": probe_meta.get("extractor_key", ""),
                            "webpage_url": probe_meta.get("url", source),
                            "tags": probe_meta.get("tags", []),
                        }),
                        encoding="utf-8",
                    )
                    temp_root_files.append(info_json)
                    resolved_chat = None
            if not heatmap_fast_path and not twitch_chat_fast_path:
                ingested = ingest_audio_and_chat(source, wdir / "ingest")
                analysis_src = Path(ingested["audio_path"])
                info_json = ingested.get("info_json")
                resolved_chat = Path(chat_path) if chat_path else ingested.get("chat_path")
                temp_root_files.append(analysis_src)
                src_stem = analysis_src.stem
        elif url_mode and section:
            from . import cmd_ingest

            section_offset = _parse_section_start_sec(section)
            local_vid = cmd_ingest(source, cfg.resolve_path(cfg.paths.input_dir), section=section)
            analysis_src = local_vid
            info_json = local_vid.with_suffix(".info.json")
            resolved_chat = find_chat_file(local_vid, chat_path)
            src_stem = local_vid.stem
            url_mode = False
        else:
            local_vid = Path(source)
            if trim_idle:
                trimmed = wdir / f"{local_vid.stem}_active.mp4"
                subprocess.run(
                    [
                        "auto-editor", str(local_vid),
                        "--edit", "motion:threshold=2%",
                        "--margin", "0.4sec",
                        "-o", str(trimmed),
                    ],
                    check=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                )
                analysis_src = trimmed
                info_json = None
                resolved_chat = None
                temp_root_files.append(trimmed)
            else:
                analysis_src = local_vid
                info_json = local_vid.with_suffix(".info.json")
                resolved_chat = find_chat_file(local_vid, chat_path)
            src_stem = analysis_src.stem

        heatmap = (
            list(fast_meta_info.get("heatmap") or [])
            if heatmap_fast_path
            else (
                []
                if trim_idle or info_json is None
                else load_yt_heatmap(Path(info_json), lag_shift_sec=cfg.detection.heatmap_lag_shift_sec)
            )
        )
        if section_offset > 0.0 and heatmap:
            heatmap = [
                {"t": round(float(h["t"]) - section_offset, 2), "value": float(h["value"])}
                for h in heatmap
                if float(h["t"]) >= section_offset
            ]
        chat_messages: list[dict[str, Any]] | None = None
        chat_bins: list[dict[str, float]] = []
        if resolved_chat is not None and Path(resolved_chat).exists() and (analysis_src is not None or meta_probe is not None):
            chat_messages = load_chat_messages(Path(resolved_chat))
            if section_offset > 0.0 and chat_messages:
                chat_messages = [
                    {**m, "t": round(float(m["t"]) - section_offset, 3)}
                    for m in chat_messages
                    if float(m["t"]) >= section_offset
                ]
            if meta_probe is None and analysis_src is not None:
                meta_probe = probe_video(analysis_src)
            if meta_probe is not None and meta_probe.duration <= 0.0 and chat_messages:
                inferred_dur = max(float(m["t"]) for m in chat_messages) + eff_chat_bin
                meta_probe = VideoMeta(
                    width=meta_probe.width,
                    height=meta_probe.height,
                    fps=meta_probe.fps,
                    duration=inferred_dur,
                )
            if meta_probe is not None:
                chat_bins = compute_chat_bins(chat_messages, duration=meta_probe.duration, bin_sec=eff_chat_bin)
                log_err(f"[info] loaded {len(chat_messages)} chat messages from {Path(resolved_chat).name}")

        eff_info_json = Path(info_json) if info_json is not None and Path(info_json).exists() else None
        if no_credit:
            cfg = apply_overrides(cfg, {"captions": {"credit_enabled": False}})
            resolved_credit_text, resolved_credit_platform = ("", "")
        else:
            resolved_credit_text, resolved_credit_platform = _resolve_streamer_credit(
                source,
                cfg,
                explicit_credit=credit_text,
                explicit_platform=credit_platform,
                info_json=eff_info_json,
                chat_path=resolved_chat,
                probe_meta=probe_meta_info or fast_meta_info or None,
            )
            if (credit_text or "").strip() and not cfg.captions.credit_enabled:
                cfg = apply_overrides(cfg, {"captions": {"credit_enabled": True}})

        if heatmap_fast_path:
            _report("selecting", 0.35)
            _check_cancel()
            fast_dur = float(fast_meta_info["duration"])
            meta = VideoMeta(width=0, height=0, fps=0.0, duration=fast_dur)
            candidates = select_heatmap_peak_windows(
                heatmap,
                duration=fast_dur,
                top_k=eff_max_clips,
                clip_len=target_len,
                min_gap_sec=cfg.detection.min_gap_sec,
                min_virality_score=cfg.detection.min_virality_score,
            )
            scenes = []
            audio_bins = []
            words = []
        elif chat_only:
            if not chat_bins or meta_probe is None:
                return {"error": "chat_only requires a chat JSON file"}
            meta = meta_probe
            scenes: list[float] = []
            audio_bins: list[dict[str, float]] = []
            words: list[WordTiming] = []
            candidates = select_chat_spike_windows(
                chat_bins=chat_bins,
                duration=meta.duration,
                clip_len=target_len,
                pre_roll=eff_pre_roll,
                top_k=eff_max_clips,
                bin_sec=eff_chat_bin,
                min_gap_sec=cfg.detection.min_gap_sec,
                min_virality_score=cfg.detection.min_virality_score,
                audio_bins=audio_bins or None,
                words=words or None,
                scenes=scenes or None,
                min_duration_sec=cfg.detection.min_duration_sec,
                max_duration_sec=cfg.detection.max_duration_sec,
                snap_to_sentence=cfg.detection.snap_to_sentence,
            )
        else:
            if fresh:
                clear_pipeline_cache(wdir, analysis_src.stem)
            _report("analyzing", 0.25)
            _check_cancel()
            meta, scenes, audio_bins, words = load_or_extract_signals(
                source=analysis_src,
                work_dir=wdir,
                whisper_model=eff_asr.model,
                no_asr=no_asr,
                asr_config=eff_asr,
                detection_config=cfg.detection,
                force=fresh,
                extra_hotwords=eff_asr.hotwords,
                ocr_vocab=eff_asr.ocr_vocab,
                info_json=eff_info_json,
                chat_messages=chat_messages,
            )
            _report("selecting", 0.40)
            _check_cancel()
            candidates = _select_candidates(
                duration=meta.duration,
                scenes=scenes,
                audio_bins=audio_bins,
                words=words,
                heatmap=heatmap,
                chat_bins=chat_bins,
                chat_bin_sec=eff_chat_bin,
                clip_len=target_len,
                top_k=eff_max_clips,
                detection=cfg.detection,
            )

        candidates = rank_and_highlight_candidates(
            candidates,
            highlight_top_k=cfg.detection.highlight_top_k,
        )

        model_path = cfg.resolve_model(cfg.reframe.det_model)
        seg_model_path = cfg.resolve_model(cfg.reframe.seg_model)
        if eff_mode in ("track", "greenscreen", "split", "dynamic") and candidates:
            from ultralytics import YOLO

            yolo_det = YOLO(str(model_path))

        manifest: list[dict[str, Any]] = []
        skipped: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []
        render_t0 = time.monotonic()
        total_cands = max(1, len(candidates))
        eff_workers = max(1, min(4, int(cfg.render.render_workers)))

        def _process_candidate(
            idx: int,
            cand: Any,
            *,
            yolo_lock: threading.Lock | None = None,
        ) -> tuple[str, Any]:
            if cancel_check is not None and cancel_check():
                return ("cancelled", None)
            dur = round(cand.end - cand.start, 3)
            seg_file: Path | None = None
            seg_wav: Path | None = None
            try:
                if url_mode:
                    seg_file = download_video_section(
                        source,
                        cand.start,
                        cand.end,
                        wdir / "sections",
                        stem=f"{src_stem}_clip{idx}",
                    )
                    render_src = seg_file
                    r_start = 0.0
                    r_end = dur
                    clip_words = [
                        WordTiming(start=round(w.start - cand.start, 3), end=round(w.end - cand.start, 3), word=w.word, prob=w.prob)
                        for w in words
                        if w.end > cand.start and w.start < cand.end
                    ]
                    clip_scenes = [
                        round(s - cand.start, 3)
                        for s in scenes
                        if cand.start <= s <= cand.end
                    ]
                    clip_audio_bins = [
                        {**b, "t": round(float(b["t"]) - cand.start, 3)}
                        for b in audio_bins
                        if "t" in b and cand.start <= float(b["t"]) <= cand.end
                    ]
                    clip_peak = (
                        round(cand.peak - cand.start, 3)
                        if cand.peak is not None and cand.start <= cand.peak <= cand.end
                        else None
                    )
                else:
                    render_src = analysis_src
                    r_start = cand.start
                    r_end = cand.end
                    clip_words = [
                        w
                        for w in words
                        if w.end >= (r_start - 1.0) and w.start <= (r_end + 1.0)
                    ]
                    clip_scenes = scenes
                    clip_audio_bins = audio_bins
                    clip_peak = cand.peak

                if (chat_only or heatmap_fast_path) and has_audio_stream(render_src) and (
                    (cfg.asr.enabled and not no_asr) or heatmap_fast_path or twitch_chat_fast_path
                ):
                    seg_wav = wdir / f"{src_stem}_clip{idx}.wav"
                    subprocess.run(
                        [
                            "ffmpeg", "-y", "-ss", f"{r_start:.3f}", "-t", f"{dur:.3f}",
                            "-i", str(render_src), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le",
                            str(seg_wav),
                        ],
                        check=True,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    if (heatmap_fast_path or twitch_chat_fast_path) and not clip_audio_bins:
                        clip_audio_bins = compute_audio_bins(seg_wav)
                    if cfg.asr.enabled and not no_asr:
                        glossary = harvest_asr_glossary(
                            render_src,
                            info_json=eff_info_json,
                            chat_messages=chat_messages,
                            extra_hotwords=eff_asr.hotwords,
                            ocr_vocab=eff_asr.ocr_vocab,
                            start=r_start,
                            duration=dur,
                        )
                        raw_seg_words = transcribe_audio(seg_wav, asr_config=eff_asr, hotwords=glossary)
                        clip_words = [
                            WordTiming(
                                start=round(w.start + r_start, 3),
                                end=round(w.end + r_start, 3),
                                word=w.word,
                                prob=w.prob,
                            )
                            for w in raw_seg_words
                        ]

                out_mp4 = odir / f"{src_stem}_clip{idx}_{int(dur)}s.mp4"
                cand_vir = float((cand.score_breakdown or {}).get("virality", 0.0))
                cand_badge = (
                    f"TOP {cfg.detection.highlight_top_k}"
                    if cand.highlighted and cfg.detection.highlight_top_k > 0
                    else ""
                )
                lock_kwargs: dict[str, Any] = {"yolo_lock": yolo_lock} if yolo_lock is not None else {}
                item = _render_one_clip(
                    video_path=render_src,
                    clip_start=r_start,
                    clip_end=r_end,
                    out_mp4=out_mp4,
                    work_dir=wdir,
                    config=cfg,
                    mode=eff_mode,
                    hook=hook or cand.hook,
                    cam_box_tuple=cam_box_tuple,
                    logo_box_tuple=logo_box_tuple,
                    words=clip_words,
                    scenes=clip_scenes,
                    audio_bins=clip_audio_bins,
                    score=cand.score,
                    peak=clip_peak,
                    score_breakdown=cand.score_breakdown,
                    virality=cand_vir,
                    virality_rank=cand.virality_rank or idx,
                    highlighted=cand.highlighted,
                    badge=cand_badge,
                    overlay=eff_overlay,
                    handle=eff_handle,
                    yolo_det=yolo_det,
                    yolo_seg=yolo_seg,
                    model_path=model_path,
                    seg_model_path=seg_model_path,
                    fps_override=fps,
                    clip_index=idx - 1,
                    export_kits=export_kits,
                    on_process_start=on_process_start,
                    on_process_end=on_process_end,
                    cancel_check=cancel_check,
                    layout_cuts=layout_cuts,
                    credit_text=resolved_credit_text,
                    credit_platform=resolved_credit_platform,
                    **lock_kwargs,
                )
                item["start"] = cand.start
                item["end"] = cand.end
                return ("ok", (item, out_mp4, cand_vir, cand_badge))
            except PipelineCancelledError:
                return ("cancelled", None)
            except Exception as clip_exc:  # noqa: BLE001
                if cancel_check is not None and cancel_check():
                    return ("cancelled", None)
                return (
                    "error",
                    {"clip_index": idx, "start": cand.start, "end": cand.end, "error": str(clip_exc)},
                )
            finally:
                if cfg.queue.cleanup_temp:
                    _cleanup_paths([seg_file, seg_wav])

        if eff_workers <= 1 or len(candidates) <= 1:
            for idx, cand in enumerate(candidates, start=1):
                if cancel_check is not None and cancel_check():
                    return {
                        "ok": False,
                        "status": "cancelled",
                        "clips": manifest,
                        "skipped": skipped,
                        "errors": errors,
                        "error": "Cancelled by user",
                    }
                _report("rendering", round(0.45 + 0.50 * ((idx - 1) / total_cands), 3))
                status_tag, payload = _process_candidate(idx, cand)
                if status_tag == "cancelled":
                    return {
                        "ok": False,
                        "status": "cancelled",
                        "clips": manifest,
                        "skipped": skipped,
                        "errors": errors,
                        "error": "Cancelled by user",
                    }
                if status_tag == "ok":
                    item, out_mp4, cand_vir, cand_badge = payload
                    manifest.append(item)
                    if on_clip_done is not None:
                        on_clip_done(item)
                    elapsed = time.monotonic() - render_t0
                    avg_per_clip = elapsed / idx
                    rem_eta = round(avg_per_clip * max(0, len(candidates) - idx), 1)
                    _report("rendering", round(0.45 + 0.50 * (idx / total_cands), 3), rem_eta)
                    badge_log = f"[★ {cand_badge}] " if cand_badge else ""
                    log_err(
                        f"[ok] {badge_log}{out_mp4} ({cand.start:.2f}s -> {cand.end:.2f}s, "
                        f"virality={cand_vir:.1f} (#{cand.virality_rank or idx}), score={cand.score})"
                    )
                else:
                    errors.append(payload)
                    log_err(f"[error] clip {idx} failed: {payload['error']}")
        else:
            _report("rendering", 0.45)
            yolo_lock = threading.Lock()
            state_lock = threading.Lock()
            results_by_idx: dict[int, tuple[str, Any]] = {}
            completed_count = 0
            cancelled_flag = False

            def _run_worker(idx: int, cand: Any) -> tuple[int, str, Any]:
                nonlocal completed_count
                status_tag, payload = _process_candidate(idx, cand, yolo_lock=yolo_lock)
                if status_tag == "ok":
                    item, out_mp4, cand_vir, cand_badge = payload
                    with state_lock:
                        completed_count += 1
                        done_n = completed_count
                        if on_clip_done is not None:
                            on_clip_done(item)
                        elapsed = time.monotonic() - render_t0
                        avg_per_clip = elapsed / done_n
                        rem_eta = round(avg_per_clip * max(0, len(candidates) - done_n), 1)
                        _report("rendering", round(0.45 + 0.50 * (done_n / total_cands), 3), rem_eta)
                        badge_log = f"[★ {cand_badge}] " if cand_badge else ""
                        log_err(
                            f"[ok] {badge_log}{out_mp4} ({cand.start:.2f}s -> {cand.end:.2f}s, "
                            f"virality={cand_vir:.1f} (#{cand.virality_rank or idx}), score={cand.score})"
                        )
                elif status_tag == "error":
                    with state_lock:
                        completed_count += 1
                        log_err(f"[error] clip {idx} failed: {payload['error']}")
                return (idx, status_tag, payload)

            with concurrent.futures.ThreadPoolExecutor(max_workers=eff_workers) as pool:
                future_map = {
                    pool.submit(_run_worker, idx, cand): idx
                    for idx, cand in enumerate(candidates, start=1)
                }
                for fut in concurrent.futures.as_completed(future_map):
                    if fut.cancelled():
                        continue
                    idx, status_tag, payload = fut.result()
                    results_by_idx[idx] = (status_tag, payload)
                    if status_tag == "cancelled" or (cancel_check is not None and cancel_check()):
                        cancelled_flag = True
                        for pending_f in future_map:
                            if not pending_f.done():
                                pending_f.cancel()

            for idx in range(1, len(candidates) + 1):
                entry = results_by_idx.get(idx)
                if entry is None:
                    continue
                status_tag, payload = entry
                if status_tag == "ok":
                    manifest.append(payload[0])
                elif status_tag == "error":
                    errors.append(payload)

            if cancelled_flag:
                return {
                    "ok": False,
                    "status": "cancelled",
                    "clips": manifest,
                    "skipped": skipped,
                    "errors": errors,
                    "error": "Cancelled by user",
                }

        manifest = apply_virality_highlights(manifest, highlight_top_k=cfg.detection.highlight_top_k)
        for item in manifest:
            _sync_clip_meta_highlights(item)
        highlighted_clips = [c for c in manifest if c.get("highlighted")]

        manifest_path = wdir / f"{src_stem}_manifest.json"
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

        if errors and not manifest:
            return {
                "error": f"All {len(errors)} clip render(s) failed: {errors[0]['error']}",
                "unlimited": eff_max_clips <= 0,
                "highlight_top_k": cfg.detection.highlight_top_k,
                "clips": manifest,
                "highlighted_clips": highlighted_clips,
                "manifest_path": str(manifest_path),
                "skipped": skipped,
                "errors": errors,
            }

        status_val = "partial" if errors else "completed"
        _report(status_val, 1.0, 0.0)
        return {
            "ok": True,
            "status": status_val,
            "unlimited": eff_max_clips <= 0,
            "highlight_top_k": cfg.detection.highlight_top_k,
            "clips": manifest,
            "highlighted_clips": highlighted_clips,
            "manifest_path": str(manifest_path),
            "skipped": skipped,
            "errors": errors,
        }
    except PipelineCancelledError:
        return {"ok": False, "status": "cancelled", "clips": [], "error": "Cancelled by user"}
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}
    finally:
        if cfg.queue.cleanup_temp:
            _cleanup_paths(temp_root_files)
            if not url_mode and src_stem:
                _cleanup_paths([wdir / f"{src_stem}.wav"])
        if yolo_det is not None:
            del yolo_det
        if yolo_seg is not None:
            del yolo_seg
        gc.collect()
        try:
            import torch

            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except (ImportError, RuntimeError) as exc:
            log_err(f"[warn] failed to clear CUDA cache: {exc}")
