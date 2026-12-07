---
name: quik-clip
description: >-
  Turn 16:9 gaming streams, VOD URLs, or local OBS recordings into 9:16 vertical short-form clips,
  covers, post copy, FCPXML/EDL timelines, and Publish Kits (.kit.zip) using the packaged QuiK-Clip CLI,
  Local Studio Web UI, OBS watcher, or MCP server.
---

# QuiK-Clip — Packaged Pipeline & MCP Skill

Use **QuiK-Clip v3.3.0** (`uvx quik-clip-mcp` / `uv tool install quik-clip-mcp` — live on PyPI) — a 100% free, unlimited, local, open-source (MIT) alternative to Powder.gg, OpusClip, and Eklipse — to clip finished 16:9 videos, YouTube/Twitch VODs, or local OBS recordings into post-ready 9:16 vertical shorts with 60 Hz YOLOv11-ByteTrack PCHIP tracking (opening look-ahead consensus & velocity-matched lead-in), single-pass PNG-masked rounded dual-bezel facecam PiP (`--mode pip` / `--mode greenscreen`), HDR10/HLG->SDR BT.709 tonemapping, 9:16 platform safe zones (`--safe-zone universal|tiktok|shorts|reels|none`), audio-peak cosine `sendcmd` punch-in zooms (`--punch-zoom` / `--no-punch-zoom`, `1.0x -> 1.14x`), 5 kinetic word-synced `.ass` caption presets (active-word bounce + power-word accent), in-clip platform-badged streamer credit pills (`--credit` / `--credit-platform` / `--no-credit`), `.srt` subtitle export, TwitchDownloaderCLI adaptive chat-burst virality & zero-download `--chat-only` fast-path, optional `--trim-silence` jump-cutting, `--proofread-captions` LLM proofreading, procedural DMCA-safe `--sfx` stingers, `--workers 1..4` parallel rendering, 2-pass linear `-14 LUFS` loudnorm + `alimiter` DMCA-safe ducked background audio, probed FCPXML 1.10 / clip-relative CMX 3600 EDL timelines, Local Studio per-clip Tweak & Re-Render + inline Audio QA, and live FFmpeg HW encoder probing (`encoder: "auto"`, `device: "auto"` — NVENC, VideoToolbox, AMF, QSV, VAAPI, CPU `libx264`/`int8` fallback).

> **Companion Specialist Agent:** see [`agents/clippy.md`](../../agents/clippy.md) for the Clippy specialist workflow, framing/audio guardrails, and delivery checks.

## MCP Workflow

> **Suggested VOD → AI Clips Workflow (Twitch First, YouTube Supported):**
> - **Never download a full multi-GB VOD up front.** Pass the VOD URL directly to `detect_highlights(source)` first, then render via `submit_clip_job(source, mode="pip", export_kits=true)` (or `render_segment(...)` for specific approved windows) — QuiK-Clip automatically slices only the winning 1080p60 timestamp sections (`yt-dlp --download-sections --force-keyframes-at-cuts`).
> - **Twitch VODs (Recommended):** `https://www.twitch.tv/videos/<vod_id>` — `ingest_audio_and_chat()` auto-fetches timestamped `.chat.json` replay via `TwitchDownloaderCLI` for emote-weighted (2.5–3×), bot-filtered chat-spike scoring alongside Silero VAD audio energy, Whisper transcripts, and `"Clip It!"` voice bookmarks.
> - **YouTube VODs (Supported):** `https://www.youtube.com/watch?v=<id>` — `probe_url_metadata()` reads Most-Replayed heatmaps and automatically activates the **zero-OOM heatmap fast-path** on long VODs (`>1h` without live chat, or `>2h` with a heatmap), otherwise falling back to lightweight audio + `live_chat`/subs ingest. Prefer Twitch VODs when both exist because YouTube VODs often lack downloadable live chat replay.

1. Call `get_version()` and `check_health()` to confirm version, live FFmpeg HW encoder probe, GPU/Whisper device, and model cache readiness.
2. Call `list_styles()` to inspect the 4 core vertical layout modes (`pip`/`greenscreen`, `track`, `split` [auto corner-cam or 50/50 dual-cam fallback; alias `dual`], `blur`) plus experimental `dynamic`, 5 caption presets (`wordpop`, `hormozi`, `mrbeast`, `minimal`, `neon`), and 6 DMCA-safe BG presets (`chill_ukulele`, `cozy_lofi`, `ambient_brown`, `ambient_rain`, `comedy_gaming`, `dreamy_ambient`).
3. For local OBS folders, call `list_recordings(directory?, limit=20, since_hours?)` (local `stdio` only).
4. Preview candidates with `detect_highlights(source)` — **unlimited viral clip detection per VOD** by default (`max_clips=0`, `min_virality_score=45.0`; pass `max_clips > 0` / `--top N` only to cap output) — includes voice-triggered `"Clip It!"` bookmarks (`"clip that"` / `"clip it"` / `"save that"` auto-anchor `[t-24s, t+3.5s]` at top priority), emote-weighted bot-filtered chat spikes (hype emotes weighted 2.5–3×, bots/`!commands` ignored), and a 0–100 **Virality Score** breakdown (`energy`, `hook`, `chat`, `voice_bookmark`) that automatically highlights the **Top 5** clips (`highlight_top_k=5` → `highlighted`, `virality_rank`, `badge`, `highlighted_clips`) over all other detected viral clips — OR queue rendering directly via `submit_clip_job(source, mode=..., max_clips=..., export_kits=true)`. Optionally set `QUIK_CLIP_LLM_BASE_URL` + `QUIK_CLIP_LLM_MODEL` (Ollama, OpenAI, DeepSeek, or Gemini) for hybrid LLM + voice-bookmark backfill story-arc selection and hooks.
5. Poll `get_job_status(job_id)` every `poll_after_sec` seconds, reporting `stage`, `progress`, and `eta_sec` until terminal (`completed`, `partial`, `failed`, `cancelled`, `interrupted`). Call `cancel_job(job_id)` to abort safely while keeping finished clips.
6. Optionally run `inspect_audio(source, start?, duration?, transcribe?, low_conf_threshold?)` (local `stdio` only) to verify rendered clip loudness (`lufs`, `true_peak_db`), Silero VAD speech coverage, and `low_confidence_words` before delivery.
7. Deliver each clip's `clip`, `cover`, `kit_path` (bundles `.cover.jpg`, `.post.txt`, `.srt`, probed `.fcpxml`, clip-relative `.edl`, and `.kit.zip`, or authenticated `/downloads/` URLs including `.srt`/`.fcpxml`/`.post.txt` on remote HTTP), plus one combined description + hashtags block (3–4 hashtags max).

## 4 Clip Styles & When to Use Each

| Style | Mode Flag / ID | Layout | Best For |
| --- | --- | --- | --- |
| **Facecam PiP** *(default)* | `--mode pip` / `--mode greenscreen` | Rounded dual-bezel facecam PiP over 60 Hz YOLOv11-tracked vertical gameplay (auto-falls back to `track` if no stationary facecam found) | Gameplay + corner facecam streams, live reactions, commentary |
| **Auto-Follow** | `--mode track` | 60 Hz YOLOv11n + ByteTrack PCHIP smooth virtual camera with deadzone, challenger hysteresis, and hard-cut resets | IRL VODs, vlogs, tutorials, or when the facecam/person is the main entertainment (stunts, walking, reactions) |
| **Smart Split** | `--mode split` *(legacy alias `--mode dual`)* | Middle ground between `track` and `pip` — auto-selects corner facecam top + tracked gameplay bottom, or falls back cleanly to a 50/50 side-by-side dual-cam vertical stack when no corner cam is found (use `dual` to force 50/50 dual-cam) | Reaction gaming VODs, horror games, podcasts, interviews, co-op streams |
| **Cinema Blur** | `--mode blur` | Full 16:9 frame centered sharp over a darkened blurred 9:16 backdrop (zero crop) | IRL / wide full-HUD moments, esports plays, slides, cinematic clips where cropping loses context |

> **Experimental (`--mode dynamic` — Dynamic Cut):** starts in rounded facecam PiP, cuts to fullscreen facecam on reaction/stunt spikes (or manual `--layout-cuts '0:pip,11.5:fullscreen,16.5:pip'`), and cuts back to PiP (`layout_segments` persisted in `.meta.json`).

## CLI Quick Reference

```bash
# Zero-clone MCP server (live on PyPI) or global install
uvx quik-clip-mcp
uv tool install quik-clip-mcp

# Check environment & HW encoders (machine-readable JSON)
quik-clip check --json

# Launch offline Local Studio Web UI (http://127.0.0.1:8765 — drag cam-box, per-clip Tweak & Re-Render, inline Audio QA)
quik-clip ui

# Auto-clip OBS Replay Buffer saves in the background
quik-clip watch ~/Videos/Replays --mode pip --safe-zone universal --punch-zoom --export-kits

# Preview ranked highlight windows + Virality Score (0–100) breakdown (--top 0 default = unlimited viral clips above 45.0, Top 5 highlighted; use --top 5 to cap)
quik-clip detect /abs/path/vod.mp4 --top 0 --json
quik-clip detect /abs/path/vod.mp4 --top 5 --json

# Render vertical clips with safe zones, punch-in zooms, kinetic captions + Publish Kits (.srt + FCPXML 1.10 + CMX 3600 EDL)
# Optional polish, credit & speed flags: --trim-silence, --sfx --sfx-preset subtle|punchy, --proofread-captions, --credit 'Name' --credit-platform twitch, --no-credit, --workers 2
quik-clip run /abs/path/vod.mp4 \
  --mode pip \
  --safe-zone universal \
  --punch-zoom \
  --caption-style hormozi \
  --bg-preset cozy_lofi \
  --export-kits \
  --json

# Experimental mid-clip style switching (auto reaction/stunt cuts, or manual timestamps via --layout-cuts; recorded in layout_segments)
quik-clip run /abs/path/vod.mp4 --mode dynamic --layout-cuts '0:pip,11.5:fullscreen,16.5:pip' --export-kits --json

# Export Publish Kits for a completed job or output folder
quik-clip outputs [JOB_ID] --export-kits --json

# Decode audio stream specs, LUFS/true-peak loudness, Silero VAD map, and low-confidence ASR words (optional --extract-mp3 for listen QA)
quik-clip inspect-audio /abs/path/clip.mp4 --json
quik-clip inspect-audio /abs/path/clip.mp4 --extract-mp3 qa_listen.mp3 --json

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
- **Publish Kits**: confirm `.cover.jpg`, `.post.txt`, `.srt`, valid probed FCPXML 1.10 (`.fcpxml`), clip-relative CMX 3600 EDL (`.edl`, `00:00:00:00 -> dur`), and `.kit.zip` are present and non-empty when `--export-kits` / `export_kits=true`.
- **Post copy**: deliver **one combined post description + hashtags block (3–4 hashtags max)** per clip alongside clip and Publish Kit paths/URLs.
