"""Automated 30-second vertical clipping pipeline CLI."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from .config import DEFAULT_ROOT_DIR, apply_overrides, load_config
from .pipeline import check_environment, run_pipeline

ROOT_DIR = DEFAULT_ROOT_DIR


def cmd_ingest(url: str, input_dir: Path, section: str = "") -> Path:
    input_dir.mkdir(parents=True, exist_ok=True)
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
    if "twitch.tv/videos/" in url and shutil.which("TwitchDownloaderCLI"):
        vod_id = url.rstrip("/").split("/")[-1].split("?")[0]
        chat_out = mp4.with_suffix(".chat.json")
        if vod_id.isdigit() and not chat_out.exists():
            subprocess.run(
                ["TwitchDownloaderCLI", "chatdownload", "--id", vod_id, "-o", str(chat_out)],
                check=False,
            )
    return mp4


def cmd_check() -> None:
    res = check_environment()
    if "error" in res:
        print(f"error: {res['error']}", file=sys.stderr)
        raise SystemExit(1)
    print(f"torch={res['torch']} cuda={res['cuda']}")
    if res.get("gpu"):
        print(f"gpu={res['gpu']}")
    print(f"ctranslate2_cuda_devices={res['ctranslate2_cuda_devices']}")
    print(f"scenedetect={res['scenedetect']}")
    print(f"ultralytics={res['ultralytics']}")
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
    if getattr(args, "fps", None) is not None:
        overrides.setdefault("render", {})["fps"] = int(args.fps)
    return overrides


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
    )
    if "error" in res:
        print(f"error: {res['error']}", file=sys.stderr)
        raise SystemExit(1)
    for item in res.get("clips", []):
        print(f"[ok] {item['clip']} ({item['start']:.2f}s -> {item['end']:.2f}s, score={item['score']}, cam={item['cam_box']})")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="dropzone-clipper", description="Dropzone automated vertical clip pipeline")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("check", help="Verify GPU, FFmpeg NVENC, and installed tools")

    p_ing = sub.add_parser("ingest", help="Download VOD + heatmap via yt-dlp into input/")
    p_ing.add_argument("url", help="YouTube/Twitch/Kick URL")
    p_ing.add_argument("--section", default="", help="Optional yt-dlp --download-sections range (e.g. '*815-850')")

    p_run = sub.add_parser("run", help="Run clipping pipeline on a local video or URL")
    p_run.add_argument("source", help="Local video path or URL")
    p_run.add_argument("--config", default=None, help="Optional path to config.json")
    p_run.add_argument("--section", default="", help="Optional yt-dlp --download-sections range (e.g. '*815-850')")
    p_run.add_argument("--mode", choices=["blur", "track", "split", "greenscreen", "dual"], default=None)
    p_run.add_argument("--cam-box", default="", help="Webcam crop x,y,w,h for split/greenscreen mode")
    p_run.add_argument("--len", type=float, default=None, help="Target clip length in seconds")
    p_run.add_argument("--top", type=int, default=None, help="Max clips to render")
    p_run.add_argument("--fps", type=int, default=None, help="Output constant frame rate")
    p_run.add_argument("--whisper", default=None, help="faster-whisper model size")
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
    p_run.add_argument("--work-dir", default=None)
    p_run.add_argument("--output-dir", default=None)
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    if args.command == "check":
        cmd_check()
    elif args.command == "ingest":
        cfg = load_config()
        path = cmd_ingest(args.url, cfg.resolve_path(cfg.paths.input_dir), section=args.section)
        print(f"Downloaded: {path}")
    elif args.command == "run":
        cmd_run(args)


if __name__ == "__main__":
    sys.exit(main())
