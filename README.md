<!-- mcp-name: io.github.kyr-69/quik-clip-mcp -->

<p align="center">
  <img src="assets/banner.svg" alt="QuiK-Clip — Automated 16:9 to 9:16 Short-Form Clipper" width="100%" />
</p>

<p align="center">
  <a href="https://github.com/Kyr-69/QuiK-Clip/releases/latest"><img src="https://img.shields.io/github/v/release/Kyr-69/QuiK-Clip?style=flat-square&color=FF0033&label=Release" alt="Release" /></a>
  <img src="https://img.shields.io/badge/Python-3.12%2B-18181B?style=flat-square&logo=python&logoColor=white" alt="Python 3.12+" />
  <img src="https://img.shields.io/badge/FFmpeg-NVENC%20%2F%20x264-18181B?style=flat-square&logo=ffmpeg&logoColor=007808" alt="FFmpeg" />
  <img src="https://img.shields.io/badge/YOLOv11-ByteTrack%20%2B%20Seg-18181B?style=flat-square&logoColor=white" alt="YOLOv11" />
  <img src="https://img.shields.io/badge/MCP-11%20Tools%20%7C%20FastMCP-9146FF?style=flat-square" alt="MCP Server" />
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-18181B?style=flat-square" alt="License: MIT" /></a>
  <a href="https://github.com/Kyr-69/QuiK-Clip/stargazers"><img src="https://img.shields.io/github/stars/Kyr-69/QuiK-Clip?style=flat-square&logo=github&color=18181B" alt="GitHub Stars" /></a>
</p>

<p align="center">
  <a href="#features">Features</a> &nbsp;·&nbsp;
  <a href="#5-clip-styles">5 Clip Styles</a> &nbsp;·&nbsp;
  <a href="#quickstart--cli-reference">Quickstart</a> &nbsp;·&nbsp;
  <a href="#mcp-server">MCP Server</a> &nbsp;·&nbsp;
  <a href="#static-website-web">Website</a>
</p>

**QuiK-Clip** (`quik-clip-mcp` / `dropzone_clipper`) is a packaged local-first and remote-capable automated clipping pipeline (CLI + universal FastMCP server) that turns 16:9 videos and livestreams into post-ready **9:16 vertical short-form clips** (`1080x1920@30fps`, `SAR 1:1`, 30s default) with YOLOv11 tracking/segmentation, word-synced `.ass` karaoke captions, DMCA-safe ducked background audio, Publish Kits (`.cover.jpg`, `.post.txt`, CMX 3600 `.edl`, `.kit.zip`), and NVIDIA NVENC (`libx264` fallback).

> For AI coding agents and cold-start operators, see [AGENTS.md](AGENTS.md), [skills/quik-clip/SKILL.md](skills/quik-clip/SKILL.md), or the MCP resources `quikclip://guide` and `quikclip://config`.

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
| [server.json](server.json) / [.mcp.json](.mcp.json) | Official MCP Registry manifest (`io.github.kyr-69/quik-clip-mcp`) and zero-clone `uvx quik-clip-mcp` config |
| [skills/quik-clip/SKILL.md](skills/quik-clip/SKILL.md) | Bundled agent skill + Claude Code / Codex plugin marketplace manifests |
| [Dockerfile](Dockerfile) | Slim self-hosted container running `quik-clip-mcp` over Streamable HTTP with `/health` |
| [config.example.json](config.example.json) | 10-section config template (`detection`, `asr`, `captions`, `reframe`, `bg_music`, `render`, `queue`, `paths`, `tiers`, `server`) |
| [assets/music/CATALOG.json](assets/music/CATALOG.json) | DMCA-safe music pack attribution catalog (also bundled in wheel `data/music/`) |
| [clip.py](clip.py) | Repo-root CLI wrapper calling `dropzone_clipper:main` (`check`, `ingest`, `detect`, `run`, `outputs`, `mcp`) |
| [src/dropzone_clipper/__init__.py](src/dropzone_clipper/__init__.py) | `quik-clip` CLI (`check`, `ingest`, `detect`, `run`, `outputs`, `mcp`, `--json`, `--version`, `--export-kits`, `--fresh`) |
| [src/dropzone_clipper/paths.py](src/dropzone_clipper/paths.py) | Relocatable `QUIK_CLIP_HOME` / XDG data + model cache + `importlib.resources` bundled fonts/catalog resolver |
| [src/dropzone_clipper/resume.py](src/dropzone_clipper/resume.py) | `pipeline_stamp.json` stage-artifact resume and `--fresh` cache invalidation |
| [src/dropzone_clipper/publish_kit.py](src/dropzone_clipper/publish_kit.py) | Cover frame (`.cover.jpg`), post copy (`.post.txt`), and Publish Kit (`.kit.zip`) generator |
| [src/dropzone_clipper/config.py](src/dropzone_clipper/config.py) | Frozen `Config` dataclass, JSON loader, `apply_overrides()`, `resolve_bg_music_config()`, `QUIK_CLIP_API_KEYS_JSON` / `DROPZONE_API_KEYS_JSON` |
| [src/dropzone_clipper/pipeline.py](src/dropzone_clipper/pipeline.py) | Stdout-clean orchestration (`check_environment`, `detect_highlights`, `render_segment`, `run_pipeline`, progress/cancel callbacks) |
| [src/dropzone_clipper/signals.py](src/dropzone_clipper/signals.py) | `ffprobe`, `yt-dlp` ingest & duration probe, 16 kHz WAV extraction, RMS/centroid bins, PySceneDetect, `faster-whisper` ASR, heatmap & chat parsers |
| [src/dropzone_clipper/selector.py](src/dropzone_clipper/selector.py) | `score_windows()`, `select_chat_spike_windows()`, cut/speech snapping, filler-filtered `derive_hook_text()` |
| [src/dropzone_clipper/reframe.py](src/dropzone_clipper/reframe.py) | 5 vertical layouts, 20 Hz YOLOv11n + ByteTrack `sendcmd` panning, facecam/dual detection, YOLO-seg cutouts |
| [src/dropzone_clipper/render.py](src/dropzone_clipper/render.py) | `.ass` karaoke captions, HyperFrames VP9 overlay runner, BG music + `anoisesrc` + EQ/ducking/loudnorm/limiter filtergraph, cancellable NVENC/x264, `.meta.json` |
| [src/dropzone_clipper/queue.py](src/dropzone_clipper/queue.py) | SQLite WAL `JobQueue`, bounded `ThreadPoolExecutor`, stage/ETA/`poll_after_sec`, `cancel_job` subprocess kill, `partial`/`interrupted` recovery, quotas |
| [src/dropzone_clipper/mcp_server.py](src/dropzone_clipper/mcp_server.py) | Universal FastMCP server (`stdio`, `streamable-http`, `sse`), 11 tools, 4 resources, 3 prompts, Bearer auth, `/health` & `/downloads/{filename}` |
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

### Exposed Tools (11), Resources (4) & Prompts (3)

| Tool | Access | Description |
| --- | --- | --- |
| `get_version()` | Read | Returns installed `quik-clip-mcp` version, install mode (`repo`/`package`), and data/cache roots |
| `check_health()` | Read | Verifies CUDA GPU, PyTorch, FFmpeg, `yt-dlp`, `faster-whisper`, model cache, and binary readiness |
| `get_config()` | Read | Returns the active 10-section config dict with `server.api_keys` redacted |
| `list_styles()` | Read | Lists all 5 vertical layout modes and 6 DMCA-safe background audio presets |
| `list_recordings(directory?, limit?, since_hours?)` | Read | Scans local OBS/recording folder newest-first (local `stdio` only; disabled for remote HTTP callers) |
| `detect_highlights(source, overrides?)` | Read | Previews ranked `[start, end]` highlight candidates without rendering |
| `submit_clip_job(source, ..., export_kits?, fresh?)` | Write | Enqueues an async multi-clip render job in the SQLite WAL queue with tier quota enforcement |
| `get_job_status(job_id, export_kits?)` | Read | Polls `status`, `stage`, `progress`, `eta_sec`, `poll_after_sec`, rendered clips, and optional Publish Kits |
| `cancel_job(job_id)` | Write | Safely terminates active FFmpeg/`yt-dlp` subprocesses and keeps already-rendered clips |
| `list_jobs(user_id?, limit?, tier?)` | Read | Lists recent tenant-scoped jobs and remaining monthly tier quota |
| `render_segment(source, start, end, ..., export_kits?)` | Write | Synchronously renders one exact `[start, end]` clip with optional Publish Kit |

- **Resources**: `quikclip://guide`, `quikclip://config` (plus `dropzone://guide` and `dropzone://config` aliases).
- **Prompts**: `clip_gaming_vod`, `clip_chat_spikes`, `batch_clip_folder`.
- **HTTP Routes**: `GET /health` and `GET /downloads/{filename}` (`.mp4`, `.json`, `.jpg`, `.zip` only, Bearer-protected when API keys are configured).

### Zero-Clone Install (`uvx` / PyPI / Plugin)

```bash
# Run MCP server directly with uvx (no git clone needed once published)
uvx quik-clip-mcp

# Or install CLI + MCP globally
pip install quik-clip-mcp
quik-clip --version
quik-clip check --json
quik-clip run input.mp4 --mode greenscreen --export-kits --json
quik-clip mcp

# Claude Code
claude mcp add quik-clip -- uvx quik-clip-mcp
```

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

## Privacy

QuiK-Clip runs **100% locally** with **zero telemetry, analytics, or user tracking**. Network requests only occur when you pass a remote URL to `yt-dlp`, download Whisper/YOLO weights on first run, or explicitly opt into `QUIK_CLIP_LLM_BASE_URL` for hook polishing.

---

## Credits & Acknowledgments

QuiK-Clip builds on and draws inspiration from these open-source projects:

- **Packaging & MCP Inspiration**: [AutoClip](https://github.com/zhouxiaoka/autoclip) (`zhouxiaoka/autoclip`) — inspired `uvx` / MCP Registry packaging (`server.json`, `.mcp.json`), stage-stamp resume (`pipeline_stamp.json`), async `cancel_job` / `poll_after_sec` lifecycle, local recording discovery, and Publish Kits / CMX 3600 EDL exports.
- **Core Pipeline**: [FFmpeg](https://ffmpeg.org/), [Ultralytics YOLOv11](https://github.com/ultralytics/ultralytics), [faster-whisper](https://github.com/SYSTRAN/faster-whisper), [PySceneDetect](https://github.com/Breakthrough/PySceneDetect), [yt-dlp](https://github.com/yt-dlp/yt-dlp), [auto-editor](https://github.com/WyattBlue/auto-editor), [TwitchDownloader](https://github.com/lay295/TwitchDownloader), [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk), and [HyperFrames](https://www.npmjs.com/package/hyperframes).
- **Web UI & Design**: [React Bits](https://github.com/DavidHDev/react-bits) (`DotGrid`, `RotatingText`, `SpotlightCard`, `DecryptedText`, `ClickSpark`), [Lucide](https://lucide.dev/), and [unslop](https://heydamir.design/unslop) by Damir Sokolovsky (`@heydamir`, CC BY 4.0).
- **Fonts & Audio Attribution**: [Fira Sans](https://github.com/mozilla/Fira) & [Noto Sans](https://github.com/notofonts/noto-fonts) (OFL), plus DMCA-safe attribution templates for StreamBeats, Lukrembo, massobeats, and Kevin MacLeod (Incompetech) in [`assets/music/CATALOG.json`](assets/music/CATALOG.json).

---

## License

Released under the [MIT License](LICENSE) — Copyright (c) 2026 Kyr-69.

