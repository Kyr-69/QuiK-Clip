"""Decoupled, stdout-clean clipping pipeline returning structured dicts."""

from __future__ import annotations

import gc
import hashlib
import json
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from . import reframe as _reframe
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
    build_dual_cam_filter,
    build_split_stack_filter,
    detect_dual_cam_regions,
    detect_facecam_regions,
    plan_track_sendcmd,
)
from .render import (
    lookup_music_credit,
    render_clip_nvenc,
    render_hyperframes_overlay,
    resolve_safe_zone_cutout_xy,
    select_bg_music_track,
    write_ass_captions,
    write_clip_metadata,
)
from .selector import (
    derive_hook_text,
    llm_configured,
    score_windows,
    select_chat_spike_windows,
    select_highlights_with_llm,
)
from .signals import (
    WordTiming,
    compute_chat_bins,
    download_video_section,
    find_chat_file,
    has_audio_stream,
    ingest_audio_and_chat,
    load_chat_messages,
    load_or_extract_signals,
    load_yt_heatmap,
    merge_subwords,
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


def _normalize_mode(mode: str | None) -> str | None:
    """Normalize layout mode aliases (e.g. 'pip' -> 'greenscreen')."""
    if mode is None:
        return None
    clean = mode.strip().lower()
    return "greenscreen" if clean == "pip" else clean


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
    selected = list(llm_cands[:top_k])
    if len(selected) < top_k:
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
            if len(selected) >= top_k:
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
) -> dict[str, Any]:
    """Analyze VOD/video signals and return ranked highlight candidates without rendering."""
    ok, err = validate_source(source, require_absolute_local=require_absolute_local)
    if not ok:
        return {"error": err}

    wdir = (work_dir or config.resolve_path(config.paths.work_dir)).resolve()
    wdir.mkdir(parents=True, exist_ok=True)
    eff_max_clips = max(1, int(max_clips)) if max_clips is not None else config.detection.max_clips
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
        if url_mode:
            ingested = ingest_audio_and_chat(source, wdir / "ingest")
            analysis_src = Path(ingested["audio_path"])
            info_json = ingested.get("info_json")
            resolved_chat = Path(chat_path) if chat_path else ingested.get("chat_path")
            temp_files.append(analysis_src)
        else:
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
        chat_bins: list[dict[str, float]] = []
        meta_probe = None
        if resolved_chat is not None and Path(resolved_chat).exists():
            chat_messages = load_chat_messages(Path(resolved_chat))
            meta_probe = probe_video(analysis_src)
            chat_bins = compute_chat_bins(chat_messages, duration=meta_probe.duration, bin_sec=eff_chat_bin)
            log_err(f"[info] loaded {len(chat_messages)} chat messages from {Path(resolved_chat).name}")

        if chat_only:
            if not chat_bins or meta_probe is None:
                return {"error": "chat_only requires a chat JSON file"}
            meta = meta_probe
            candidates = select_chat_spike_windows(
                chat_bins=chat_bins,
                duration=meta.duration,
                clip_len=target_len,
                pre_roll=eff_pre_roll,
                top_k=eff_max_clips,
                bin_sec=eff_chat_bin,
            )
            scenes: list[float] = []
            audio_bins: list[dict[str, float]] = []
            words: list[WordTiming] = []
        else:
            meta, scenes, audio_bins, words = load_or_extract_signals(
                source=analysis_src,
                work_dir=wdir,
                whisper_model=eff_asr.model,
                no_asr=no_asr,
                asr_config=eff_asr,
                detection_config=config.detection,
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

        return {
            "ok": True,
            "source": source,
            "duration": meta.duration,
            "is_url": url_mode,
            "candidates": [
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
            ],
        }
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}
    finally:
        if config.queue.cleanup_temp:
            _cleanup_paths(temp_files)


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
) -> dict[str, Any]:
    meta = probe_video(video_path)
    dur = max(0.5, round(clip_end - clip_start, 3))
    fps = fps_override or config.render.fps
    eff_mode = _normalize_mode(mode if mode is not None else config.reframe.default_mode) or "greenscreen"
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
    result_item: dict[str, Any] | None = None
    try:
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
        active_cam_box: tuple[int, int, int, int] | None = None
        all_cams: list[tuple[int, int, int, int]] = []

        if eff_mode in ("track", "greenscreen", "split"):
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
            if active_cam_box is None and effective_mode in ("greenscreen", "split"):
                log_err(f"[info] {out_mp4.stem}: no stationary facecam detected; falling back to track mode")
                effective_mode = "track"
            if cam_box_tuple and cam_box_tuple not in all_cams:
                all_cams = [cam_box_tuple, *all_cams]

        ass_hook = "" if overlay_webm is not None else clip_hook
        if config.captions.enabled:
            ass_path = write_ass_captions(
                words=clip_words,
                clip_start=clip_start,
                clip_end=clip_end,
                ass_path=work_dir / f"{out_mp4.stem}.ass",
                hook_text=ass_hook,
                captions_config=config.captions,
                render_config=config.render,
                mode=effective_mode,
            )
            temp_paths.append(ass_path)

        if effective_mode == "greenscreen" and active_cam_box is not None:
            sendcmd_path = work_dir / f"{out_mp4.stem}.sendcmd"
            temp_paths.append(sendcmd_path)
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
        elif effective_mode == "track":
            sendcmd_path = work_dir / f"{out_mp4.stem}.sendcmd"
            temp_paths.append(sendcmd_path)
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
            )
        elif effective_mode == "split" and active_cam_box is not None:
            sendcmd_path = work_dir / f"{out_mp4.stem}.sendcmd"
            temp_paths.append(sendcmd_path)
            split_cam_h = round(config.render.height * 0.35) & ~1
            split_game_h = config.render.height - split_cam_h
            crop_w_override = min(
                meta.width & ~1,
                round(meta.height * (config.render.width / float(split_game_h))) & ~1,
            )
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
            )
            layout_filter = build_split_stack_filter(
                active_cam_box,
                game_track_filter=game_track,
                width=config.render.width,
                height=config.render.height,
            )
        elif effective_mode == "dual":
            top_box, bot_box = detect_dual_cam_regions(
                video_path=video_path,
                start=clip_start,
                duration=dur,
                src_w=meta.width,
                src_h=meta.height,
            )
            layout_filter = build_dual_cam_filter(
                top_box,
                bot_box,
                width=config.render.width,
                height=config.render.height,
            )
        else:
            layout_filter = build_blur_stack_filter(
                width=config.render.width,
                height=config.render.height,
                blur_radius=config.reframe.blur_radius,
                blur_brightness=config.reframe.blur_brightness,
            )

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
            captions_enabled=config.captions.enabled,
            on_process_start=on_process_start,
            on_process_end=on_process_end,
            cancel_check=cancel_check,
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
        )
        if meta_path.is_file():
            try:
                meta_payload = json.loads(meta_path.read_text(encoding="utf-8"))
                meta_payload["mode"] = effective_mode
                meta_payload["cam_box"] = list(active_cam_box) if active_cam_box else None
                if score_breakdown:
                    meta_payload["score_breakdown"] = score_breakdown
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
        }
        if score_breakdown:
            result_item["score_breakdown"] = score_breakdown
        if ass_path is not None and ass_path.is_file():
            result_item["ass"] = str(ass_path)
        if export_kits:
            kit = build_publish_kit(result_item, default_hashtags=config.render.default_hashtags, fps=fps)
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
) -> dict[str, Any]:
    """Render a single [start, end] segment from a local video or URL."""
    ok, err = validate_source(source, require_absolute_local=require_absolute_local)
    if not ok:
        return {"error": err}
    if end <= start:
        return {"error": f"Invalid segment range: end ({end}) must be greater than start ({start})"}

    cfg = apply_overrides(config, overrides)
    wdir = (work_dir or cfg.resolve_path(cfg.paths.work_dir)).resolve()
    odir = (output_dir or cfg.resolve_path(cfg.paths.output_dir)).resolve()
    wdir.mkdir(parents=True, exist_ok=True)
    odir.mkdir(parents=True, exist_ok=True)

    downloaded_seg: Path | None = None
    seg_wav: Path | None = None
    salt = hashlib.sha1(f"{source}:{start}:{end}:{time.time_ns()}".encode("utf-8")).hexdigest()[:8]
    try:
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
        else:
            video_path = Path(source)
            rel_start = start
            rel_end = end

        seg_words: list[WordTiming] = []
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
            raw_words = transcribe_audio(seg_wav, asr_config=cfg.asr)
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
            words=seg_words,
            export_kits=export_kits,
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
        cfg = apply_overrides(cfg, {"detection": {"max_clips": int(max_clips)}})

    eff_mode = _normalize_mode(mode if mode is not None else cfg.reframe.default_mode) or "greenscreen"
    eff_overlay = overlay if overlay is not None else cfg.reframe.overlay
    eff_handle = handle if handle is not None else cfg.reframe.handle
    eff_chat_bin = cfg.detection.chat_bin_sec if chat_bin is None else chat_bin
    eff_pre_roll = cfg.detection.chat_pre_roll_sec if pre_roll is None else pre_roll
    eff_asr = cfg.asr if whisper_model is None else replace(cfg.asr, model=whisper_model)

    wdir = (work_dir or cfg.resolve_path(cfg.paths.work_dir)).resolve()
    odir = (output_dir or cfg.resolve_path(cfg.paths.output_dir)).resolve()
    wdir.mkdir(parents=True, exist_ok=True)
    odir.mkdir(parents=True, exist_ok=True)

    cam_box_tuple: tuple[int, int, int, int] | None = None
    if cam_box:
        try:
            parts = [int(x.strip()) for x in cam_box.split(",")]
        except (TypeError, ValueError):
            return {"error": "cam_box must be 4 integers: x,y,w,h"}
        if len(parts) != 4 or parts[0] < 0 or parts[1] < 0 or parts[2] <= 0 or parts[3] <= 0:
            return {"error": "cam_box must be 4 valid integers: x,y,w,h (x>=0, y>=0, w>0, h>0)"}
        cam_box_tuple = (parts[0], parts[1], parts[2], parts[3])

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
        if url_mode and not section:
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
            []
            if trim_idle or info_json is None
            else load_yt_heatmap(Path(info_json), lag_shift_sec=cfg.detection.heatmap_lag_shift_sec)
        )
        if section_offset > 0.0 and heatmap:
            heatmap = [
                {"t": round(float(h["t"]) - section_offset, 2), "value": float(h["value"])}
                for h in heatmap
                if float(h["t"]) >= section_offset
            ]
        chat_bins: list[dict[str, float]] = []
        meta_probe = None
        if resolved_chat is not None and Path(resolved_chat).exists():
            chat_messages = load_chat_messages(Path(resolved_chat))
            if section_offset > 0.0 and chat_messages:
                chat_messages = [
                    {**m, "t": round(float(m["t"]) - section_offset, 3)}
                    for m in chat_messages
                    if float(m["t"]) >= section_offset
                ]
            meta_probe = probe_video(analysis_src)
            chat_bins = compute_chat_bins(chat_messages, duration=meta_probe.duration, bin_sec=eff_chat_bin)
            log_err(f"[info] loaded {len(chat_messages)} chat messages from {Path(resolved_chat).name}")

        if chat_only:
            if not chat_bins or meta_probe is None:
                return {"error": "chat_only requires a chat JSON file"}
            meta = meta_probe
            candidates = select_chat_spike_windows(
                chat_bins=chat_bins,
                duration=meta.duration,
                clip_len=target_len,
                pre_roll=eff_pre_roll,
                top_k=cfg.detection.max_clips,
                bin_sec=eff_chat_bin,
            )
            scenes: list[float] = []
            audio_bins: list[dict[str, float]] = []
            words: list[WordTiming] = []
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
                top_k=cfg.detection.max_clips,
                detection=cfg.detection,
            )

        model_path = cfg.resolve_model(cfg.reframe.det_model)
        seg_model_path = cfg.resolve_model(cfg.reframe.seg_model)
        if eff_mode in ("track", "greenscreen", "split") and candidates:
            from ultralytics import YOLO

            yolo_det = YOLO(str(model_path))

        manifest: list[dict[str, Any]] = []
        skipped: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []
        render_t0 = time.monotonic()
        total_cands = max(1, len(candidates))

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

                if chat_only and cfg.asr.enabled and not no_asr and has_audio_stream(render_src):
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
                    raw_seg_words = transcribe_audio(seg_wav, asr_config=eff_asr)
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
                    words=clip_words,
                    scenes=clip_scenes,
                    audio_bins=clip_audio_bins,
                    score=cand.score,
                    peak=clip_peak,
                    score_breakdown=cand.score_breakdown,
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
                )
                item["start"] = cand.start
                item["end"] = cand.end
                manifest.append(item)
                if on_clip_done is not None:
                    on_clip_done(item)
                elapsed = time.monotonic() - render_t0
                avg_per_clip = elapsed / idx
                rem_eta = round(avg_per_clip * max(0, len(candidates) - idx), 1)
                _report("rendering", round(0.45 + 0.50 * (idx / total_cands), 3), rem_eta)
                log_err(f"[ok] {out_mp4} ({cand.start:.2f}s -> {cand.end:.2f}s, score={cand.score})")
            except PipelineCancelledError:
                return {
                    "ok": False,
                    "status": "cancelled",
                    "clips": manifest,
                    "skipped": skipped,
                    "errors": errors,
                    "error": "Cancelled by user",
                }
            except Exception as clip_exc:  # noqa: BLE001
                if cancel_check is not None and cancel_check():
                    return {
                        "ok": False,
                        "status": "cancelled",
                        "clips": manifest,
                        "skipped": skipped,
                        "errors": errors,
                        "error": "Cancelled by user",
                    }
                errors.append({"clip_index": idx, "start": cand.start, "end": cand.end, "error": str(clip_exc)})
                log_err(f"[error] clip {idx} failed: {clip_exc}")
            finally:
                if cfg.queue.cleanup_temp:
                    _cleanup_paths([seg_file, seg_wav])

        manifest_path = wdir / f"{src_stem}_manifest.json"
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

        if errors and not manifest:
            return {
                "error": f"All {len(errors)} clip render(s) failed: {errors[0]['error']}",
                "clips": manifest,
                "manifest_path": str(manifest_path),
                "skipped": skipped,
                "errors": errors,
            }

        status_val = "partial" if errors else "completed"
        _report(status_val, 1.0, 0.0)
        return {
            "ok": True,
            "status": status_val,
            "clips": manifest,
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
