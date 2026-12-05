---
name: quik-clip
description: >-
  Turn 16:9 gaming streams, VOD URLs, or local OBS recordings into 9:16 vertical short-form clips,
  covers, post copy, FCPXML/EDL timelines, and Publish Kits (.kit.zip) using the packaged QuiK-Clip CLI,
  Local Studio Web UI, OBS watcher, or MCP server.
---

# QuiK-Clip — Packaged Pipeline & MCP Skill

Use **QuiK-Clip v3.0.0** (`uvx quik-clip-mcp` / `uv tool install quik-clip-mcp` — live on PyPI) — a 100% free, unlimited, local, open-source (MIT) alternative to Powder.gg, OpusClip, and Eklipse — to clip finished 16:9 videos, YouTube/Twitch VODs, or local OBS recordings into post-ready 9:16 vertical shorts with 60 Hz YOLOv11-ByteTrack PCHIP tracking, single-pass PNG-masked rounded dual-bezel facecam PiP (`--mode pip` / `--mode greenscreen`), HDR10/HLG->SDR BT.709 tonemapping, 9:16 platform safe zones (`--safe-zone universal|tiktok|shorts|reels|none`), audio-peak cosine `sendcmd` punch-in zooms (`--punch-zoom` / `--no-punch-zoom`, `1.0x -> 1.14x`), 5 kinetic word-synced `.ass` caption presets (active-word bounce + power-word accent), 2-pass linear `-14 LUFS` loudnorm + `alimiter` DMCA-safe ducked background audio, probed FCPXML 1.10 / clip-relative CMX 3600 EDL timelines, and live FFmpeg HW encoder probing (`encoder: "auto"`, `device: "auto"` — NVENC, VideoToolbox, AMF, QSV, VAAPI, CPU `libx264`/`int8` fallback).

> **Companion Specialist Agent:** see [`agents/clippy.md`](../../agents/clippy.md) for the Clippy specialist workflow, framing/audio guardrails, and delivery checks.

## MCP Workflow

1. Call `get_version()` and `check_health()` to confirm version, live FFmpeg HW encoder probe, GPU/Whisper device, and model cache readiness.
2. Call `list_styles()` to inspect the 5 vertical layout modes (`pip`/`greenscreen`, `track`, `split`, `blur`, `dual`), 5 caption presets (`wordpop`, `hormozi`, `mrbeast`, `minimal`, `neon`), and 6 DMCA-safe BG presets (`chill_ukulele`, `cozy_lofi`, `ambient_brown`, `ambient_rain`, `comedy_gaming`, `dreamy_ambient`).
3. For local OBS folders, call `list_recordings(directory?, limit=20, since_hours?)` (local `stdio` only).
4. Preview candidates with `detect_highlights(source)` — includes voice-triggered `"Clip It!"` bookmarks (`"clip that"` / `"clip it"` / `"save that"` auto-anchor `[t-24s, t+3.5s]` at top priority), emote-weighted bot-filtered chat spikes (hype emotes weighted 2.5–3×, bots/`!commands` ignored), and a 0–100 **Virality Score** breakdown (`energy`, `hook`, `chat`, `voice_bookmark`) — OR queue rendering directly via `submit_clip_job(source, mode=..., max_clips=..., export_kits=true)`. Optionally set `QUIK_CLIP_LLM_BASE_URL` + `QUIK_CLIP_LLM_MODEL` (Ollama, OpenAI, DeepSeek, or Gemini) for hybrid LLM + voice-bookmark backfill story-arc selection and hooks.
5. Poll `get_job_status(job_id)` every `poll_after_sec` seconds, reporting `stage`, `progress`, and `eta_sec` until terminal (`completed`, `partial`, `failed`, `cancelled`, `interrupted`). Call `cancel_job(job_id)` to abort safely while keeping finished clips.
6. Deliver each clip's `clip`, `cover`, `kit_path` (bundles `.cover.jpg`, `.post.txt`, probed `.fcpxml`, clip-relative `.edl`, and `.kit.zip`, or authenticated `/downloads/` URLs including `.fcpxml`/`.post.txt` on remote HTTP), plus one combined description + hashtags block (3–4 hashtags max).

## CLI Quick Reference

```bash
# Zero-clone MCP server (live on PyPI) or global install
uvx quik-clip-mcp
uv tool install quik-clip-mcp

# Check environment & HW encoders (machine-readable JSON)
quik-clip check --json

# Launch offline Local Studio Web UI (http://127.0.0.1:8765)
quik-clip ui

# Auto-clip OBS Replay Buffer saves in the background
quik-clip watch ~/Videos/Replays --mode pip --safe-zone universal --punch-zoom --export-kits

# Preview ranked highlight windows + Virality Score (0–100) breakdown (voice bookmarks, emote-weighted chat, optional QUIK_CLIP_LLM_*)
quik-clip detect /abs/path/vod.mp4 --top 5 --json

# Render vertical clips with safe zones, punch-in zooms, kinetic captions + Publish Kits (FCPXML 1.10 + CMX 3600 EDL)
quik-clip run /abs/path/vod.mp4 \
  --mode pip \
  --safe-zone universal \
  --punch-zoom \
  --caption-style hormozi \
  --bg-preset cozy_lofi \
  --export-kits \
  --json

# Export Publish Kits for a completed job or output folder
quik-clip outputs [JOB_ID] --export-kits --json

# Preview or prune stale scratch cache (preserves SQLite job DB and watcher state)
quik-clip clean --max-age-days 7 --dry-run

# Run MCP server (stdio default, or Streamable HTTP with QUIK_CLIP_API_KEYS_JSON)
quik-clip mcp
quik-clip mcp --transport streamable-http --host 0.0.0.0 --port 8000 --stateless
```

## Clippy QA & Delivery Checklist

Before delivering finished clips (see [`agents/clippy.md`](../../agents/clippy.md)):
- **Geometry & BT.709 color**: confirm `1080x1920`, `SAR 1:1` vertical output with BT.709 color signaling (`bt709` primaries/transfer/matrix, no HDR10/HLG washout) and no accidental stretch or facecam panning.
- **Safe-zone clearance**: verify hooks, kinetic `.ass` captions, and single-pass PNG-masked rounded dual-bezel facecam PiP stay clear of platform UI dead zones (`--safe-zone universal` or target platform).
- **Encoder & audio**: confirm clean live-probed HW encoding (`h264_nvenc` / `h264_videotoolbox` / `h264_amf` / `h264_qsv` / `h264_vaapi`, or clean `libx264` fallback) and 2-pass linear `-14 LUFS` loudnorm + `alimiter` (`48 kHz` stereo AAC) DMCA-safe audio (`CATALOG.json` track or `anoisesrc` fallback).
- **Publish Kits**: confirm `.cover.jpg`, `.post.txt`, valid probed FCPXML 1.10 (`.fcpxml`), clip-relative CMX 3600 EDL (`.edl`, `00:00:00:00 -> dur`), and `.kit.zip` are present and non-empty when `--export-kits` / `export_kits=true`.
- **Post copy**: deliver **one combined post description + hashtags block (3–4 hashtags max)** per clip alongside clip and Publish Kit paths/URLs.
