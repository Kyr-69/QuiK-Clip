"""Automated 30-second vertical clipping pipeline CLI (quik-clip / dropzone-clipper)."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from .config import DEFAULT_ROOT_DIR, apply_overrides, load_config
from .paths import PACKAGE_DIST_NAME, get_version
from .pipeline import check_environment, clean_work_dir, detect_highlights, run_pipeline
from .publish_kit import build_publish_kit
from .queue import JobQueue
from .signals import download_twitch_chat, extract_twitch_vod_id

ROOT_DIR = DEFAULT_ROOT_DIR


def cmd_ingest(url: str, input_dir: Path, section: str = "") -> Path:
    input_dir.mkdir(parents=True, exist_ok=True)
    safe_sec = re.sub(r"[^0-9A-Za-z._-]+", "_", section.lstrip("*")).strip("_") if section else ""
    if safe_sec:
        out_tmpl = str(input_dir / f"%(title).80B [%(id)s]_sec_{safe_sec}.%(ext)s")
    else:
        out_tmpl = str(input_dir / "%(title).80B [%(id)s].%(ext)s")
    cmd = [
        "yt-dlp",
        "-f", "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[height<=1080][ext=mp4]/b",
        "--merge-output-format", "mp4",
        "--write-info-json",
        "--write-subs", "--sub-langs", "live_chat",
        "--print", "after_move:filepath",
    ]
    if section:
        cmd.extend(["--download-sections", section, "--force-keyframes-at-cuts"])
    cmd.extend(["-o", out_tmpl, url])
    res = subprocess.run(cmd, check=True, capture_output=True, text=True)
    printed = [Path(line.strip()) for line in res.stdout.splitlines() if line.strip()]
    mp4 = next((p for p in reversed(printed) if p.exists()), None)
    if mp4 is None:
        mp4s = sorted(input_dir.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not mp4s:
            raise FileNotFoundError("yt-dlp finished but no .mp4 file was found in input/")
        mp4 = mp4s[0]
    if extract_twitch_vod_id(url):
        chat_out = mp4.with_suffix(".chat.json")
        if not chat_out.exists():
            download_twitch_chat(url, chat_out)
    return mp4


def cmd_check(as_json: bool = False, config_path: str | None = None) -> None:
    cfg = load_config(config_path)
    res = check_environment(cfg)
    if as_json:
        print(json.dumps(res, indent=2))
        if "error" in res or not res.get("ok"):
            raise SystemExit(1)
        return
    if "error" in res:
        print(f"error: {res['error']}", file=sys.stderr)
        raise SystemExit(1)
    print(f"quik-clip={res.get('version', get_version())} mode={res.get('install_mode', 'unknown')} root={res.get('data_root', '')}")
    print(f"torch={res['torch']} cuda={res['cuda']}")
    if res.get("gpu"):
        print(f"gpu={res['gpu']}")
    print(f"ctranslate2_cuda_devices={res['ctranslate2_cuda_devices']}")
    print(f"scenedetect={res['scenedetect']}")
    print(f"ultralytics={res['ultralytics']}")
    if res.get("twitch_downloader_cli"):
        print(f"twitch_downloader_cli={res['twitch_downloader_cli']}")
    for name, info in res["tools"].items():
        if info.get("version"):
            print(info["version"])
        if not info.get("ok"):
            raise SystemExit(f"{name} check failed")
    print("all checks passed")


def build_cli_overrides(args: argparse.Namespace) -> dict[str, Any]:
    """Convert explicit CLI flags (non-None) into a config override dict."""
    overrides: dict[str, Any] = {}
    if getattr(args, "bg_preset", None) is not None:
        overrides.setdefault("bg_music", {})["preset"] = args.bg_preset
    if getattr(args, "no_bg_music", False):
        overrides.setdefault("bg_music", {})["enabled"] = False
    if getattr(args, "whisper", None) is not None:
        overrides.setdefault("asr", {})["model"] = args.whisper
    if getattr(args, "hotwords", None) is not None:
        terms = [w.strip() for w in str(args.hotwords).split(",") if w.strip()]
        overrides.setdefault("asr", {})["hotwords"] = terms
    if getattr(args, "no_ocr_vocab", False):
        overrides.setdefault("asr", {})["ocr_vocab"] = False
    if getattr(args, "fps", None) is not None:
        overrides.setdefault("render", {})["fps"] = int(args.fps)
    if getattr(args, "caption_style", None) is not None:
        overrides.setdefault("captions", {})["preset"] = args.caption_style
    if getattr(args, "safe_zone", None):
        overrides.setdefault("captions", {})["safe_zone"] = args.safe_zone
    if getattr(args, "no_punch_zoom", False):
        overrides.setdefault("reframe", {})["punch_zoom"] = False
    elif getattr(args, "punch_zoom", False):
        overrides.setdefault("reframe", {})["punch_zoom"] = True
    if getattr(args, "no_logo_protect", False):
        overrides.setdefault("reframe", {})["logo_protect"] = False
    if getattr(args, "trim_silence", False):
        overrides.setdefault("render", {})["trim_silence"] = True
    sfx_preset = getattr(args, "sfx_preset", None)
    if sfx_preset is not None:
        overrides.setdefault("render", {})["sfx_preset"] = sfx_preset
        overrides.setdefault("render", {})["sfx_enabled"] = sfx_preset != "none"
    elif getattr(args, "sfx", False):
        overrides.setdefault("render", {})["sfx_enabled"] = True
    if getattr(args, "proofread_captions", False):
        overrides.setdefault("captions", {})["llm_proofread"] = True
    if getattr(args, "no_srt", False):
        overrides.setdefault("captions", {})["export_srt"] = False
    if getattr(args, "no_credit", False):
        overrides.setdefault("captions", {})["credit_enabled"] = False
    else:
        credit_text = getattr(args, "credit", None)
        if credit_text is not None:
            overrides.setdefault("captions", {})["credit_text"] = str(credit_text).strip()
            if str(credit_text).strip():
                overrides.setdefault("captions", {})["credit_enabled"] = True
        credit_platform = getattr(args, "credit_platform", None)
        if credit_platform is not None and str(credit_platform).strip().lower() != "auto":
            overrides.setdefault("captions", {})["credit_platform"] = str(credit_platform).strip().lower()
    workers = getattr(args, "workers", None)
    if workers is not None:
        overrides.setdefault("render", {})["render_workers"] = max(1, min(4, int(workers)))
    return overrides


def cmd_detect(args: argparse.Namespace) -> None:
    cfg = load_config(getattr(args, "config", None))
    cli_ov = build_cli_overrides(args)
    if cli_ov:
        cfg = apply_overrides(cfg, cli_ov)
    work_dir = Path(args.work_dir) if args.work_dir is not None else cfg.resolve_path(cfg.paths.work_dir)
    res = detect_highlights(
        source=args.source,
        config=cfg,
        max_clips=args.top,
        clip_len=args.len,
        no_asr=args.no_asr,
        chat_path=args.chat,
        chat_only=args.chat_only,
        work_dir=work_dir,
    )
    if args.json:
        print(json.dumps(res, indent=2))
        if "error" in res:
            raise SystemExit(1)
        return
    if "error" in res:
        print(f"error: {res['error']}", file=sys.stderr)
        raise SystemExit(1)
    for idx, cand in enumerate(res.get("candidates", []), start=1):
        rank = cand.get("virality_rank", idx)
        vir = cand.get("virality", (cand.get("score_breakdown") or {}).get("virality", 0.0))
        badge_txt = f"[★ {cand['badge']}] " if cand.get("highlighted") and cand.get("badge") else ""
        print(
            f"[{idx}] {badge_txt}{cand['start']:.2f}s -> {cand['end']:.2f}s "
            f"(virality={float(vir):.1f} (#{rank}), score={cand['score']}, hook={cand.get('hook', '')})"
        )


def cmd_run(args: argparse.Namespace) -> None:
    cfg = load_config(getattr(args, "config", None))
    cli_ov = build_cli_overrides(args)
    if cli_ov:
        cfg = apply_overrides(cfg, cli_ov)

    work_dir = Path(args.work_dir) if args.work_dir is not None else cfg.resolve_path(cfg.paths.work_dir)
    output_dir = Path(args.output_dir) if args.output_dir is not None else cfg.resolve_path(cfg.paths.output_dir)

    res = run_pipeline(
        source=args.source,
        config=cfg,
        mode=args.mode,
        max_clips=args.top,
        section=args.section,
        cam_box=args.cam_box,
        logo_box=getattr(args, "logo_box", ""),
        clip_len=args.len,
        fps=args.fps,
        whisper_model=args.whisper,
        hook=args.hook,
        overlay=args.overlay,
        handle=args.handle,
        no_asr=args.no_asr,
        trim_idle=args.trim_idle,
        chat_path=args.chat,
        chat_only=args.chat_only,
        chat_bin=args.chat_bin,
        pre_roll=args.pre_roll,
        work_dir=work_dir,
        output_dir=output_dir,
        export_kits=bool(getattr(args, "export_kits", False)),
        fresh=bool(getattr(args, "fresh", False)),
        layout_cuts=getattr(args, "layout_cuts", None),
        credit_text=getattr(args, "credit", None),
        credit_platform=getattr(args, "credit_platform", "auto"),
        no_credit=bool(getattr(args, "no_credit", False)),
    )
    if getattr(args, "json", False):
        print(json.dumps(res, indent=2))
        if "error" in res and not res.get("ok"):
            raise SystemExit(1)
        return
    if "error" in res and not res.get("ok"):
        print(f"error: {res['error']}", file=sys.stderr)
        raise SystemExit(1)
    for idx, item in enumerate(res.get("clips", []), start=1):
        rank = item.get("virality_rank", idx)
        vir = item.get("virality", (item.get("score_breakdown") or {}).get("virality", 0.0))
        badge_txt = f"[★ {item['badge']}] " if item.get("highlighted") and item.get("badge") else ""
        kit_note = f", kit={item['kit_path']}" if item.get("kit_path") else ""
        print(
            f"[ok] {badge_txt}{item['clip']} ({item['start']:.2f}s -> {item['end']:.2f}s, "
            f"virality={float(vir):.1f} (#{rank}), score={item['score']}, cam={item['cam_box']}{kit_note})"
        )


def cmd_outputs(args: argparse.Namespace) -> None:
    cfg = load_config(getattr(args, "config", None))
    if args.job_id:
        queue = JobQueue(cfg, recover_orphans=False)
        try:
            res = queue.get_status(args.job_id)
            if "error" in res:
                if args.json:
                    print(json.dumps(res, indent=2))
                else:
                    print(f"error: {res['error']}", file=sys.stderr)
                raise SystemExit(1)
            clips = (res.get("result") or {}).get("clips") if isinstance(res.get("result"), dict) else []
            if args.export_kits and isinstance(clips, list):
                changed = False
                for item in clips:
                    if isinstance(item, dict) and not item.get("kit_path"):
                        item.update(
                            build_publish_kit(
                                item,
                                default_hashtags=cfg.render.default_hashtags,
                                description=cfg.render.post_description,
                                extra_lines=cfg.render.post_extra_lines,
                                max_hashtags=cfg.render.max_hashtags,
                                handle=cfg.reframe.handle,
                            )
                        )
                        changed = True
                if changed and isinstance(res.get("result"), dict):
                    queue.update_result_json(args.job_id, res["result"])
            if args.json:
                print(json.dumps(res, indent=2))
                return
            print(f"job={res['job_id']} status={res['status']} stage={res['stage']} progress={res['progress']}")
            for item in clips or []:
                kit = f" kit={item['kit_path']}" if item.get("kit_path") else ""
                print(f"  - {item.get('clip')}{kit}")
            return
        finally:
            queue.shutdown(wait=False)

    # List rendered clips in output_dir when no job_id is specified (no JobQueue/SQLite touched)
    limit = max(1, int(args.limit))
    out_dir = Path(args.output_dir) if args.output_dir else cfg.resolve_path(cfg.paths.output_dir)
    mp4_entries: list[tuple[float, Path]] = []
    if out_dir.is_dir():
        for p in out_dir.glob("*.mp4"):
            try:
                mp4_entries.append((p.stat().st_mtime, p))
            except OSError:
                continue
    mp4_entries.sort(key=lambda pair: pair[0], reverse=True)
    mp4s = [p for _, p in mp4_entries[:limit]]

    items: list[dict[str, Any]] = []
    for mp4 in mp4s:
        meta_p = mp4.with_suffix(".meta.json")
        entry: dict[str, Any] = {"clip": str(mp4), "meta": str(meta_p) if meta_p.is_file() else None}
        if meta_p.is_file():
            try:
                mdata = json.loads(meta_p.read_text(encoding="utf-8"))
                entry["hook"] = mdata.get("hook", "")
                entry["music_credit"] = mdata.get("music_credit")
            except (OSError, json.JSONDecodeError):
                pass
        if args.export_kits:
            entry.update(
                build_publish_kit(
                    entry,
                    default_hashtags=cfg.render.default_hashtags,
                    description=cfg.render.post_description,
                    extra_lines=cfg.render.post_extra_lines,
                    max_hashtags=cfg.render.max_hashtags,
                    handle=cfg.reframe.handle,
                )
            )
        items.append(entry)
    payload = {"ok": True, "output_dir": str(out_dir), "clips": items}
    if args.json:
        print(json.dumps(payload, indent=2))
        return
    for item in items:
        kit = f" kit={item['kit_path']}" if item.get("kit_path") else ""
        print(f"- {item['clip']}{kit}")


def cmd_clean(args: argparse.Namespace) -> None:
    cfg = load_config(getattr(args, "config", None))
    wdir = Path(args.work_dir) if getattr(args, "work_dir", None) else cfg.resolve_path(cfg.paths.work_dir)
    res = clean_work_dir(
        wdir,
        max_age_days=float(args.max_age_days),
        dry_run=bool(args.dry_run),
    )
    if args.json:
        print(json.dumps(res, indent=2))
        return
    action = "Would remove" if res["dry_run"] else "Removed"
    mb = res["freed_bytes"] / (1024 * 1024)
    print(f"{action} {res['removed_count']} scratch file(s) ({mb:.2f} MB) in {res['work_dir']}")


def cmd_watch(args: argparse.Namespace) -> None:
    from .watcher import watch_folder

    cfg = load_config(getattr(args, "config", None))
    cli_ov = build_cli_overrides(args)
    if cli_ov:
        cfg = apply_overrides(cfg, cli_ov)
    results = watch_folder(
        Path(args.folder),
        cfg,
        mode=args.mode,
        clip_len=args.len,
        max_clips=args.top,
        export_kits=not bool(args.no_kits),
        bg_preset=args.bg_preset,
        caption_preset=args.caption_style,
        cam_box=str(getattr(args, "cam_box", "") or ""),
        no_asr=bool(getattr(args, "no_asr", False)),
        poll_interval=args.poll,
        settle_sec=args.settle,
        process_existing=bool(args.process_existing),
        once=bool(args.once),
    )
    if args.json:
        print(json.dumps({"ok": True, "processed": results}, indent=2))
        return
    for entry in results:
        if entry.get("ok"):
            clips = entry.get("clips") or []
            print(f"[ok] {entry.get('source')} -> {len(clips)} clip(s)")
        else:
            print(f"[error] {entry.get('source')}: {entry.get('error', 'failed')}", file=sys.stderr)


def cmd_ui(args: argparse.Namespace) -> None:
    from .ui_server import serve_ui

    cfg = load_config(getattr(args, "config", None))
    serve_ui(cfg, host=args.host, port=args.port, open_browser=bool(args.open))


def cmd_inspect_audio(args: argparse.Namespace) -> None:
    from .audio_decode import inspect_audio

    try:
        cfg = load_config(getattr(args, "config", None))
        res = inspect_audio(
            args.source,
            config=cfg,
            start=float(args.start),
            duration=args.duration,
            transcribe=not bool(args.no_transcribe),
            low_conf_threshold=float(args.low_conf),
            extract_listen_mp3=args.extract_mp3,
        )
    except Exception as exc:  # noqa: BLE001
        res = {"ok": False, "error": str(exc)}

    if args.json:
        print(json.dumps(res, indent=2))
        if "error" in res:
            raise SystemExit(1)
        return
    if "error" in res:
        print(f"error: {res['error']}", file=sys.stderr)
        raise SystemExit(1)

    st = res.get("stream") or {}
    ld = res.get("loudness") or {}
    vd = res.get("vad") or {}
    asr = res.get("asr") or {}
    print(
        f"stream={st.get('codec', '')} {st.get('sample_rate', 0)}Hz "
        f"{st.get('channels', 0)}ch ({st.get('duration', 0.0):.2f}s)"
    )
    print(
        f"loudness=lufs:{ld.get('lufs')} tp:{ld.get('true_peak_db')}dBTP "
        f"lra:{ld.get('lra')} peak:{ld.get('peak_level_db')}dB rms:{ld.get('rms_level_db')}dB"
    )
    print(
        f"vad={vd.get('backend', '')} speech_ratio={vd.get('speech_ratio', 0.0)} "
        f"silence_pct={vd.get('silence_pct', 0.0)}% segments={len(vd.get('speech_segments') or [])}"
    )
    if asr.get("enabled"):
        print(
            f"asr=words:{asr.get('word_count', 0)} avg_prob:{asr.get('avg_word_prob', 0.0)} "
            f"low_conf:{len(asr.get('low_confidence_words') or [])}"
        )
    if res.get("listen_audio_path"):
        print(f"listen_mp3={res['listen_audio_path']}")
    for warn in res.get("warnings") or []:
        print(f"[warn] {warn}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="quik-clip", description="QuiK-Clip automated vertical clipping pipeline & MCP server")
    parser.add_argument("-V", "--version", action="version", version=f"{PACKAGE_DIST_NAME} {get_version()}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_chk = sub.add_parser("check", help="Verify GPU, FFmpeg NVENC, model cache, and installed tools")
    p_chk.add_argument("--config", default=None, help="Optional path to config.json")
    p_chk.add_argument("--json", action="store_true", help="Emit machine-readable JSON")

    p_ing = sub.add_parser("ingest", help="Download VOD + heatmap via yt-dlp into input/")
    p_ing.add_argument("url", help="YouTube/Twitch/Kick URL")
    p_ing.add_argument("--config", default=None, help="Optional path to config.json")
    p_ing.add_argument("--section", default="", help="Optional yt-dlp --download-sections range (e.g. '*815-850')")
    p_ing.add_argument("--json", action="store_true", help="Emit machine-readable JSON")

    p_det = sub.add_parser("detect", help="Preview ranked highlight windows without rendering MP4s")
    p_det.add_argument("source", help="Local video path or URL")
    p_det.add_argument("--config", default=None, help="Optional path to config.json")
    p_det.add_argument("--len", type=float, default=None, help="Target clip length in seconds")
    p_det.add_argument("--top", type=int, default=None, help="Max clips to generate (0 = unlimited viral moments; default from config)")
    p_det.add_argument("--whisper", default=None, help="faster-whisper model size")
    p_det.add_argument("--hotwords", default=None, help="Comma-separated ASR glossary terms (e.g. 'IShowFlip,IShowSpeed')")
    p_det.add_argument("--no-ocr-vocab", action="store_true", help="Disable on-screen OCR vocabulary harvesting for ASR")
    p_det.add_argument("--no-asr", action="store_true", help="Skip Whisper transcription")
    p_det.add_argument("--chat", default="", help="Path to chat JSON")
    p_det.add_argument("--chat-only", action="store_true", help="Select from chat spikes only")
    p_det.add_argument("--work-dir", default=None)
    p_det.add_argument("--json", action="store_true", help="Emit machine-readable JSON")

    p_run = sub.add_parser("run", help="Run clipping pipeline on a local video or URL")
    p_run.add_argument("source", help="Local video path or URL")
    p_run.add_argument("--config", default=None, help="Optional path to config.json")
    p_run.add_argument("--section", default="", help="Optional yt-dlp --download-sections range (e.g. '*815-850')")
    p_run.add_argument(
        "--mode",
        choices=["split", "blur", "pip", "greenscreen", "track", "dual", "dynamic"],
        default=None,
        help="9:16 layout mode: main modes 'split' (default; auto blur fallback) & 'blur' (first fallback); also 'pip'/'greenscreen', 'track', 'dual' (forces 50/50 dual-cam), 'dynamic'",
    )
    p_run.add_argument(
        "--layout-cuts",
        default=None,
        help="Experimental mid-clip cuts for --mode dynamic, e.g. '0:pip,11.5:fullscreen,16.5:pip'",
    )
    p_run.add_argument(
        "--caption-style",
        choices=["wordpop", "hormozi", "mrbeast", "minimal", "neon"],
        default=None,
        help="Caption style preset",
    )
    p_run.add_argument(
        "--safe-zone",
        choices=["universal", "tiktok", "shorts", "reels", "none"],
        default=None,
        help="9:16 platform UI safe-zone profile for captions and facecam placement",
    )
    p_run.add_argument(
        "--punch-zoom",
        action="store_true",
        help="Enable dynamic audio-peak punch-in zooms during tracking",
    )
    p_run.add_argument(
        "--no-punch-zoom",
        action="store_true",
        help="Disable dynamic audio-peak punch-in zooms during tracking",
    )
    p_run.add_argument("--cam-box", default="", help="Webcam crop x,y,w,h for split/greenscreen mode")
    p_run.add_argument("--logo-box", default="", help="Manual static logo box x,y,w,h to protect from crop slicing")
    p_run.add_argument("--no-logo-protect", action="store_true", help="Disable automatic static logo-safe framing")
    p_run.add_argument("--len", type=float, default=None, help="Target clip length in seconds")
    p_run.add_argument("--top", type=int, default=None, help="Max clips to generate (0 = unlimited viral moments; default from config)")
    p_run.add_argument("--fps", type=int, default=None, help="Output constant frame rate")
    p_run.add_argument("--whisper", default=None, help="faster-whisper model size")
    p_run.add_argument("--hotwords", default=None, help="Comma-separated ASR glossary terms (e.g. 'IShowFlip,IShowSpeed')")
    p_run.add_argument("--no-ocr-vocab", action="store_true", help="Disable on-screen OCR vocabulary harvesting for ASR")
    p_run.add_argument("--hook", default="", help="Optional top hook banner text")
    p_run.add_argument("--overlay", choices=["none", "hyperframes"], default=None, help="Motion overlay renderer")
    p_run.add_argument("--handle", default=None, help="Creator handle for HyperFrames overlay")
    p_run.add_argument("--no-asr", action="store_true", help="Skip Whisper transcription")
    p_run.add_argument("--trim-idle", action="store_true", help="Strip static idle screens via auto-editor")
    p_run.add_argument("--chat", default="", help="Path to TwitchDownloader chat JSON or yt-dlp .live_chat.json")
    p_run.add_argument("--chat-only", action="store_true", help="Select clips directly from chat spikes without scanning full VOD")
    p_run.add_argument("--chat-bin", type=float, default=None, help="Chat spike bin width in seconds")
    p_run.add_argument("--pre-roll", type=float, default=None, help="Seconds before chat spike to start clip")
    p_run.add_argument("--bg-preset", default=None, help="Background music / ambient preset name")
    p_run.add_argument("--no-bg-music", action="store_true", help="Disable background music and ambient fallback")
    p_run.add_argument("--trim-silence", action="store_true", help="Jump-cut dead-air silences inside clips")
    p_run.add_argument("--sfx", action="store_true", help="Enable procedural DMCA-safe SFX stingers")
    p_run.add_argument(
        "--sfx-preset",
        choices=["subtle", "punchy", "none"],
        default=None,
        help="Procedural SFX preset ('subtle', 'punchy', or 'none' to disable)",
    )
    p_run.add_argument(
        "--proofread-captions",
        action="store_true",
        help="Proofread low-confidence Whisper words via configured LLM",
    )
    p_run.add_argument("--no-srt", action="store_true", help="Skip exporting companion .srt subtitle files")
    p_run.add_argument(
        "--credit",
        default=None,
        help="Override streamer credit badge text (e.g. 'IShowSpeed'; auto-detected from VOD metadata by default)",
    )
    p_run.add_argument(
        "--credit-platform",
        choices=["auto", "youtube", "twitch", "kick", "none"],
        default="auto",
        help="Platform icon for in-clip streamer credit badge ('auto', 'youtube', 'twitch', 'kick', or 'none')",
    )
    p_run.add_argument("--no-credit", action="store_true", help="Disable in-clip streamer credit badge")
    p_run.add_argument("--workers", type=int, default=None, help="Parallel clip render workers (1-4)")
    p_run.add_argument("--export-kits", action="store_true", help="Generate cover.jpg, post.txt, and .kit.zip Publish Kits")
    p_run.add_argument("--fresh", action="store_true", help="Bypass cached signal/stamp files and re-analyze from scratch")
    p_run.add_argument("--work-dir", default=None)
    p_run.add_argument("--output-dir", default=None)
    p_run.add_argument("--json", action="store_true", help="Emit machine-readable JSON")

    p_out = sub.add_parser("outputs", help="Inspect rendered clips or a queued job and optionally build Publish Kits")
    p_out.add_argument("job_id", nargs="?", default=None, help="Optional MCP/queue job_id (omit to list output_dir)")
    p_out.add_argument("--config", default=None, help="Optional path to config.json")
    p_out.add_argument("--output-dir", default=None, help="Override output directory to list")
    p_out.add_argument("--limit", type=int, default=20, help="Max clips to list when job_id is omitted")
    p_out.add_argument("--export-kits", action="store_true", help="Generate Publish Kits (.cover.jpg, .post.txt, .kit.zip)")
    p_out.add_argument("--json", action="store_true", help="Emit machine-readable JSON")

    p_clean = sub.add_parser("clean", help="Remove stale scratch files from work_dir while preserving SQLite DB and watcher state")
    p_clean.add_argument("--config", default=None, help="Optional path to config.json")
    p_clean.add_argument("--work-dir", default=None, help="Override work directory to clean")
    p_clean.add_argument("--max-age-days", type=float, default=7.0, help="Remove scratch files older than N days (0 removes all)")
    p_clean.add_argument("--dry-run", action="store_true", help="List files that would be removed without deleting them")
    p_clean.add_argument("--json", action="store_true", help="Emit machine-readable JSON")

    p_watch = sub.add_parser("watch", help="OBS Replay Buffer / folder auto-clipper")
    p_watch.add_argument("folder", help="Local folder to watch for new video captures")
    p_watch.add_argument("--config", default=None, help="Optional path to config.json")
    p_watch.add_argument(
        "--mode",
        choices=["split", "blur", "pip", "greenscreen", "track", "dual", "dynamic"],
        default=None,
        help="9:16 layout mode: main modes 'split' (default; auto blur fallback) & 'blur' (first fallback); also 'pip'/'greenscreen', 'track', 'dual' (forces 50/50 dual-cam), 'dynamic'",
    )
    p_watch.add_argument(
        "--caption-style",
        choices=["wordpop", "hormozi", "mrbeast", "minimal", "neon"],
        default=None,
        help="Caption style preset",
    )
    p_watch.add_argument(
        "--safe-zone",
        choices=["universal", "tiktok", "shorts", "reels", "none"],
        default=None,
        help="9:16 platform UI safe-zone profile for captions and facecam placement",
    )
    p_watch.add_argument(
        "--punch-zoom",
        action="store_true",
        help="Enable dynamic audio-peak punch-in zooms during tracking",
    )
    p_watch.add_argument(
        "--no-punch-zoom",
        action="store_true",
        help="Disable dynamic audio-peak punch-in zooms during tracking",
    )
    p_watch.add_argument("--cam-box", default="", help="Webcam crop x,y,w,h for split/greenscreen mode")
    p_watch.add_argument("--no-asr", action="store_true", help="Skip Whisper transcription")
    p_watch.add_argument("--len", type=float, default=None, help="Target clip length in seconds")
    p_watch.add_argument("--top", type=int, default=1, help="Max clips to render per capture")
    p_watch.add_argument("--bg-preset", default=None, help="Background music / ambient preset name")
    p_watch.add_argument("--trim-silence", action="store_true", help="Jump-cut dead-air silences inside clips")
    p_watch.add_argument("--sfx", action="store_true", help="Enable procedural DMCA-safe SFX stingers")
    p_watch.add_argument(
        "--sfx-preset",
        choices=["subtle", "punchy", "none"],
        default=None,
        help="Procedural SFX preset ('subtle', 'punchy', or 'none' to disable)",
    )
    p_watch.add_argument(
        "--proofread-captions",
        action="store_true",
        help="Proofread low-confidence Whisper words via configured LLM",
    )
    p_watch.add_argument("--no-srt", action="store_true", help="Skip exporting companion .srt subtitle files")
    p_watch.add_argument("--workers", type=int, default=None, help="Parallel clip render workers (1-4)")
    p_watch.add_argument("--no-kits", action="store_true", help="Skip generating Publish Kits")
    p_watch.add_argument("--poll", type=float, default=2.0, help="Folder polling interval in seconds")
    p_watch.add_argument("--settle", type=float, default=1.5, help="File size settle wait in seconds")
    p_watch.add_argument("--process-existing", action="store_true", help="Clip existing unseen files on startup")
    p_watch.add_argument("--once", action="store_true", help="Run a single scan pass and exit")
    p_watch.add_argument("--json", action="store_true", help="Emit machine-readable JSON")

    p_ui = sub.add_parser("ui", help="Local Studio Web UI")
    p_ui.add_argument("--config", default=None, help="Optional path to config.json")
    p_ui.add_argument("--host", default="127.0.0.1", help="Bind host (default 127.0.0.1)")
    p_ui.add_argument("--port", type=int, default=8765, help="Bind port (default 8765)")
    p_ui.add_argument("--open", action="store_true", help="Open the Studio UI in the default browser")

    p_ia = sub.add_parser("inspect-audio", help="Decode audio stream specs, EBU R128 loudness, Silero VAD, and ASR confidence")
    p_ia.add_argument("source", help="Local audio or video file path")
    p_ia.add_argument("--start", type=float, default=0.0, help="Window start offset in seconds (default 0.0)")
    p_ia.add_argument("--duration", type=float, default=None, help="Optional window duration in seconds")
    p_ia.add_argument("--no-transcribe", action="store_true", help="Skip Whisper ASR confidence decoding")
    p_ia.add_argument("--low-conf", type=float, default=0.75, help="ASR low-confidence word threshold (default 0.75)")
    p_ia.add_argument("--extract-mp3", default=None, help="Optional output path for 16kHz mono 64k MP3 listen file")
    p_ia.add_argument("--config", default=None, help="Optional path to config.json")
    p_ia.add_argument("--json", action="store_true", help="Emit machine-readable JSON")

    p_mcp = sub.add_parser("mcp", help="Launch the universal FastMCP server (stdio, streamable-http, sse)")
    p_mcp.add_argument("mcp_args", nargs=argparse.REMAINDER, help="Flags forwarded to quik-clip-mcp")
    return parser


def main(argv: list[str] | None = None) -> None:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    # Forward `quik-clip mcp ...` directly to mcp_server.main so flags like --transport/--help work transparently.
    if raw_argv and raw_argv[0] == "mcp":
        from .mcp_server import main as mcp_main

        mcp_main(raw_argv[1:])
        return

    parser = build_parser()
    args = parser.parse_args(raw_argv)
    if args.command == "check":
        cmd_check(as_json=args.json, config_path=args.config)
    elif args.command == "ingest":
        try:
            cfg = load_config(args.config)
            path = cmd_ingest(args.url, cfg.resolve_path(cfg.paths.input_dir), section=args.section)
            if args.json:
                print(json.dumps({"ok": True, "path": str(path)}))
            else:
                print(f"Downloaded: {path}")
        except Exception as exc:  # noqa: BLE001
            if args.json:
                print(json.dumps({"ok": False, "error": str(exc)}))
            else:
                print(f"error: {exc}", file=sys.stderr)
            raise SystemExit(1) from exc
    elif args.command == "detect":
        cmd_detect(args)
    elif args.command == "run":
        cmd_run(args)
    elif args.command == "outputs":
        cmd_outputs(args)
    elif args.command == "clean":
        cmd_clean(args)
    elif args.command == "watch":
        cmd_watch(args)
    elif args.command == "ui":
        cmd_ui(args)
    elif args.command == "inspect-audio":
        cmd_inspect_audio(args)


if __name__ == "__main__":
    sys.exit(main())
