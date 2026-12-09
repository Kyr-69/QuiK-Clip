---
name: quik-clip
description: >-
  Turn 16:9 gaming streams, Twitch/YouTube VOD URLs, or local OBS recordings into 9:16 vertical
  short-form clips, covers, post copy, FCPXML 1.10 / CMX 3600 EDL timelines, and Publish Kits
  (.kit.zip) using the packaged QuiK-Clip v3.3.0 CLI, Local Studio Web UI, OBS watcher, or
  quik-clip-mcp MCP server.
---

# QuiK-Clip v3.3.0 — Packaged Pipeline & MCP Skill

Use **QuiK-Clip v3.3.0** (`uvx quik-clip-mcp` / `uv tool install quik-clip-mcp` — MIT, live on PyPI) — a 100% free, unlimited, local, open-source alternative to Powder.gg, OpusClip, and Eklipse — to turn finished 16:9 videos, Twitch/YouTube VODs, or local OBS recordings into post-ready `1080x1920` (`SAR 1:1`, BT.709, `-14 LUFS`) vertical shorts with Publish Kits.

> **Companion Specialist Agent:** see [`agents/clippy.md`](../../agents/clippy.md) for the Clippy specialist workflow, framing/audio guardrails, and delivery checks.

---

## 1. Configuration, Storage & Environment

- **Entrypoints**: packaged `uvx quik-clip-mcp` / `quik-clip <cmd> ...`, or from a source checkout `uv run quik-clip <cmd> ...` / `uv run python clip.py <cmd> ...`.
- **Config (`config.json` / `config.example.json`)**: **9 typed sections** in `config.py`: `detection`, `asr`, `captions`, `reframe`, `bg_music`, `render`, `queue`, `paths`, `server`.
  - Key defaults: `max_clips=0` (unlimited `>= 45.0` virality, `highlight_top_k=5`), `clip_len_sec=30.0` (`[18, 55]`), `asr.model="large-v3-turbo"` (`device="auto"`, `compute_type="int8_float16"`, use `--whisper small` for fast local runs), `captions.preset="wordpop"`, `safe_zone="universal"`, `credit_enabled=true`, `export_srt=true`, `reframe.default_mode="split"` (auto-falls back to `blur` when no confident stationary corner facecam is detected), `punch_zoom=true` (`1.14x`), `bg_music.preset="chill_ukulele"`, `render` `1080x1920@30fps`, `encoder="auto"` (live-probed HW: NVENC -> VideoToolbox -> AMF -> QSV -> VAAPI -> `libx264`), `cq=25`, 2-pass linear `-14 LUFS` loudnorm + `alimiter=0.95`.
- **Relocatable Paths & Environment (`QUIK_CLIP_*`)**:
  - `QUIK_CLIP_HOME` (writable root for `config.json`, `work/`, `output/`, SQLite DB), `QUIK_CLIP_CONFIG` (explicit config JSON path), `QUIK_CLIP_CACHE` (persistent auto-downloaded YOLO models `yolo11n.pt`, `yolo11n-seg.pt`, `yolo11n-pose.pt` & extracted assets).
  - `QUIK_CLIP_TWITCH_CLI` (explicit `TwitchDownloaderCLI` binary path if not on `PATH`), `QUIK_CLIP_TWITCH_TIMEOUT` (default `600` seconds).
  - `QUIK_CLIP_LLM_BASE_URL` + `QUIK_CLIP_LLM_MODEL` (+ optional `QUIK_CLIP_LLM_API_KEY`) — enables optional OpenAI-compatible LLM (Ollama, OpenAI, DeepSeek, Gemini) story-arc selection, hook polish, and `--proofread-captions`.
  - `QUIK_CLIP_API_KEYS_JSON` (plus `QUIK_CLIP_TRANSPORT`, `QUIK_CLIP_HOST`, `QUIK_CLIP_PORT`, `QUIK_CLIP_MCP_PATH`, `QUIK_CLIP_PUBLIC_BASE_URL`) — remote Streamable HTTP MCP auth and serving.
- **State & Assets**: `assets/music/CATALOG.json` (vetted DMCA-safe mood directories + FFmpeg `anoisesrc` ambient fallback), `work/` (scratch + persistent SQLite WAL job DB `work/dropzone_jobs.db` & `work/watcher_state_<hash>.json` preserved by `quik-clip clean`), `output/` (rendered clips & Publish Kits).

---

## 2. Module Architecture (`src/dropzone_clipper/`)

- `clip.py` *(repo root)* — Thin wrapper dispatching to `dropzone_clipper:main`.
- `__init__.py` — CLI parser & subcommands (`check`, `ingest`, `detect`, `run`, `outputs`, `clean`, `watch`, `ui`, `inspect-audio`, `mcp`); `None`-default override mapping (`build_cli_overrides`).
- `config.py` — Frozen 9-section `Config` dataclasses, JSON loader, deep-merge `apply_overrides`, BG preset & API-key parsers.
- `paths.py` — Relocatable `QUIK_CLIP_HOME` / `QUIK_CLIP_CACHE`, persistent YOLO model resolution, bundled fonts/catalog, HyperFrames binary lookup.
- `hw.py` — Live 1-frame FFmpeg HW encoder probe (`h264_nvenc -> h264_videotoolbox -> h264_amf -> h264_qsv -> h264_vaapi -> libx264`) and PyTorch/CTranslate2 device detection.
- `resume.py` — `<slug>.pipeline_stamp.json` stage-artifact caching and fingerprint invalidation (`--fresh`).
- `signals.py` — `ffprobe`, `yt-dlp` metadata/heatmap probes, `TwitchDownloaderCLI` `.chat.json` + `.live_chat.json` ingest, 16 kHz WAV RMS, Silero VAD, PySceneDetect, `faster-whisper` + metadata/chat/OCR hotword glossary.
- `selector.py` — Sliding-window highlight scoring, adaptive `burst_z` chat spikes + `_snap_chat_reaction_window`, YouTube heatmap peaks, `"Clip It!"` voice bookmarks, 0–100 Virality Score + Top-5 highlighting, optional LLM arcs, sentence/cut snapping.
- `reframe.py` — Vertical layout builders (`split` default & `blur` primary fallback as the 2 main modes, plus `pip`/`greenscreen`, `track`, explicit `dual`, and experimental `dynamic`), tighter stationary corner facecam gating (falling back to `blur` across `split`, `pip`/`greenscreen`, and `dynamic`), 60 Hz YOLOv11-ByteTrack PCHIP camera with opening look-ahead consensus & velocity-matched lead-in, static logo protection, single-pass PNG-masked dual-bezel PiP, cosine `sendcmd` punch-in zooms.
- `clip_polish.py` — `.srt` subtitle export, `--proofread-captions` low-confidence LLM repair (`prob < 0.75`), `--trim-silence` dead-air jump-cutting with synchronized timestamp remapping.
- `sfx.py` — Procedural DMCA-safe FFmpeg `aevalsrc`/`anoisesrc` stingers (`subtle`, `punchy`, `none`; max 5 triggers, `>= 1.2s` spacing).
- `render.py` — 5 kinetic `.ass` caption presets, 5 safe-zone profiles, top-left persistent Streamer Credit Badge (ASS `\p1` vector logos), HDR10/HLG->SDR BT.709 tonemapping, sidechain-ducked BG audio + 2-pass linear `-14 LUFS` loudnorm + `alimiter`, HW/CPU encoding, `.meta.json`.
- `publish_kit.py` — Cover frame (`.cover.jpg`), configurable post copy (`.post.txt`: hook/title, `render.post_description`, `render.post_extra_lines`, streamer/music credits, and `render.default_hashtags` capped by `render.max_hashtags` with `{hook}`/`{credit}`/`{platform}`/`{handle}` placeholders), `.srt`, probed FCPXML 1.10 (`.fcpxml`), clip-relative CMX 3600 EDL (`.edl`), `.kit.zip`.
- `audio_decode.py` — `inspect_audio` QA: `ffprobe` specs, EBU R128 LUFS/true-peak/clipping, Silero VAD speech/silence map, low-confidence ASR words, optional 16 kHz listen MP3.
- `pipeline.py` — Stdout-clean orchestration, zero-download Twitch `--chat-only` & YouTube heatmap fast-paths, `--workers 1..4` parallel rendering, progress/cancel hooks.
- `queue.py` — SQLite WAL `JobQueue`, bounded `1..2` worker pool, ETA/progress polling, subprocess cancellation, orphan recovery.
- `watcher.py` — OBS Replay Buffer folder auto-clipper with settle checks, exponential backoff (3x), hashed seen-file state.
- `ui_server.py` — Offline dark NLE Local Studio Web UI (`127.0.0.1:8765`, CSRF-protected) with drag `--cam-box`, Safe-Zone overlay, Top-5 gold cards, per-clip Tweak & Re-Render, inline Audio QA.
- `mcp_server.py` — FastMCP server (`stdio` / `streamable-http` / `sse`), 12 tools, 4 resources, 3 prompts, constant-time Bearer auth + per-`user_id` isolation, `/health` & `/downloads/{filename}`.
- `hyperframes/` — Optional GSAP animated hook banner + watermark (`--overlay hyperframes`).
- `web/` — React 19 + Vite 6 + Tailwind CSS v4 showcase site (streams HQ clips from GitHub Release `showcase-clips`).

---

## 3. Styles, Captions, Safe Zones & Audio Presets

### 2 Main Clip Styles (`split` & `blur`) + Optional `pip`, `track`, `dual`, `dynamic`

| Style | Mode Flag / ID | Layout | Best For |
| --- | --- | --- | --- |
| **Smart Split** *(default · main)* | `--mode split` *(explicit `--mode dual` forces 50/50)* | Stacks confident stationary corner facecam top (35%) + tracked gameplay bottom (65%), and auto-falls back to `blur` when no confident corner cam is detected (tighter facecam gating increases `blur`'s fallback rate). Pass `--mode dual` explicitly to force a 50/50 side-by-side dual-cam vertical stack | Gaming streams, reaction VODs, horror games, commentary (explicit `dual` for podcasts, interviews, co-op streams) |
| **Cinema Blur** *(main · primary fallback)* | `--mode blur` | Full 16:9 frame centered sharp over a darkened blurred 9:16 backdrop (zero crop). Best and first automatic fallback for `split`, `pip`/`greenscreen`, and `dynamic` when no confident stationary corner facecam is detected | Wide full-HUD moments, esports plays, non-facecam clips, slides, cinematic clips where cropping loses context |
| **Facecam PiP** | `--mode pip` / `--mode greenscreen` | Single-pass PNG-masked rounded dual-bezel facecam PiP over 60 Hz YOLOv11-tracked vertical gameplay (auto-falls back to `blur` if no confident stationary corner facecam is found) | Gameplay + corner facecam streams when you prefer a floating PiP overlay over split stack |
| **Auto-Follow** | `--mode track` | 60 Hz YOLOv11n + ByteTrack PCHIP smooth virtual camera with deadzone, challenger hysteresis, and hard-cut resets | IRL VODs, vlogs, tutorials, or when the person is the main entertainment (stunts, walking, reactions) |
| **Dynamic Cut** *(experimental)* | `--mode dynamic` | Single-pass PiP <-> fullscreen facecam switching on reaction/stunt spikes or manual `--layout-cuts '0:pip,11.5:fullscreen,16.5:pip'` (auto-falls back to `blur` if no confident stationary corner facecam is found; `layout_segments` persisted in `.meta.json`) | High-energy reaction spikes, chair jumps, stunts |

### Caption, Safe-Zone & BG Audio Presets

- **5 Kinetic `.ass` Caption Presets (`--caption-style`)**: `wordpop` *(default, yellow pop)*, `hormozi` *(bold neon green)*, `mrbeast` *(oversized 2-word gold)*, `minimal` *(clean mixed-case)*, `neon` *(magenta/cyan)* — bundled `Fira Sans`, active-word bounce + power-word accent.
- **5 Safe-Zone Profiles (`--safe-zone`)**: `universal` *(recommended cross-post)*, `tiktok`, `shorts`, `reels`, `none`.
- **6 DMCA-Safe BG Presets (`--bg-preset`)**: `chill_ukulele` *(default)*, `cozy_lofi`, `ambient_brown`, `ambient_rain`, `comedy_gaming`, `dreamy_ambient` (pass `--no-bg-music` to disable tracks + ambient fallback).

---

## 4. Key v3.3.0 & v3.2.0 Capabilities

- **Twitch Zero-Download `--chat-only` Fast-Path & Adaptive Chat Virality**: `TwitchDownloaderCLI` fetches/caches `.chat.json` without downloading multi-GB VODs; computes rolling + global MAD `burst_z`, emote/bits/`clip_calls` weighting (2.5–3x), bot/command & spam decay, outro suppression, and reaction-curve onset/tail snapping (`_snap_chat_reaction_window`). Prefer Twitch VODs over YouTube when both exist.
- **YouTube Heatmap Fast-Path**: `probe_url_metadata()` reads Most-Replayed heatmaps and automatically activates zero-OOM heatmap peak slicing on long YouTube VODs (`>1h` without live chat, or `>2h` with a heatmap).
- **Voice `"Clip It!"` Bookmarks & Unlimited Top-5 Virality**: saying *"clip that"* / *"clip it"* / *"save that"* auto-anchors `[t-24s, t+3.5s]` at top priority (`>= 90` virality). Default `max_clips=0` surfaces all viral clips `>= 45.0` with a 0–100 `score_breakdown` (`virality`, `energy`, `hook`, `chat`, `voice_bookmark`, optional `heatmap`) and auto-highlights the **Top 5** (`highlight_top_k=5` -> `highlighted`, `virality_rank`, `badge`, `highlighted_clips`).
- **Frame-0 Motion Tracking, Logo Protection & Punch Zoom**: offline opening look-ahead consensus (`_resolve_scene_track_targets`) + velocity-matched lead-in eliminates opening camera snap; `logo_protect` (`--logo-box` / `--no-logo-protect`) prevents slicing static corner logos; `--punch-zoom` / `--no-punch-zoom` applies audio-peak cosine `sendcmd` `1.0x -> 1.14x` zoom pulses.
- **In-Clip Streamer Credit Pill**: persistent top-left safe-zone pill with ASS `\p1` vector platform logos (YouTube, Twitch, Kick), auto-resolved from VOD/chat metadata or set via `--credit 'Name' --credit-platform auto|youtube|twitch|kick|none` (`--no-credit` to hide); persisted to `.meta.json` and `Credit: <name> (<Platform>)` in `.post.txt`.
- **v3.2.0 Clip Polish, Speed & Mastering**: `--trim-silence` (dead-air jump-cutting + synchronized caption timestamp remap), `.srt` export (default on; `--no-srt`), `--proofread-captions` (LLM repair of low-confidence ASR words), procedural DMCA-safe `--sfx --sfx-preset subtle|punchy`, `--workers 1..4` parallel rendering, auto HDR10/HLG -> SDR BT.709 tonemapping, 2-pass linear `-14 LUFS` loudnorm + `alimiter` (`48 kHz` stereo AAC).
- **Local Studio UI, OBS Watcher & Publish Kits**:
  - `quik-clip ui` -> `http://127.0.0.1:8765` (drag `--cam-box`, Safe-Zone overlay, Top-5 gold cards, per-clip Tweak & Re-Render, inline Audio QA).
  - `quik-clip watch <folder>` -> auto-clips settled OBS Replay Buffer saves + Publish Kits.
  - `--export-kits` -> `.cover.jpg`, `.post.txt`, `.srt`, probed FCPXML 1.10 (`.fcpxml`), clip-relative CMX 3600 EDL (`.edl`), `.kit.zip`.
- **12 FastMCP Tools (`quik-clip-mcp`)**: `get_version`, `check_health`, `get_config`, `list_styles`, `list_recordings` *(stdio)*, `detect_highlights`, `submit_clip_job`, `get_job_status`, `cancel_job`, `list_jobs`, `render_segment`, `inspect_audio` *(stdio)*.

---

## 5. MCP Workflow (`quik-clip-mcp`)

> **VOD -> AI Clips Workflow (Twitch First, YouTube Supported):**
> - **Never download a full multi-GB VOD up front.** Pass the VOD URL directly to `detect_highlights(source)` first, then render via `submit_clip_job(source, mode="split", export_kits=true)` (or `render_segment(...)` for approved windows; `split` auto-falls back to `blur` when no confident corner facecam is found) — QuiK-Clip automatically slices only the winning 1080p60 sections (`yt-dlp --download-sections --force-keyframes-at-cuts`).
> - **Twitch VODs (Recommended):** `https://www.twitch.tv/videos/<vod_id>` — `ingest_audio_and_chat()` auto-fetches timestamped `.chat.json` via `TwitchDownloaderCLI` for emote-weighted, bot-filtered adaptive `burst_z` chat scoring alongside Silero VAD audio energy, Whisper transcripts, and `"Clip It!"` voice bookmarks.
> - **YouTube VODs (Supported):** `https://www.youtube.com/watch?v=<id>` — `probe_url_metadata()` reads Most-Replayed heatmaps and activates the zero-OOM heatmap fast-path on long VODs, falling back to lightweight audio + `live_chat`/subs ingest. Prefer Twitch VODs when both exist because YouTube VODs often lack downloadable live chat replay.

1. Call `get_version()` and `check_health()` to confirm version, live FFmpeg HW encoder probe, GPU/Whisper device, and model cache readiness.
2. Call `list_styles()` (and `get_config()` if needed) to inspect available layout modes, caption presets, safe-zone profiles, and DMCA-safe BG presets.
3. For local OBS folders, call `list_recordings(directory?, limit=20, since_hours?)` *(local `stdio` only)*.
4. Preview candidates with `detect_highlights(source)` (`max_clips=0`, `min_virality_score=45.0` by default; pass `max_clips > 0` only to cap output), or queue rendering directly via `submit_clip_job(source, mode="split", safe_zone="universal", punch_zoom=true, export_kits=true)`.
5. Poll `get_job_status(job_id)` every `poll_after_sec` seconds, reporting `stage`, `progress`, and `eta_sec` until terminal (`completed`, `partial`, `failed`, `cancelled`, `interrupted`). Call `cancel_job(job_id)` to abort safely while keeping finished clips.
6. Optionally run `inspect_audio(source, start?, duration?, transcribe?, low_conf_threshold?)` *(local `stdio` only)* to verify rendered clip loudness (`lufs`, `true_peak_db`), Silero VAD speech coverage, and `low_confidence_words` before delivery.
7. Deliver each clip's `clip`, `cover`, `kit_path` (bundles `.cover.jpg`, `.post.txt`, `.srt`, probed `.fcpxml`, clip-relative `.edl`, and `.kit.zip`, or authenticated `/downloads/` URLs on remote HTTP), plus its combined post copy block (**hook/title, post description, extra lines, streamer credit, music credit, and hashtags**).

### Configurable Post Copy (`.post.txt` & Delivery Copy)
`.post.txt` renders in order: **hook/title** -> `render.post_description` -> each line in `render.post_extra_lines` (CTAs, channel links, socials, sponsors, timestamps, etc.) -> `Credit: <name> (<Platform>)` -> `music_credit` -> hashtags (`render.default_hashtags`, capped by `render.max_hashtags`, default `4`). Templates support safe `{hook}`, `{credit}`, `{platform}`, and `{handle}` placeholders (unknown braces stay literal). Configure permanently in `config.json` (`render.*`) or per-call via MCP `overrides`:
```json
{
  "render": {
    "post_description": "Best moment from {credit} live on {platform}!",
    "post_extra_lines": ["Follow {handle} for daily clips", "Full VOD on {platform}"],
    "default_hashtags": ["#shorts", "#gaming", "#clips"],
    "max_hashtags": 4
  }
}
```

---

## 6. CLI Quick Reference

```bash
# Zero-clone MCP server (live on PyPI) or global install
uvx quik-clip-mcp
uv tool install quik-clip-mcp

# Check environment & live-probed HW encoders (machine-readable JSON)
quik-clip check --json

# Fast Twitch chat-only highlight preview or render (zero full-VOD download)
quik-clip detect "https://www.twitch.tv/videos/<vod_id>" --chat-only --json
quik-clip run "https://www.twitch.tv/videos/<vod_id>" \
  --chat-only --mode split --safe-zone universal --punch-zoom \
  --caption-style wordpop --bg-preset cozy_lofi --whisper small \
  --credit "StreamerName" --credit-platform twitch --workers 2 --export-kits --json

# Preview ranked highlight windows + Virality Score (0–100) breakdown (--top 0 default = unlimited >= 45.0, Top 5 highlighted)
quik-clip detect /abs/path/vod.mp4 --top 0 --json
quik-clip detect /abs/path/vod.mp4 --top 5 --json

# Render local file with polish flags (--trim-silence, --sfx, --proofread-captions, --credit/--no-credit, --workers 1..4)
quik-clip run /abs/path/vod.mp4 \
  --mode split --safe-zone universal --punch-zoom \
  --trim-silence --sfx --sfx-preset subtle \
  --caption-style hormozi --bg-preset cozy_lofi \
  --whisper small --export-kits --json

# Experimental mid-clip style switching (auto reaction/stunt cuts, or manual timestamps via --layout-cuts)
quik-clip run /abs/path/vod.mp4 --mode dynamic --layout-cuts '0:pip,11.5:fullscreen,16.5:pip' --export-kits --json

# Launch offline Local Studio Web UI (http://127.0.0.1:8765) or auto-clip OBS Replay Buffer saves
quik-clip ui --open
quik-clip watch ~/Videos/Replays --mode split --safe-zone universal --punch-zoom --export-kits

# Export Publish Kits for a completed job or output folder
quik-clip outputs [JOB_ID] --export-kits --json

# Audio QA: stream specs, LUFS/true-peak loudness, Silero VAD map, low-confidence ASR words
quik-clip inspect-audio /abs/path/clip.mp4 --extract-mp3 qa_listen.mp3 --json

# Preview or prune stale scratch cache (preserves SQLite job DB and watcher state)
quik-clip clean --max-age-days 7 --dry-run

# Run MCP server (stdio default, or Streamable HTTP with QUIK_CLIP_API_KEYS_JSON)
quik-clip mcp
quik-clip mcp --transport streamable-http --host 0.0.0.0 --port 8000 --stateless
```

---

## 7. Operational Guardrails & Clippy QA Checklist

### Manual Long-VOD Slicing & ASR Tips (Outside Auto Fast-Path)
- Always pass **`-4`** (avoid IPv6 stalls) and **`%(ext)s`** in `-o` (never hardcode `.mp4` with `--download-sections` or muxing leaves `.part` files):
  ```bash
  yt-dlp -4 -f '299+140/bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/best' \
    --merge-output-format mp4 --download-sections "*<start>-<end>" --force-keyframes-at-cuts \
    -o 'work/<slice>.%(ext)s' "<url>"
  ```
- **Pre-trim dead-air lead-in** before clipping (`ffmpeg -y -v error -ss <off> -i work/<slice>.mp4 -t <dur> -c:v libx264 -preset fast -crf 18 -c:a aac work/<slice>_cut.mp4`) if early filler causes `--len` to miss the climax, or enable `--trim-silence`.
- Pass `.wav` (not `.mp4`) when invoking `faster-whisper` directly; use `--whisper small` for fast local runs without downloading larger models.

### Framing, Audio QA & Delivery Checklist
Before delivering finished clips (see [`agents/clippy.md`](../../agents/clippy.md)):
- **Never pan horizontally across stationary facecams**: lock corner cams via `--mode split` (default; auto-falls back to `blur`), `--mode pip`, or `--cam-box x,y,w,h` (pass `--mode dual` to force 50/50 dual-cam) and reserve fluid-head tracking (`--mode track`) for gameplay or full-frame IRL.
- **Geometry & BT.709 color**: confirm `1080x1920`, `SAR 1:1` vertical output with BT.709 color signaling (`bt709` primaries/transfer/matrix, no HDR10/HLG washout) and no accidental stretch.
- **Safe-zone clearance**: verify hooks, kinetic `.ass` captions, persistent top-left credit badge, and single-pass PNG-masked rounded dual-bezel facecam PiP stay clear of platform UI dead zones (`--safe-zone universal` or target platform).
- **Encoder & audio**: confirm clean live-probed HW encoding (`h264_nvenc` / `h264_videotoolbox` / `h264_amf` / `h264_qsv` / `h264_vaapi`, or clean `libx264` fallback), `-14 LUFS` (`±2.5`), `true_peak_db <= -0.5 dBTP`, zero clipping, and `48 kHz` stereo AAC DMCA-safe audio (`CATALOG.json` track or `anoisesrc` fallback).
- **Publish Kits**: confirm `.cover.jpg`, `.post.txt`, `.srt`, valid probed FCPXML 1.10 (`.fcpxml`), clip-relative CMX 3600 EDL (`.edl`, `00:00:00:00 -> dur`), and `.kit.zip` are present and non-empty when `--export-kits` / `export_kits=true`.
- **Post copy**: deliver **one combined post copy block** per clip alongside clip and Publish Kit paths/URLs — including **hook/title, post description (`render.post_description`), configurable extra lines (`render.post_extra_lines`), streamer `Credit:`, `music_credit`, and hashtags** (`render.default_hashtags`, capped by `render.max_hashtags`, default `4`; supports `{hook}`, `{credit}`, `{platform}`, `{handle}` placeholders).
- **Dev verification** *(when modifying repo code)*: `uv run pytest -q && uv run python clip.py check`.
