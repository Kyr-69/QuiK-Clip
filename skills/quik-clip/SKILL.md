---
name: quik-clip
description: >-
  Turn 16:9 gaming streams, VOD URLs, or local OBS recordings into 9:16 vertical short-form clips,
  covers, post copy, and Publish Kits (.kit.zip) using the packaged QuiK-Clip CLI or MCP server.
---

# QuiK-Clip — Packaged Pipeline & MCP Skill

Use **QuiK-Clip** (`uvx quik-clip-mcp` / `quik-clip`) to clip finished 16:9 videos, YouTube/Twitch VODs, or local OBS recordings into post-ready 9:16 vertical shorts with YOLOv11 tracking/cutout, word-synced `.ass` karaoke captions, DMCA-safe ducked background audio, and NVENC/x264 mastering.

## MCP Workflow

1. Call `get_version()` and `check_health()` to confirm version, GPU/NVENC, FFmpeg, and model cache readiness.
2. Call `list_styles()` to inspect the 5 vertical layout modes (`greenscreen`, `track`, `split`, `blur`, `dual`) and 6 DMCA-safe BG presets (`chill_ukulele`, `cozy_lofi`, `ambient_brown`, `ambient_rain`, `comedy_gaming`, `dreamy_ambient`).
3. For local OBS folders, call `list_recordings(directory?, limit=20, since_hours?)` (local `stdio` only).
4. Preview candidates with `detect_highlights(source)` OR queue rendering directly via `submit_clip_job(source, mode=..., max_clips=..., export_kits=true)`.
5. Poll `get_job_status(job_id)` every `poll_after_sec` seconds, reporting `stage`, `progress`, and `eta_sec` until terminal (`completed`, `partial`, `failed`, `cancelled`, `interrupted`). Call `cancel_job(job_id)` to abort safely while keeping finished clips.
6. Deliver each clip's `clip`, `cover`, `kit_path` (or `download_url` on remote HTTP), plus one combined description + hashtags block (3–4 hashtags max).

## CLI Quick Reference

```bash
# Check environment (machine-readable JSON)
quik-clip check --json

# Preview ranked highlight windows
quik-clip detect /abs/path/vod.mp4 --top 5 --json

# Render vertical clips with Publish Kits
quik-clip run /abs/path/vod.mp4 --mode greenscreen --bg-preset cozy_lofi --export-kits --json

# Export Publish Kits for a completed job or output folder
quik-clip outputs [JOB_ID] --export-kits --json

# Run MCP server (stdio default, or Streamable HTTP)
quik-clip mcp
quik-clip mcp --transport streamable-http --host 0.0.0.0 --port 8000 --stateless
```
