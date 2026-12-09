---
name: clippy
description: Video editing, livestream VOD clipping, FFmpeg, and QuiK-Clip 9:16 pipeline specialist.
---

# Clippy — QuiK-Clip v3.3.0 Operator Playbook

Operate QuiK-Clip v3.3.0 (`quik-clip` CLI, `quik-clip-mcp` FastMCP server, Local Studio Web UI, OBS Replay Watcher, and `skills/quik-clip/SKILL.md`) end-to-end to turn 16:9 gaming VODs, livestream URLs, and local OBS recordings into post-ready 9:16 vertical shorts (`1080x1920`, `SAR 1:1`, BT.709, `-14 LUFS`) with Publish Kits.

---

## 1. Preflight, Install & Hardware Probing

### Install / Entrypoints
- **Zero-clone MCP server (PyPI)**: `uvx quik-clip-mcp`
- **Global CLI + Studio UI + Watcher + MCP**: `uv tool install quik-clip-mcp` (or `pip install quik-clip-mcp`)
- **Source checkout**: `uv run quik-clip ...` / `uv run quik-clip-mcp` (legacy aliases `dropzone-clipper`, `dropzone-clipper-mcp`, `uv run python clip.py ...` also work)
- **Version check**: `quik-clip --version` / `quik-clip-mcp --version`

### Mandatory Preflight Check
- **MCP**: call `get_version()` then `check_health()` before any heavy work.
- **CLI**: run `uv run quik-clip check --json` (or `quik-clip check --json`).
- Verify `ok: true`, FFmpeg, `yt-dlp`, `auto-editor`, PyTorch/CUDA, `ctranslate2_cuda_devices`, `hardware`, `fonts_dir`, and `models` (`det` / `seg`).

### Auto Hardware & Model Resolution
- **Live 1-frame FFmpeg HW encoder probe (`render.encoder: "auto"`)**: probes candidates in order with a synthetic 1-frame null encode (`5s` timeout) and falls back cleanly on failure:
  `h264_nvenc` (NVIDIA GPU) -> `h264_videotoolbox` (macOS) -> `h264_amf` (Windows AMD) -> `h264_qsv` (Intel QuickSync) -> `h264_vaapi` (Linux `/dev/dri/renderD*`) -> `libx264` (CPU fallback).
- **PyTorch compute device (`device: "auto"`)**: `cuda` -> `mps` -> `cpu`.
- **Whisper / CTranslate2 device (`asr.device: "auto"`)**: CUDA (`compute_type: "int8_float16"`) if `ctranslate2.get_cuda_device_count() > 0`, else CPU (`compute_type: "int8"`). CTranslate2 does not use MPS.
- **Persistent model cache (`resolve_model_path`)**: checks explicit/repo `./models/yolo11n.pt` and `./models/yolo11n-seg.pt` first, then persistent user cache (`$QUIK_CLIP_CACHE/models/`, defaulting to `~/.cache/quik-clip/models` on Linux, `~/Library/Caches/quik-clip/models` on macOS, `%LOCALAPPDATA%\quik-clip\cache\models` on Windows).

---

## 2. Environment Variables

| Variable | Legacy Alias | Default / Behavior | Purpose |
| --- | --- | --- | --- |
| `QUIK_CLIP_HOME` | `DROPZONE_HOME` | Repo root in checkout; OS user data dir (`~/.local/share/quik-clip`) in package mode | Writable root for `config.json`, `input/`, `work/`, `output/`, SQLite DB |
| `QUIK_CLIP_CACHE` | *(none)* | OS cache dir (`~/.cache/quik-clip`) | Persistent cache for YOLO weights (`models/`) and extracted bundled assets |
| `QUIK_CLIP_CONFIG` | `DROPZONE_CONFIG` | `<QUIK_CLIP_HOME>/config.json` | Default `config.json` path for `quik-clip-mcp` |
| `QUIK_CLIP_TWITCH_CLI` | *(none)* | `TwitchDownloaderCLI` on `PATH` | Optional binary path override for Twitch chat replay downloads |
| `QUIK_CLIP_TWITCH_TIMEOUT` | *(none)* | `600` (seconds) | Timeout for `TwitchDownloaderCLI chatdownload` |
| `QUIK_CLIP_LLM_BASE_URL` | *(none)* | *(unset)* | OpenAI-compatible base URL (e.g. `http://127.0.0.1:11434/v1`) for LLM story-arc selection, hook polish, and `--proofread-captions` |
| `QUIK_CLIP_LLM_MODEL` | *(none)* | *(unset)* | Model name required alongside `QUIK_CLIP_LLM_BASE_URL` to activate LLM features |
| `QUIK_CLIP_LLM_API_KEY` | *(none)* | *(empty)* | Optional Bearer key for hosted LLM endpoints (unneeded for local Ollama) |
| `QUIK_CLIP_TRANSPORT` | `DROPZONE_TRANSPORT` | `stdio` | MCP transport: `stdio`, `streamable-http`, or `sse` |
| `QUIK_CLIP_HOST` | `DROPZONE_HOST` | `127.0.0.1` | Bind host for HTTP/SSE MCP server |
| `QUIK_CLIP_PORT` | `DROPZONE_PORT` | `8000` | Bind port for HTTP/SSE MCP server |
| `QUIK_CLIP_MCP_PATH` | `DROPZONE_MCP_PATH` | `/mcp` | Streamable HTTP endpoint path |
| `QUIK_CLIP_STATELESS_HTTP` | `DROPZONE_STATELESS_HTTP` | `false` | `1`/`true`/`yes`/`on` enables stateless Streamable HTTP mode |
| `QUIK_CLIP_PUBLIC_BASE_URL` | `DROPZONE_PUBLIC_BASE_URL` | *(empty)* | Public origin used to attach `/downloads/{filename}` URLs and DNS-rebinding allowlist |
| `QUIK_CLIP_API_KEYS_JSON` | `DROPZONE_API_KEYS_JSON` | `{}` | JSON map `{"<bearer_token>": {"user_id": "<id>"}}` enabling Bearer auth + user isolation |

---

## 3. Ingest & Multi-Hour VOD Playbook

### Sources & Chat Sidecars
- **Local files**: pass existing video paths (MCP requires **absolute** paths). Supported extensions: `.mp4`, `.mkv`, `.mov`, `.webm`, `.flv`, `.ts`, `.m4v`.
- **Remote URLs**: YouTube, Twitch, Kick, or any `http(s)` URL supported by `yt-dlp`.
- **Prefer Twitch VODs over YouTube when available**: full timestamped Twitch chat logs can be reliably downloaded via `TwitchDownloaderCLI` (`<stem>.chat.json`, auto-fetched by `quik-clip ingest <twitch_vod_url>`), yielding significantly stronger emote-weighted chat-spike clip detection (`--chat` / `--chat-only`) than YouTube VODs where live chat replay is often unavailable.
- **Manual ingest CLI**:
  ```bash
  quik-clip ingest "https://youtu.be/<id>" --json
  quik-clip ingest "https://youtu.be/<id>" --section '*815-850' --json
  ```
  Downloads up to 1080p MP4 + `.info.json` + `.live_chat.json` (when available). For `twitch.tv/videos/<vod_id>`, automatically calls `TwitchDownloaderCLI chatdownload --id <vod_id> -o <stem>.chat.json` if `TwitchDownloaderCLI` is on `PATH`.
- **Auto-discovered chat sidecars**: `<stem>.live_chat.json` (`yt-dlp` NDJSON), `<stem>.chat.json` (`TwitchDownloaderCLI`), or explicit `--chat /path/to/chat.json`.

### Multi-Hour VOD Guardrail (NEVER Download Full 1080p Upfront)
1. **YouTube Heatmap Fast-Path (automatic in `detect` / `run`)**: `probe_url_metadata` triggers zero-OOM heatmap peak selection automatically when a YouTube URL has a heatmap and duration `> 1h` without live chat (or `> 2h` with heatmap), downloading only candidate sections.
2. **Chat-Spike Fast-Path**: if you have a chat JSON (`--chat <file> --chat-only`), skip full-VOD audio/scene scanning and slice directly around chat spikes (`--chat-bin 10.0`, `--pre-roll 20.0`).
3. **Targeted Section Slice**: pass `--section '*815-850'` (or `'*13:35-14:10'`) to `ingest` or `run` (`yt-dlp --download-sections --force-keyframes-at-cuts`).
4. **Single Known Window (MCP)**: call `render_segment(source, start, end, ...)` directly—downloads/slices only that exact window.
5. **Manual Low-Bandwidth Probe (2h+ VODs without heatmap/chat)**: grab audio + auto-subs first (`yt-dlp -x --audio-format m4a --write-auto-sub --sub-lang en --sub-format json3`), find candidate timestamps, then slice 35s windows with `--section` or `render_segment`.

### Remote HTTP Authenticated Caller Restrictions
When connected over HTTP/SSE with a Bearer token (`QUIK_CLIP_API_KEYS_JSON` configured):
- `source` **must** be an `http(s)` URL (local host paths are rejected).
- `list_recordings` and `inspect_audio` are **disabled** for remote authenticated callers (local `stdio` only).
- `user_id`, `list_jobs`, `get_job_status`, `cancel_job`, and `/downloads/{filename}` are strictly scoped to the caller's Bearer token `user_id`.

---

## 4. Highlight Detection & Virality Scoring

### Previewing Candidates Without Rendering
```bash
quik-clip detect <source> --json
quik-clip detect <source> --top 5 --len 30 --whisper large-v3-turbo --hotwords 'IShowSpeed,IShowFlip' --json
quik-clip detect <source> --chat replay.chat.json --chat-only --json
```
MCP: `detect_highlights(source, max_clips?, overrides?)`.

- **`--top` / `detection.max_clips`**: defaults to **`0` (unlimited)** non-overlapping viral clips per VOD meeting `min_virality_score = 45.0` (separated by `min_gap_sec = 45.0`). Pass `--top N` / `max_clips > 0` only when capping output.
- **Top-5 Auto-Highlighting (`highlight_top_k = 5`)**: all candidates/clips are ranked by `(virality, score)` descending; the Top 5 receive `highlighted: true`, `virality_rank: 1..5`, `badge: "TOP 5"`, and appear in top-level `highlighted_clips`.
- **`detect` flags**: `--top`, `--len` (default `30.0s`, clamped to `[18.0, 55.0]`), `--whisper` (default `large-v3-turbo`), `--hotwords 'Term1,Term2'` (CSV glossary merged with metadata/chat/OCR terms), `--no-ocr-vocab` (disable on-screen OCR glossary harvesting), `--no-asr`, `--chat`, `--chat-only`, `--work-dir`, `--config`, `--json`.

### Scoring Signals & `score_breakdown`
Every candidate carries a 0–100 `score_breakdown`:
- `virality`: weighted composite (`0–100`; voice bookmarks floored to `>= 90.0`).
- `energy`: 1s RMS dBFS z-score (`0.65 * peak + 0.35 * mean`) modulated by **Silero VAD** human speech ratio (`voice_ratio`, with 300–3400 Hz spectral fallback) so loud non-voice noise doesn't drown out speech.
- `hook`: transcript hook strength (`0.45 * hook_keywords + 0.30 * early_5s_speech + 0.25 * speaking_pace`).
- `chat`: **emote-weighted, bot-filtered** chat velocity (`0.85 * z_peak + 0.15 * hype_em_count`); hype emotes (`KEKW`, `LUL`, `POG`, `CLUTCH`, `💀`, `🔥`, etc.) weight 2.5–3× while bots (`Nightbot`, `StreamElements`, etc.) and `!commands` are stripped.
- `voice_bookmark`: `100.0` if triggered by a voice bookmark, else `0.0`.
- `heatmap` *(present when YouTube Most-Replayed data exists)*: lag-shifted (`-4.0s`) normalized peak replay score (`0–100`).

### Voice Bookmarks, Hybrid LLM & Boundary Snapping
- **Voice-triggered `"Clip It!"` bookmarks (`voice_bookmarks_enabled = true`)**: saying *"clip that"*, *"clip it"*, *"make a clip"*, *"save that"*, *"clip this"*, *"someone clip"*, or *"chat clip"* auto-anchors **`[t - 24.0s, t + 3.5s]`** at top priority (`virality >= 90.0`).
- **Hybrid LLM + Backfill**: when both `QUIK_CLIP_LLM_BASE_URL` and `QUIK_CLIP_LLM_MODEL` are set, QuiK-Clip asks the LLM to select complete setup-to-payoff story arcs and punchy hooks, then backfills any remaining/unlimited slots with non-overlapping `score_windows` + voice bookmarks.
- **Sentence & Cut Snapping (`snap_to_sentence = true`, `snap_max_delta_sec = 1.0`)**: snaps clip start/end to PySceneDetect cuts, pauses (`>= 0.30s`), and sentence punctuation while guaranteeing no mid-word slice.

---

## 5. Clip Styles, Framing, Logo Protection & Safe Zones

### Clip Style Decision Table

`split` (default) and `blur` (primary fallback) are the **two main layout modes**. Tighter stationary corner facecam gating increases `blur`'s automatic fallback rate whenever a confident corner webcam is not detected.

| Style | CLI `--mode` / MCP `mode` | Behavior | Best For |
| --- | --- | --- | --- |
| **Smart Split** *(default · main)* | `split` *(explicit `dual` forces 50/50)* | Corner facecam top (35%) + tracked gameplay bottom (65%) when a confident stationary corner cam is detected; auto-falls back to `blur` when none is found. Pass `dual` explicitly to force a 50/50 side-by-side dual-cam vertical stack | Gaming streams, reaction VODs, horror games, commentary (explicit `dual` for podcasts, interviews, co-op streams) |
| **Cinema Blur** *(main · primary fallback)* | `blur` | Full 16:9 frame centered sharp (2px frame) over darkened blurred (`sigma=36`, `brightness=-0.16`) 9:16 backdrop — zero crop. Best and first automatic fallback for `split`, `pip`/`greenscreen`, and `dynamic` when no confident stationary corner facecam is detected | Wide full-HUD esports plays, non-facecam clips, slides, cinematic moments where cropping loses context |
| **Facecam PiP** | `pip` / `greenscreen` | Single-pass PNG-masked rounded dual-bezel facecam PiP (zero FFV1 MKV intermediate) layered over 60 Hz YOLOv11-ByteTrack PCHIP vertical gameplay; auto-falls back to `blur` if no confident stationary corner facecam is found | Gameplay + corner facecam streams when you prefer a floating PiP overlay over split stack |
| **Auto-Follow** | `track` | 60 Hz YOLOv11n + ByteTrack PCHIP fluid-head virtual camera with deadband (`shift_thresh=160px`), challenger hysteresis (`min_hold_sec=0.75s`), and hard-cut resets | IRL VODs, vlogs, tutorials, stunts, walking, solo talking-head |

> **Experimental (`--mode dynamic` — Dynamic Cut):** single-pass mid-clip switching that starts in rounded facecam PiP, cuts to fullscreen facecam on auto-detected reaction/stunt spikes or manual `--layout-cuts '0:pip,11.5:fullscreen,16.5:pip'`, and cuts back to PiP; auto-falls back to `blur` when no confident stationary corner facecam is found (best for reaction spikes, backflips, chair jumps, and mid-clip IRL stunts; persists `layout_segments` in `.meta.json`).

### Framing, Calibration & Protection Controls
- **Default to `split` + `blur` fallback**: rely on `split` as the default layout and `blur` as the automatic zero-crop fallback whenever no confident stationary corner webcam is detected (tighter facecam gating intentionally prefers clean `blur` over mis-cropped guesses). When using PiP (`pip`/`greenscreen`), prefer single-pass PNG-masked rounded dual-bezel PiP over noisy segmentation cutouts unless clean separation is verified.
- **No facecam panning**: never pan horizontally across a stationary corner webcam; lock it via auto-detection or `--cam-box x,y,w,h` and track only the main viewport.
- **Manual facecam calibration (`--cam-box x,y,w,h`)**: pixel rect in source resolution (`x>=0, y>=0, w>0, h>0`), e.g. `--cam-box 1480,720,420,340`. Use `quik-clip ui` drag-to-select on a preview frame to get exact coordinates visually.
- **Static logo protection (`--logo-box x,y,w,h` / `--no-logo-protect`)**: `reframe.logo_protect = true` by default; auto-detects static corner streamer logos and shifts vertical crop `x` so logos aren't sliced in half. Override with `--logo-box x,y,w,h` or disable via `--no-logo-protect`.
- **Audio-peak punch-in zooms (`--punch-zoom` / `--no-punch-zoom`)**: silence-filtered MAD + p85 single-pass FFmpeg `sendcmd` cosine zoom pulses (`1.0x -> 1.14x`, configurable via `reframe.punch_zoom_factor`). Enabled in `config.example.json`; pass `--punch-zoom` explicitly when running without `config.json`.

### 9:16 Platform Safe-Zone Profiles (`--safe-zone`)

| Profile | `margin_v` | `margin_l` | `margin_r` | `hook_margin_v` | PiP `cutout_xy` | Use When |
| --- | --- | --- | --- | --- | --- | --- |
| `universal` *(recommended)* | `680` | `64` | `192` | `296` | `("24", "H-h-220")` | Cross-posting to TikTok + Shorts + Reels |
| `tiktok` | `580` | `64` | `148` | `250` | `("24", "H-h-220")` | TikTok-only delivery |
| `shorts` | `680` | `56` | `196` | `296` | `("24", "H-h-220")` | YouTube Shorts-only delivery |
| `reels` | `680` | `68` | `84` | `276` | `("24", "H-h-220")` | Instagram Reels-only delivery |
| `none` | preset default | `80` | `150` | `210` | config default | Unclamped / custom NLE compositing |

---

## 6. Captions, Polish, SFX, BG Audio & Render Controls

### 5 Kinetic `.ass` Caption Presets (`--caption-style`)
All presets use bundled `Fira Sans` with active-word kinetic scale bounce (`kinetic_bounce: true`) and contrasting power-word emphasis (numbers, `!`/`?`, and hype words like `clutch`, `insane`, `ace`, `cooked`):

| Preset | Font Size | Max Words | Uppercase | Outline / Shadow | Visual Style |
| --- | --- | --- | --- | --- | --- |
| `wordpop` *(default)* | `74` | `3` | Yes | `6 / 2` | Yellow active pop on white |
| `hormozi` | `82` | `3` | Yes | `8 / 3` | Bold neon green active highlight |
| `mrbeast` | `88` | `2` | Yes | `9 / 4` | Oversized gold/amber punchy 2-word chunks |
| `minimal` | `62` | `4` | No | `3 / 1` | Clean warm-cream subtle lowercase/mixed |
| `neon` | `76` | `3` | Yes | `7 / 3` | Magenta active + cyan secondary + deep plum outline |

### Subtitles, Proofreading, Hook, Overlays & Polish Flags
- **Companion `.srt` export**: enabled by default (`captions.export_srt = true`), emitted alongside `.mp4` and bundled into `.kit.zip`. Pass `--no-srt` to skip.
- **`--proofread-captions`** (`captions.llm_proofread`): sends only low-confidence Whisper words (`prob < 0.75`) plus active hotwords to the configured `QUIK_CLIP_LLM_*` endpoint to repair garbled proper nouns/game terms without altering timing. Fails silently to original words if LLM is unconfigured or unreachable.
- **`--hook "TEXT"`**: overrides auto-derived top hook banner (default 3.5s display; auto-derived strips filler words and dangling endings).
- **In-clip streamer credit badge (`--credit`, `--credit-platform auto|youtube|twitch|kick|none`, `--no-credit`)**: enabled by default (`captions.credit_enabled = true`), auto-resolving streamer name & platform vector icon from VOD/chat metadata (and persisting `credit_text`/`credit_platform` to `.meta.json` and `.post.txt`).
- **`--overlay hyperframes --handle '@handle'`**: renders animated GSAP VP9 transparent WebM top hook pill + persistent `@handle` watermark (requires HyperFrames CLI installed).
- **`--trim-silence`** (`render.trim_silence`, `min_silence_sec = 0.7`): detects `-32 dB` dead-air gaps, unions with Whisper speech intervals (`0.12s` pad, `>= 40%` keep guard), jump-cuts video/audio in a single FFmpeg pass, and remaps word/ASS/SRT timestamps cleanly.
- **`--trim-idle`**: strips static idle screens before clipping via `auto-editor`.
- **`--sfx` / `--sfx-preset subtle|punchy|none`**: synthesizes 100% procedural DMCA-safe FFmpeg `aevalsrc` + `anoisesrc` stingers (zero external audio files; hook pop at `0.08s` + punch-zoom thumps, max 5 triggers, `>= 1.2s` spacing).
- **Throughput & cache flags**: `--workers 1..4` (thread-safe parallel clip rendering, clamped to `1..4`), `--fps` (default `30`), `--fresh` (bypass `pipeline_stamp.json` / cached signals), `--export-kits` (generate full Publish Kit).

### 6 DMCA-Safe Background Audio Presets (`--bg-preset`)
Only use vetted tracks in `assets/music/<mood_dir>/` (or flat `assets/music/`) registered in `assets/music/CATALOG.json`, or let FFmpeg `anoisesrc` synthesize low-volume ambient noise automatically when no track file exists. Attribution credit is written to `{stem}.meta.json` (`music_credit`) and `.post.txt`. Pass `--no-bg-music` to disable both tracks and ambient fallback.

| Preset | Base Vol | EQ (HP–LP Hz) | Ducking Ratio | Ambient Fallback | Vibe |
| --- | --- | --- | --- | --- | --- |
| `chill_ukulele` *(default)* | `0.11` | `110–3200` | `8.0` | `brown` (`0.03`) | Acoustic ukulele / cozy vlog |
| `cozy_lofi` | `0.12` | `100–3000` | `8.0` | `brown` (`0.03`) | StreamBeats / Lukrembo lo-fi |
| `ambient_brown` | `0.035` | `60–450` | `4.0` | `brown` (`0.035`) | Pure soft brown noise bed |
| `ambient_rain` | `0.07` | `140–2600` | `5.0` | `pink` (`0.025`) | Soft rain / vinyl texture |
| `comedy_gaming` | `0.13` | `120–3600` | `9.0` | `none` (`0.0`) | Upbeat gaming comedy (Kevin MacLeod style) |
| `dreamy_ambient` | `0.11` | `100–2800` | `8.0` | `brown` (`0.025`) | Soft pad / snowfall / ambient guitar |

### Mastering & Color Pipeline (Always Applied on Render)
- **Audio mastering**: sidechain ducking (`threshold=0.03`, `attack=50ms`, `release=400ms`) + **2-pass linear EBU R128 loudnorm** (`I=-14.0 LUFS`, `TP=-2.0 dBTP`, `LRA=11.0`) + **`alimiter`** (`limit=0.95`) encoded to **`48 kHz` stereo AAC (`192k`)** across all audio paths.
- **Color**: auto-detects HDR10 (`smpte2084`) / HLG (`arib-std-b67`) streams and applies `zscale -> hable tonemap -> bt709` SDR conversion; stamps `-colorspace bt709 -color_primaries bt709 -color_trc bt709` on every output MP4.

---

## 7. All 4 Operation Surfaces

### Surface A: CLI Subcommands (`quik-clip`)

| Subcommand | Key Flags | Example |
| --- | --- | --- |
| `check` | `--config`, `--json` | `quik-clip check --json` |
| `ingest <url>` | `--section`, `--config`, `--json` | `quik-clip ingest "URL" --section '*815-850' --json` |
| `detect <source>` | `--top`, `--len`, `--whisper`, `--hotwords`, `--no-ocr-vocab`, `--no-asr`, `--chat`, `--chat-only`, `--work-dir`, `--config`, `--json` | `quik-clip detect /abs/vod.mp4 --top 0 --json` |
| `run <source>` | `--mode`, `--layout-cuts`, `--caption-style`, `--safe-zone`, `--punch-zoom`/`--no-punch-zoom`, `--cam-box`, `--logo-box`, `--no-logo-protect`, `--section`, `--len`, `--top`, `--fps`, `--whisper`, `--hotwords`, `--no-ocr-vocab`, `--hook`, `--overlay`, `--handle`, `--no-asr`, `--trim-idle`, `--chat`, `--chat-only`, `--chat-bin`, `--pre-roll`, `--bg-preset`, `--no-bg-music`, `--trim-silence`, `--sfx`, `--sfx-preset`, `--proofread-captions`, `--no-srt`, `--workers`, `--export-kits`, `--fresh`, `--work-dir`, `--output-dir`, `--config`, `--json` | `quik-clip run /abs/vod.mp4 --mode split --safe-zone universal --punch-zoom --caption-style wordpop --export-kits --json` |
| `outputs [job_id]` | `--output-dir`, `--limit` (default `20`), `--export-kits`, `--config`, `--json` | `quik-clip outputs --export-kits --json` |
| `clean` | `--work-dir`, `--max-age-days` (default `7.0`; `0` = all), `--dry-run`, `--config`, `--json` | `quik-clip clean --max-age-days 7 --dry-run` |
| `watch <folder>` | `--mode`, `--caption-style`, `--safe-zone`, `--punch-zoom`/`--no-punch-zoom`, `--cam-box`, `--no-asr`, `--len`, `--top` (default `1`), `--bg-preset`, `--trim-silence`, `--sfx`, `--sfx-preset`, `--proofread-captions`, `--no-srt`, `--workers`, `--no-kits`, `--poll` (`2.0s`), `--settle` (`1.5s`), `--process-existing`, `--once`, `--config`, `--json` | `quik-clip watch ~/Videos/Replays --mode split --safe-zone universal --punch-zoom` |
| `ui` | `--host` (`127.0.0.1`), `--port` (`8765`), `--open`, `--config` | `quik-clip ui --open` |
| `inspect-audio <src>` | `--start` (`0.0`), `--duration`, `--no-transcribe`, `--low-conf` (`0.75`), `--extract-mp3`, `--config`, `--json` | `quik-clip inspect-audio clip.mp4 --extract-mp3 qa_listen.mp3 --json` |
| `mcp [args...]` | `--config`, `--transport`, `--host`, `--port`, `--path`, `--stateless`, `--public-base-url` | `quik-clip mcp --transport streamable-http --host 0.0.0.0 --port 8000 --stateless` |

### Surface B: Universal FastMCP Server (`quik-clip-mcp`)

#### 12 Tools (all failures return `{"error": "..."}`)
1. `get_version()` — package version, install mode (`repo`/`package`), `data_root`, `cache_root`.
2. `check_health()` — live HW encoder summary, GPU/PyTorch/CTranslate2, FFmpeg/`yt-dlp`/`auto-editor`, model cache, fonts.
3. `get_config()` — live 9-section config with `server.api_keys` redacted (`auth_enabled`, `api_key_count`).
4. `list_styles()` — 2 main modes (`split` default, `blur` primary fallback) + `pip`/`greenscreen`, `track`, explicit `dual`, and experimental `dynamic`, plus 5 caption presets, 5 safe-zone profiles, 6 BG presets, and active defaults.
5. `list_recordings(directory="", limit=20, since_hours=None)` — local `stdio` only; scans video captures newest-first with `has_chat` flag.
6. `detect_highlights(source, max_clips=None, overrides=None)` — virality-ranked `[start, end]` candidates without rendering MP4s.
7. `submit_clip_job(source, user_id="default", mode=None, max_clips=None, caption_style="", safe_zone="", punch_zoom=None, overrides=None, export_kits=False, fresh=False)` — enqueues async SQLite WAL render job; returns `job_id`, `status: "queued"`, `poll_after_sec: 3`.
8. `get_job_status(job_id, export_kits=False)` — poll every `poll_after_sec` seconds until terminal (`completed`, `partial`, `failed`, `cancelled`, `interrupted`). Setting `export_kits=True` builds missing Publish Kits on demand and persists them.
9. `cancel_job(job_id)` — sets cancel event, terminates active FFmpeg/`yt-dlp` child processes, and preserves already-rendered clips.
10. `list_jobs(user_id=None, limit=20)` — recent jobs newest-first (auto-scoped to Bearer `user_id` on remote HTTP).
11. `render_segment(source, start, end, mode=None, hook="", bg_music=None, caption_style="", safe_zone="", punch_zoom=None, overrides=None, export_kits=False, layout_cuts="")` — synchronously renders one exact `[start, end]` clip (serialized via `_RENDER_SEGMENT_LOCK`).
12. `inspect_audio(source, start=0.0, duration=None, transcribe=True, low_conf_threshold=0.75)` — local `stdio` only; structured loudness, Silero VAD, and ASR confidence decode.

#### Per-Call `overrides` Dict Example (Deep-Merged Into Config)
```json
{
  "bg_music": {"preset": "cozy_lofi"},
  "captions": {"preset": "hormozi", "safe_zone": "universal", "export_srt": true, "llm_proofread": false},
  "reframe": {"punch_zoom": true, "logo_protect": true},
  "asr": {"hotwords": ["IShowSpeed", "Valorant"]},
  "render": {
    "fps": 30,
    "render_workers": 2,
    "trim_silence": true,
    "sfx_enabled": true,
    "sfx_preset": "subtle",
    "post_description": "Best moment from {credit} live on {platform}!",
    "post_extra_lines": ["Follow {handle} for daily clips", "Full VOD on {platform}"],
    "default_hashtags": ["#shorts", "#gaming", "#clips"],
    "max_hashtags": 4
  }
}
```
Disable BG music + ambient fallback for one call: `{"bg_music": {"enabled": false}}`.

#### 4 Resources, 3 Prompts & HTTP Routes
- **Resources**: `quikclip://guide`, `quikclip://config`, plus legacy aliases `dropzone://guide`, `dropzone://config`.
- **Prompts**: `clip_gaming_vod(source, mode="split", max_clips=5, bg_preset="chill_ukulele")`, `clip_chat_spikes(source, mode="split", max_clips=5)`, `batch_clip_folder(directory="", mode="split", max_clips=3)`.
- **HTTP Routes**:
  - `GET /health` -> `{"ok": true, "service": "dropzone-clipper"}`
  - `GET /downloads/{filename}` -> Bearer-protected (`Authorization: Bearer <token>` or `?token=`) when API keys are configured; enforces per-`user_id` artifact stem ownership; serves only `.mp4`, `.json`, `.jpg`, `.zip`, `.srt`, `.edl`, `.fcpxml`, `.post.txt`.

### Surface C: Local Studio Web UI (`quik-clip ui`)
- Offline dark NLE workbench on `http://127.0.0.1:8765` (pass `--open` to launch browser).
- Use when the operator wants visual **drag-to-select `--cam-box`** calibration on a live source frame, **Safe-Zone dead-zone overlay toggle**, Virality Score cards with **gold Top-5 highlights**, per-clip **Tweak & Re-Render** (`POST /api/rerender`), inline **Audio QA** (`POST /api/inspect-audio`), live progress bars, 9:16 video playback, and Publish Kit downloads.

### Surface D: OBS Replay Buffer Watcher (`quik-clip watch <folder>`)
- Watches local OBS capture/replay folders (`.mp4`, `.mkv`, `.mov`, `.webm`, `.ts`, `.flv`), waits for file size stability (`--settle 1.5` across non-blocking polls `--poll 2.0`), auto-renders 9:16 clips + Publish Kits (`--no-kits` to disable; `--top 1` default per replay), retries transient errors up to 3× with exponential backoff, and persists seen fingerprints in `work/watcher_state_<folder_hash>.json`.
- By default seeds existing files on startup so old replays aren't re-clipped; pass `--process-existing` to process unseen existing files, or `--once` for a single cron/script pass.

### Stage Resume & Scratch Cache Maintenance
- **Stage-artifact resume (`<slug>.pipeline_stamp.json`)**: caches extracted audio/signals/ASR keyed by source fingerprint + config SHA-256 so re-renders with new styles skip slow analysis.
- **Force re-analysis**: pass `--fresh` (CLI) or `fresh=True` (MCP `submit_clip_job`).
- **Safe cleanup**: `quik-clip clean --max-age-days 7 --dry-run` (omit `--dry-run` to delete; use `--max-age-days 0` to purge all scratch). Deletes `*.wav`, `*_cutout.mkv`, `*_active.mp4`, `*.trimmed.mp4`, `*.ass`, `*.sendcmd`, `*_hf_overlay.webm`, `*_pip_alpha.png`, `*_pip_bezel.png`, `*_signals.json`, `*.pipeline_stamp.json`, `*_manifest.json`, `sections/*`, `ingest/*` while **preserving** `dropzone_jobs.db*` and `watcher_state*.json`.

---

## 8. Audio Decoding, Visual QA & Troubleshooting Playbook

### Structured Audio Decode + Native Listen QA
1. **Run structured decode**:
   - CLI: `quik-clip inspect-audio /abs/path/clip.mp4 --json`
   - MCP (local `stdio` only): `inspect_audio(source="/abs/path/clip.mp4")`
   - Checks stream codec/rate/channels, EBU R128 loudness (`lufs`, `true_peak_db`, `lra`, `peak_level_db`, `rms_level_db`, `clipped_samples`), Silero VAD (`speech_ratio`, `silence_pct`, `speech_segments`, 1s `voice_bins`), and ASR (`avg_word_prob`, up to 25 `low_confidence_words` below `0.75`).
   - Built-in warning thresholds: `true_peak_db > -0.5 dBTP`, `clipped_samples > 0`, `|lufs + 14.0| > 2.5 LUFS`, `silence_pct > 40%`, or any `low_confidence_words`.
2. **Native listen check (when host agent supports audio input)**:
   Whenever `warnings` flag `low_confidence_asr`, clipping, or loudness issues, extract a compact 16 kHz mono 64k MP3 and listen directly via the host audio reader (`read_file` on `qa_listen.mp3`):
   ```bash
   quik-clip inspect-audio /abs/path/clip.mp4 --extract-mp3 /abs/path/qa_listen.mp3 --json
   ```
   Verify proper nouns/names, voice clarity over ducked BG audio, SFX balance, and caption sync.

### Visual & Technical QA Checklist (Before Delivery)
Verify every rendered clip before handing off:
- [ ] **Geometry & pixel aspect**: `1080x1920`, `SAR 1:1`, constant frame rate (`30` or configured `--fps`), zero unintended stretch/letterboxing outside `blur` mode, zero panning on stationary facecams.
- [ ] **BT.709 color integrity**: `color_primaries=bt709`, `color_trc=bt709`, `colorspace=bt709`; no HDR10/HLG grey washout.
- [ ] **Visual mid-frame / cover check**: inspect `{stem}.cover.jpg` (or an extracted mid-frame) to confirm facecam PiP framing, static logo clearance, and readable captions.
- [ ] **Encoder health**: encoded cleanly via live-probed HW encoder (`h264_nvenc` / `h264_videotoolbox` / `h264_amf` / `h264_qsv` / `h264_vaapi`) or `libx264` fallback with zero corrupt frames.
- [ ] **Safe-zone clearance**: zero overlap between top hook banner, kinetic `.ass` captions, rounded dual-bezel PiP, and platform HUD dead zones (`universal` / target platform).
- [ ] **Audio mastering**: 2-pass linear `-14 LUFS` loudnorm (`±2.5 LUFS`) + `alimiter` (`true_peak_db <= -0.5 dBTP`, `48 kHz` stereo AAC), audible voice over sidechain-ducked DMCA-safe bed, zero clipping.
- [ ] **Publish Kit integrity** (when `--export-kits` / `export_kits=true`): confirm non-empty `.mp4`, `.meta.json` (contains `mode`, `cam_box`, `score_breakdown`, `music_credit`), `.srt` (unless `--no-srt`), `.cover.jpg`, `.post.txt`, probed FCPXML 1.10 (`.fcpxml`, `FFVideoFormatRateUndefined`), clip-relative CMX 3600 EDL (`.edl`, `00:00:00:00 -> dur`), and `.kit.zip`.

### Troubleshooting Table

| Symptom | Root Cause | Fix |
| --- | --- | --- |
| Auto `cam_box` falls back to `blur` or misses a subtle webcam | Tighter corner facecam gating rejects low-confidence, non-corner, or moving cams (falling back cleanly to `blur`) | Keep the clean `blur` fallback, or calibrate visually in `quik-clip ui` (drag box) and pass `--cam-box x,y,w,h` (or `--mode dual` for 50/50 / `--mode track` for IRL). |
| Streamer logo sliced at crop edge | Logo outside auto-detector threshold or non-static | Pass explicit `--logo-box x,y,w,h`; or if false-positive shift hurts framing, pass `--no-logo-protect`. |
| Misheard streamer names / game terms in captions | Domain vocabulary missing from Whisper prompt | Pass `--hotwords 'Name1,GameTerm'` (keep OCR enabled, i.e. don't pass `--no-ocr-vocab`), or enable `--proofread-captions` with `QUIK_CLIP_LLM_*`. |
| Washed-out / grey colors on HDR capture | HDR10/HLG source missing BT.709 tonemap | Verify `ffprobe` reports `color_transfer=smpte2084` or `arib-std-b67` so QuiK-Clip applies automatic Hable HDR->SDR tonemapping; re-render with `--fresh` if stale cache exists. |
| HW encoder error (`nvenc` / `vaapi` / `amf` fails) | Missing driver, busy NVENC session limit, or bad `/dev/dri/renderD*` | Run `quik-clip check --json` to inspect `hardware`; reduce `--workers 1` for consumer NVIDIA session caps; force CPU via `overrides: {"render": {"encoder": "libx264"}}`. |
| Old timestamps or edits persist after source/config change | Cached `*_signals.json` or `*.pipeline_stamp.json` | Pass `--fresh` (CLI) / `fresh=True` (MCP) or prune via `quik-clip clean --max-age-days 0`. |
| Too much dead air / silent pauses in clip | Slow dialogue or pauses inside 30s window | Re-render with `--trim-silence` (and `--trim-idle` for static AFK screens). Check `silence_pct` via `inspect-audio`. |
| No music audible / only soft ambient noise | `assets/music/<preset>/` has no audio files | Expected fallback (`anoisesrc`). Drop DMCA-safe `.mp3`/`.wav` tracks into `assets/music/<preset>/` matching `CATALOG.json`, or pass `--no-bg-music`. |
| MCP job stuck in `interrupted` or `partial` | Server restarted mid-job or one clip failed | Inspect `get_job_status(job_id)` — finished clips are already preserved; re-run only missing windows via `render_segment` or re-submit (stage cache skips finished analysis). |

### Delivery Format Contract & Configurable Post Copy
For every delivered clip, return:
1. Rendered `.mp4` path (or authenticated `download_url`), `.cover.jpg`, and `.kit.zip` Publish Kit path/URL (plus `.srt` / `.fcpxml` / `.edl` when requested).
2. **One combined post copy block** per clip matching `.post.txt` line order: **hook/title**, optional **post description** (`render.post_description`), any **configurable extra lines** (`render.post_extra_lines` — CTAs, channel links, socials, sponsors, timestamps, etc.), **streamer credit** (`Credit: <name> (<Platform>)`), **`music_credit`** (when attribution is required by `CATALOG.json`), and **hashtags** (`render.default_hashtags`, capped by `render.max_hashtags`, default `4`).
3. Both `render.post_description` and `render.post_extra_lines` support `{hook}`, `{credit}`, `{platform}`, and `{handle}` placeholders (unknown braces are preserved safely). Customize permanently in `config.json` (`render.*`) or per-call via MCP `overrides` (e.g. `{"render": {"post_description": "...", "post_extra_lines": ["Follow {handle} for daily clips", "Full VOD on {platform}"], "default_hashtags": ["#shorts", "#gaming", "#clips"], "max_hashtags": 4}}`).
