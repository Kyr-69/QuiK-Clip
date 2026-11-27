<p align="center">
  <img src="assets/banner.svg" alt="QuiK-Clip — Automated 16:9 to 9:16 Short-Form Clipper" width="100%" />
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Status-Active%20Development-F59E0B?style=for-the-badge" alt="Status: Active Development" />
  <img src="https://img.shields.io/badge/Python-3.12%2B-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.12+" />
  <img src="https://img.shields.io/badge/FFmpeg-NVENC%20%2F%20x264-007808?style=for-the-badge&logo=ffmpeg&logoColor=white" alt="FFmpeg" />
  <img src="https://img.shields.io/badge/YOLOv11-ByteTrack%20%2B%20Seg-9146FF?style=for-the-badge" alt="YOLOv11" />
  <img src="https://img.shields.io/badge/faster--whisper-Karaoke%20.ass-FF0033?style=for-the-badge" alt="faster-whisper" />
  <img src="https://img.shields.io/badge/MCP-FastMCP%20Server-18181B?style=for-the-badge" alt="MCP Server" />
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-22C55E?style=for-the-badge" alt="License: MIT" /></a>
  <a href="https://github.com/Kyr-69/QuiK-Clip/stargazers"><img src="https://img.shields.io/github/stars/Kyr-69/QuiK-Clip?style=for-the-badge&logo=github&color=9146FF" alt="GitHub Stars" /></a>
  <a href="https://ko-fi.com/YOUR_KOFI_USERNAME"><img src="https://img.shields.io/badge/Ko--fi-Support%20QuiK--Clip-FF5E5B?style=for-the-badge&logo=ko-fi&logoColor=white" alt="Support on Ko-fi" /></a>
</p>

<p align="center">
  <a href="#features">Features</a> &nbsp;·&nbsp;
  <a href="#5-clip-styles">5 Clip Styles</a> &nbsp;·&nbsp;
  <a href="#quickstart--cli-reference">Quickstart</a> &nbsp;·&nbsp;
  <a href="#mcp-server">MCP Server</a> &nbsp;·&nbsp;
  <a href="#static-website-web">Website</a> &nbsp;·&nbsp;
  <a href="#support">Support</a>
</p>

> [!NOTE]
> **QuiK-Clip is under active development.** This is an early preview—clip templates, highlight detection heuristics, and CLI/MCP flags are evolving rapidly. Feedback and PRs are welcome!

**QuiK-Clip** (`dropzone_clipper`) is a local-first and remote-capable automated clipping pipeline (CLI + universal FastMCP server) that turns 16:9 videos and livestreams into post-ready **9:16 vertical short-form clips** (`1080x1920@30fps`, `SAR 1:1`, 30s default) with YOLOv11 tracking/segmentation, word-synced `.ass` karaoke captions, DMCA-safe ducked background audio, and NVIDIA NVENC (`libx264` fallback).

> For AI coding agents and cold-start operators, see [AGENTS.md](AGENTS.md) or the MCP resources `dropzone://guide` and `dropzone://config`.

---

## Features

- **Multi-Signal Highlight Detection** — Combines 1s-bin RMS dBFS & spectral centroid peaks, `faster-whisper` transcripts (`large-v3-turbo` default + Silero VAD), `PySceneDetect` cuts, YouTube most-replayed heatmaps, and Twitch/YouTube live chat spikes.
- **Clean Cuts & Auto Hooks** — Sliding-window scoring (`0.65*mean + 0.35*peak`) snapped to natural sentence boundaries and scene cuts, with filler-filtered auto-derived hook headlines.
- **5 Ready-to-Post 9:16 Clip Styles** — Automatic facecam detection, YOLOv11n + ByteTrack `sendcmd` panning, YOLO-seg cutouts, cinema blur, and two-speaker splits.
- **Karaoke Captions & Motion Overlays** — Pause/punctuation-aware `<=3`-word `.ass` karaoke captions (`\k` gap + `\kf` fill) using bundled `Fira Sans`, plus optional HyperFrames GSAP transparent VP9 hook overlays.
- **DMCA-Safe Ducked Audio & Mastering** — 6 curated background audio presets with sidechain voice ducking, automatic FFmpeg `anoisesrc` ambient fallback when `assets/music/` is empty, `CATALOG.json` attribution credits in `{stem}.meta.json`, and `-14 LUFS` `48 kHz` AAC mastering with limiter.
- **Fast GPU Export & Universal MCP Server** — `h264_nvenc` with automatic `libx264` fallback, plus a FastMCP server (`stdio`, `streamable-http`, `sse`) with SQLite WAL job queueing, monthly tier quotas, and Bearer API-key tenant isolation.

---

## 5 Clip Styles

| Style | CLI Flag | Layout | Best For |
| --- | --- | --- | --- |
| **Facecam PiP** *(default)* | `--mode greenscreen` | Speaker cutout / facecam PiP layered over tracked vertical gameplay (auto-falls back to `track` if no facecam) | Gaming streams, live reactions, commentary |
| **Auto-Follow** | `--mode track` | 20 Hz YOLOv11n + ByteTrack smooth panning with deadzone, challenger hysteresis, and hard-cut resets | IRL streams, vlogs, tutorials, solo commentary |
| **Cam + Game** | `--mode split` | Auto-detected facecam stacked above tracked gameplay in a classic 9:16 split | Twitch VODs, horror games, big reaction moments |
| **Cinema Blur** | `--mode blur` | Full 16:9 frame centered sharp over a darkened blurred 9:16 backdrop (`zero crop`) | HUD-heavy games, esports plays, slides, cinematic clips |
| **Two-Person Split** | `--mode dual` | Auto-detected two-speaker 50/50 top-and-bottom vertical stack | Podcasts, interviews, co-op streams, debates |

---

## Pipeline & Core Modules

```text
Source (MP4 / URL) ──► CLI (__init__.py) or FastMCP + SQLite Queue (mcp_server.py / queue.py)
  └─► 1. Config & Orchestration (config.py / pipeline.py) — 10-section config.json + deep overrides
  └─► 2. Signals (signals.py)          — ffprobe, yt-dlp, faster-whisper, RMS/centroid, PySceneDetect, heatmap/chat
  └─► 3. Selection (selector.py)       — sliding window (0.65*mean + 0.35*peak), chat spikes, cut/word snapping
  └─► 4. Reframe (reframe.py)          — greenscreen cutout, track (YOLOv11+ByteTrack), split, blur, dual
  └─► 5. Render (render.py)            — .ass karaoke captions, BG presets/EQ/ducking/anoisesrc, NVENC/x264, .meta.json
```

### Core Modules

| Path | Responsibility |
| --- | --- |
| [AGENTS.md](AGENTS.md) | Concise cold-start reference for AI coding agents (module map, run/verify commands, hard invariants) |
| [config.example.json](config.example.json) | 10-section config template (`detection`, `asr`, `captions`, `reframe`, `bg_music`, `render`, `queue`, `paths`, `tiers`, `server`) |
| [assets/music/CATALOG.json](assets/music/CATALOG.json) | DMCA-safe music pack attribution catalog written to `{stem}.meta.json` |
| [clip.py](clip.py) | Repo-root CLI wrapper calling `dropzone_clipper:main` (`check`, `ingest`, `run`) |
| [src/dropzone_clipper/__init__.py](src/dropzone_clipper/__init__.py) | CLI parser, `build_cli_overrides()`, `cmd_ingest()`, `cmd_run()`, `cmd_check()` |
| [src/dropzone_clipper/config.py](src/dropzone_clipper/config.py) | Frozen `Config` dataclass, JSON loader, `apply_overrides()`, `resolve_bg_music_config()`, `DROPZONE_API_KEYS_JSON` |
| [src/dropzone_clipper/pipeline.py](src/dropzone_clipper/pipeline.py) | Stdout-clean orchestration (`check_environment`, `detect_highlights`, `render_segment`, `run_pipeline`, `validate_source`) |
| [src/dropzone_clipper/signals.py](src/dropzone_clipper/signals.py) | `ffprobe`, `yt-dlp` ingest & duration probe, 16 kHz WAV extraction, RMS/centroid bins, PySceneDetect, `faster-whisper` ASR, heatmap & chat parsers |
| [src/dropzone_clipper/selector.py](src/dropzone_clipper/selector.py) | `score_windows()`, `select_chat_spike_windows()`, cut/speech snapping, filler-filtered `derive_hook_text()` |
| [src/dropzone_clipper/reframe.py](src/dropzone_clipper/reframe.py) | 5 vertical layouts, 20 Hz YOLOv11n + ByteTrack `sendcmd` panning, facecam/dual detection, YOLO-seg cutouts |
| [src/dropzone_clipper/render.py](src/dropzone_clipper/render.py) | `.ass` karaoke captions, HyperFrames VP9 overlay runner, BG music + `anoisesrc` + EQ/ducking/loudnorm/limiter filtergraph, NVENC/x264, `.meta.json` |
| [src/dropzone_clipper/queue.py](src/dropzone_clipper/queue.py) | SQLite WAL `JobQueue`, bounded `ThreadPoolExecutor` (max 2 workers), per-user monthly tier quota enforcement |
| [src/dropzone_clipper/mcp_server.py](src/dropzone_clipper/mcp_server.py) | Universal FastMCP server (`stdio`, `streamable-http`, `sse`), 7 tools, 2 resources, Bearer auth, `/health` & `/downloads/{filename}` |
| [hyperframes/compositions/hook-banner.html](hyperframes/compositions/hook-banner.html) | Animated top hook pill (0–4s) + persistent `@handle` watermark driven by GSAP |

---

## Quickstart & CLI Reference

### 1. Install & Verify

Requires **Python 3.12+**, **[uv](https://docs.astral.sh/uv/)**, and **FFmpeg** on `PATH` (NVIDIA GPU recommended for `h264_nvenc`; automatically falls back to `libx264`).

```bash
# Clone and install Python dependencies
git clone https://github.com/Kyr-69/QuiK-Clip.git
cd QuiK-Clip
uv sync

# Optional: copy the default config template to customize locally (gitignored)
cp config.example.json config.json

# Verify CUDA/GPU, FFmpeg, YOLOv11, faster-whisper, and CLI tools
uv run python clip.py check

# Run the test suite
uv run pytest -v
```

### 2. Render Vertical Clips

Defaults from `config.json`: **30s**, `1080x1920@30fps`, `mode=greenscreen`, `max_clips=8`, `bg_preset=chill_ukulele`.

```bash
# Quick run on a local recording or YouTube/Twitch URL
uv run python clip.py run input.mp4 --mode greenscreen --bg-preset cozy_lofi

# Full studio options
uv run python clip.py run input.mp4 \
  --mode greenscreen \
  --bg-preset cozy_lofi \
  --whisper small \
  --overlay hyperframes \
  --handle '@dropzoneclips' \
  --len 30 \
  --top 3 \
  --output-dir output
```

### Key Flags (`clip.py run`)

| Flag | Default (`config.json`) | Purpose |
| --- | --- | --- |
| `--config` | `./config.json` | Optional path to a custom config JSON |
| `--mode` | `greenscreen` | `greenscreen`, `track`, `split`, `blur`, or `dual` |
| `--cam-box` | `""` | Manual webcam crop `x,y,w,h` for `split`/`greenscreen` (auto-detected if omitted) |
| `--section` | `""` | Optional `yt-dlp --download-sections` range (e.g. `*815-850`) |
| `--len` | `30.0` | Target clip duration in seconds |
| `--top` | `8` | Maximum non-overlapping clips to render |
| `--fps` | `30` | Output constant frame rate |
| `--whisper` | `large-v3-turbo` | `faster-whisper` model (`tiny`, `base`, `small`, `medium`, `large-v3-turbo`) |
| `--hook` | `""` | Top hook banner text (auto-derived from clip speech if omitted) |
| `--overlay` | `none` | `none` or `hyperframes` (animated VP9 WebM hook pill + watermark) |
| `--handle` | `@dropzoneclips` | Creator watermark handle for HyperFrames |
| `--bg-preset` | `chill_ukulele` | DMCA-safe BG preset (`chill_ukulele`, `cozy_lofi`, `ambient_brown`, `ambient_rain`, `comedy_gaming`, `dreamy_ambient`) |
| `--no-bg-music` | `false` | Disable background music and `anoisesrc` ambient fallback |
| `--no-asr` | `false` | Skip Whisper transcription and burned-in captions |
| `--trim-idle` | `false` | Strip static idle frames first via `auto-editor` |
| `--chat` | `""` | Path to TwitchDownloader chat JSON or `yt-dlp` `.live_chat.json` |
| `--chat-only` | `false` | Select clips directly from chat spikes without scanning full VOD |
| `--chat-bin` | `10.0` | Chat spike bin width in seconds |
| `--pre-roll` | `20.0` | Seconds before chat spike to start clip |
| `--work-dir` | `./work` | Intermediate `.wav`, `.ass`, `.sendcmd`, `.webm`, and signal cache directory |
| `--output-dir` | `./output` | Destination folder for final MP4s and `.meta.json` sidecars |

### Long Livestream Workflow (2h+ VODs)

Avoid downloading multi-gigabyte 1080p streams up front—pull lightweight audio & auto-subs first, then slice only candidate 35s windows with `yt-dlp`:

```bash
# 1. Grab audio + auto-subs for fast keyword/energy scanning
yt-dlp -x --audio-format m4a --write-auto-sub --sub-lang en --sub-format json3 -o 'work/vod.%(ext)s' "URL"

# 2. Download only candidate ~35s sections in 1080p60
yt-dlp -f '299+140/bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/best' \
  --merge-output-format mp4 \
  --download-sections '*815-850' --force-keyframes-at-cuts \
  -o 'work/seg_815.mp4' "URL"

# 3. Render 30s vertical clip
uv run python clip.py run work/seg_815.mp4 --overlay hyperframes --top 1 --output-dir output
```

---

## MCP Server

`dropzone-clipper-mcp` exposes the full pipeline to AI agents over **stdio** (local desktop/CLI clients) and **Streamable HTTP / SSE** (remote/hosted clients).

### Exposed Tools (7) & Resources (2)

| Tool | Access | Description |
| --- | --- | --- |
| `check_health()` | Read | Verifies CUDA GPU, PyTorch, FFmpeg, `yt-dlp`, `faster-whisper`, and binary readiness |
| `get_config()` | Read | Returns the active 10-section config dict with `server.api_keys` redacted |
| `detect_highlights(source, overrides?)` | Read | Previews ranked `[start, end]` highlight candidates without rendering |
| `submit_clip_job(source, user_id?, tier?, mode?, max_clips?, overrides?)` | Write | Enqueues an async multi-clip render job in the SQLite WAL queue with tier quota enforcement |
| `get_job_status(job_id)` | Read | Polls job progress, rendered MP4 paths, music credits, and `download_url` links |
| `list_jobs(user_id?, limit?, tier?)` | Read | Lists recent tenant-scoped jobs and remaining monthly tier quota |
| `render_segment(source, start, end, ...)` | Write | Synchronously renders one exact `[start, end]` clip with per-call deep config overrides |

- **Resources**: `dropzone://guide` (cold-start operator guide) and `dropzone://config` (live redacted JSON config).
- **HTTP Routes**: `GET /health` and `GET /downloads/{filename}` (`.mp4` and `.json` only, Bearer-protected when API keys are configured).

### Local Clients (`stdio`)

Run locally with `uv run dropzone-clipper-mcp` (pass `--config /path/to/config.json` or `DROPZONE_CONFIG` when launching from outside the repo):

- **Claude Desktop / Cursor / Windsurf / Cline** (`mcpServers` JSON):
  ```json
  {
    "mcpServers": {
      "dropzone-clipper": {
        "command": "uv",
        "args": ["--directory", "/path/to/QuiK-Clip", "run", "dropzone-clipper-mcp"]
      }
    }
  }
  ```

- **Claude Code**:
  ```bash
  claude mcp add dropzone-clipper -- uv --directory "/path/to/QuiK-Clip" run dropzone-clipper-mcp
  ```

- **VS Code / GitHub Copilot** (`.vscode/mcp.json`):
  ```json
  {
    "servers": {
      "dropzone-clipper": {
        "type": "stdio",
        "command": "uv",
        "args": ["--directory", "/path/to/QuiK-Clip", "run", "dropzone-clipper-mcp"]
      }
    }
  }
  ```

- **Hermes Agent** (`~/.hermes/config.yaml`):
  ```yaml
  mcp_servers:
    dropzone-clipper:
      command: uv
      args: ["--directory", "/path/to/QuiK-Clip", "run", "dropzone-clipper-mcp"]
  ```

### Remote Clients (`streamable-http` / `sse`)

Start the HTTP server with Bearer API-key auth and a public base URL so clips return authenticated `/downloads/{filename}` links (remote authenticated callers are restricted to `http(s)` URLs and isolated per tenant):

```bash
export DROPZONE_API_KEYS_JSON='{"dz_live_secret": {"user_id": "creator1", "tier": "pro"}}'
export DROPZONE_PUBLIC_BASE_URL="https://clip.example.com"

uv run dropzone-clipper-mcp \
  --transport streamable-http \
  --host 0.0.0.0 \
  --port 8000 \
  --stateless
```

Connect remote MCP clients to `https://clip.example.com/mcp` with header `Authorization: Bearer <token>` (or `/sse` with `--transport sse`).

---

## Static Website (`web/`)

The interactive product showcase and 5-style studio preview live in [`web/`](web/) (React 19 + Vite + Tailwind CSS v4 + TypeScript):

```bash
cd web
npm install
npm run dev     # Local dev server
npm run build   # Type-check & production build -> web/dist/
```

- **Deploy (Vercel / Cloudflare Pages)**: Set **Root Directory** to `web`, **Build Command** to `npm run build`, and **Output Directory** to `dist`.

---

## Support

If QuiK-Clip saves you hours of manual editing, consider supporting ongoing development (new clip styles, faster encoding presets, and GPU testing):

<!-- Maintainer note: Replace YOUR_KOFI_USERNAME below (and in the top badge + .github/FUNDING.yml) with your Ko-fi handle. -->
<p align="center">
  <a href="https://ko-fi.com/YOUR_KOFI_USERNAME">
    <img src="assets/kofi-banner.svg" alt="Support QuiK-Clip on Ko-fi" width="840" />
  </a>
</p>

> *Maintainer note: replace `YOUR_KOFI_USERNAME` in `README.md` and uncomment `.github/FUNDING.yml` once your Ko-fi handle is live.*

---

## License

Released under the [MIT License](LICENSE) — Copyright (c) 2026 Kyr-69.

