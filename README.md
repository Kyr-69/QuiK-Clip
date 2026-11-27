# Dropzone Automated Clipping Pipeline

Local-first & remote-capable pipeline (`dropzone_clipper`, CLI + FastMCP server) that turns 16:9 videos and livestreams into **9:16 vertical short-form clips** (defaults from `config.json`: **30s**, `1080x1920@30fps`, `max_clips=8`, `mode=greenscreen`, `SAR 1:1`) with 5 layout modes (`greenscreen`, `track`, `split`, `blur`, `dual`), YOLOv11 + ByteTrack tracking/cutout, pause-synced `.ass` karaoke captions, DMCA-safe ducked BG audio presets + `anoisesrc` ambient fallback, HyperFrames VP9 overlays, `-14 LUFS` `48 kHz` audio mastering + limiter, and NVIDIA NVENC (`libx264` fallback).

> For coding agents and cold-start operators, see [AGENTS.md](AGENTS.md) or the MCP resources `dropzone://guide` and `dropzone://config`.

---

## 1. Pipeline Stages & File Map

```text
Source (MP4 / URL) ──► CLI (__init__.py) or FastMCP + SQLite Queue (mcp_server.py / queue.py)
  └─► 1. Config & Orchestration (config.py / pipeline.py) — 10-section config.json + deep overrides
  └─► 2. Signals (signals.py)          — ffprobe, yt-dlp, faster-whisper, RMS/centroid, PySceneDetect, heatmap/chat
  └─► 3. Selection (selector.py)       — sliding window (0.65*mean + 0.35*peak), chat spikes, cut/word snapping
  └─► 4. Reframe (reframe.py)          — greenscreen cutout, track (YOLOv11+ByteTrack), split, blur, dual
  └─► 5. Render (render.py)            — .ass karaoke captions, BG presets/EQ/ducking/anoisesrc, NVENC/x264, .meta.json
```

### Core Modules

- [AGENTS.md](AGENTS.md) — Short cold-start reference for AI coding agents (module map, run/verify commands, hard invariants).
- [config.json](config.json) / [config.example.json](config.example.json) — 10-section runtime config (`detection`, `asr`, `captions`, `reframe`, `bg_music`, `render`, `queue`, `paths`, `tiers`, `server`).
- [assets/music/CATALOG.json](assets/music/CATALOG.json) — DMCA-safe music pack attribution catalog for `{stem}.meta.json`.
- [clip.py](clip.py) — Entrypoint wrapper for `dropzone_clipper:main` (`check`, `ingest`, `run`).
- [src/dropzone_clipper/__init__.py](src/dropzone_clipper/__init__.py) — CLI parser, `build_cli_overrides()`, `cmd_ingest()`, `cmd_run()`, and `cmd_check()`.
- [src/dropzone_clipper/config.py](src/dropzone_clipper/config.py) — Frozen dataclass `Config`, JSON loader, `apply_overrides()`, `resolve_bg_music_config()`, and `DROPZONE_API_KEYS_JSON` support.
- [src/dropzone_clipper/pipeline.py](src/dropzone_clipper/pipeline.py) — Stdout-clean orchestration (`check_environment`, `detect_highlights`, `render_segment`, `run_pipeline`, `validate_source`).
- [src/dropzone_clipper/signals.py](src/dropzone_clipper/signals.py) —
  - `probe_video()` & `probe_url_duration()`: media metadata via `ffprobe` and metadata-only `yt-dlp`.
  - `extract_audio_wav()` & `_load_wav_float32()`: extracts 16 kHz mono PCM16 WAV into float32 numpy array.
  - `compute_audio_bins()`: 1s-bin RMS dBFS + FFT spectral centroid.
  - `detect_scenes()`: `PySceneDetect` `AdaptiveDetector`.
  - `transcribe_audio()`: `faster-whisper` (`large-v3-turbo` default) with Silero VAD, confidence filtering (`avg_logprob >= -0.8`), CPU `int8` fallback, and VRAM cleanup.
  - `load_yt_heatmap()` & chat parsers: shifts YouTube replay peaks for reaction lag and bins Twitch/YT chat spikes.
  - `load_or_extract_signals()`: caches `scenes`, `audio_bins`, and `words` to `work/{stem}_{whisper}_signals.json`.
- [src/dropzone_clipper/selector.py](src/dropzone_clipper/selector.py) — `score_windows()`, `select_chat_spike_windows()`, cut/speech anchor snapping, and filler-filtered `derive_hook_text()`.
- [src/dropzone_clipper/reframe.py](src/dropzone_clipper/reframe.py) —
  - `plan_track_sendcmd()`: 20 Hz YOLOv11n + ByteTrack subject tracking with challenger hysteresis, hard-cut reset, Gaussian smoothing, and `setsar=1`.
  - `detect_facecam_regions()`, `detect_dual_cam_regions()`, `render_greenscreen_cutout()`: facecam auto-detection, two-speaker split detection, and YOLO-seg speaker cutout rendering.
  - `build_blur_stack_filter()`, `build_split_stack_filter()`, `build_dual_cam_filter()`: vertical layout filter builders.
- [src/dropzone_clipper/render.py](src/dropzone_clipper/render.py) —
  - `write_ass_captions()`: pause/punctuation-aware `<=3`-word karaoke chunks (`\k` gap + `\kf` fill) with bundled `Fira Sans`.
  - `select_bg_music_track()` & `lookup_music_credit()`: DMCA-safe BG presets (`chill_ukulele`, `cozy_lofi`, `ambient_brown`, `ambient_rain`, `comedy_gaming`, `dreamy_ambient`), EQ carving, sidechain ducking, `anoisesrc` ambient fallback when `assets/music/` is empty, and `CATALOG.json` credit attribution.
  - `render_hyperframes_overlay()`: renders transparent VP9 `.webm` overlay via HyperFrames CLI.
  - `render_clip_nvenc()` & `write_clip_metadata()`: `h264_nvenc` (`libx264` fallback), `loudnorm=I=-14:TP=-2.0:LRA=11` + `alimiter`, `48 kHz` AAC, `+faststart`, and `{stem}.meta.json`.
- [src/dropzone_clipper/queue.py](src/dropzone_clipper/queue.py) — SQLite WAL `JobQueue` with bounded worker pool and per-user monthly tier quotas.
- [src/dropzone_clipper/mcp_server.py](src/dropzone_clipper/mcp_server.py) — Universal FastMCP server (`stdio`, `streamable-http`, `sse`), 7 self-documenting tools, `dropzone://guide` + `dropzone://config` resources, Bearer auth, tenant isolation, `/health`, and `/downloads/{filename}` (`.mp4`/`.json`).
- [hyperframes/compositions/hook-banner.html](hyperframes/compositions/hook-banner.html) — Animated top hook pill (0–4s) + persistent `@handle` watermark driven by GSAP.
- `output/` — Final rendered `1080x1920` `.mp4` clips and `.meta.json` sidecars.
- `work/` — Intermediate `.wav`, `.ass`, `.sendcmd`, `.webm`, signal caches, and `dropzone_jobs.db`.

---

## 2. Quickstart & CLI Reference

Verify local environment (`torch`, `ctranslate2`, `scenedetect`, `ultralytics`, `auto-editor`, `yt-dlp`, `ffmpeg`, `hyperframes`):
```bash
uv run python clip.py check
uv run pytest -v
```

Run on a local file or URL (defaults come from `config.json`: **30s**, `1080x1920@30fps`, `mode=greenscreen`, `max_clips=8`, `bg_preset=chill_ukulele`):

```bash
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
| `--mode` | `greenscreen` | `greenscreen` (YOLO-seg cutout over tracked game), `track` (YOLOv11 + ByteTrack pan), `split` (facecam + gameplay), `blur` (16:9 over blurred 9:16), `dual` (2-speaker split) |
| `--cam-box` | `""` | Optional manual webcam crop `x,y,w,h` for `split`/`greenscreen` (auto-detected if omitted) |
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
| `--work-dir` | `./work` | Intermediate `.wav`, `.ass`, `.sendcmd`, `.webm`, signal cache dir |
| `--output-dir` | `./output` | Destination folder for final MP4s and `.meta.json` sidecars |

### Long Livestream Workflow (2h+ VODs)

Instead of downloading an entire multi-hour 1080p stream, screen audio/auto-subs first and pull candidate 35s windows with `yt-dlp`:

```bash
# 1. Grab audio + auto-subs for fast keyword/energy scanning
yt-dlp -x --audio-format m4a --write-auto-sub --sub-lang en --sub-format json3 -o 'work/vod.%(ext)s' "URL"

# 2. Download only candidate ~35s sections in 1080p60
yt-dlp -f '299+140/bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/best' \
  --merge-output-format mp4 \
  --download-sections '*815-850' --force-keyframes-at-cuts \
  -o 'work/seg_815.mp4' "URL"

# 3. Render 30s vertical clip
uv run python clip.py run work/seg_815.mp4 --overlay hyperframes --top 1 -o Output
```

---

## 3. Clipping Skills

### Installed External Skills (`~/.agents/skills/`, symlinked in `~/.hermes/skills/`)

| Skill | Source | How It Helps Clipping |
| --- | --- | --- |
| `clips` | `melvynx/video-agent-skills` | Turns long videos/livestreams into standalone shorts with hooks and captions |
| `ffmpeg` | `digitalsamba/claude-code-video-toolkit` | CRF/NVENC encoding targets, audio mixing, ProRes 4444 alpha overlay prep, batch normalization |
| `ffmpeg-analyse-video` | `fabriqaai/ffmpeg-analyse-video-skill` | Extracts frames via `ffmpeg` + AI vision to spot visual/silent highlights |
| `ffmpeg-audio-processing` | `josiahsiegel/claude-plugin-marketplace` | Audio encoding, loudness normalization (`-14 LUFS`), and track mixing |
| `ffmpeg-captions-subtitles` | `josiahsiegel/claude-plugin-marketplace` | `.ass`/`.srt` styling, burn-in filtergraphs, and subtitle escaping |
| `ffmpeg-skill` | `kajisho5/ffmpeg-skill` | 42 local FFmpeg/Python tools (`probe`, `cut`, `fit`, `silence`, `caption`, `overlay`, `loudness`, `check`, `look`) with JSON verification |
| `video-to-shorts` | `whitetowerai/cut-as-code` | Short-form candidate selection and vertical short-form formatting |
| `wjs-reframing-video` | `jianshuo/claude-skills` | 16:9 → 9:16 vertical reframing recipes |
| `wjs-burning-subtitles` | `jianshuo/claude-skills` | Hard-sub burning workflows from `.srt`/`.ass` |
| `youtube-clipper` | `op7418/Youtube-clipper-skill` | Parses YouTube transcripts into topic chapters before clipping long VODs |

### Built-In Hermes Skills Used Alongside

- `hyperframes` / `hyperframes-cli` / `hyperframes-registry` — Deterministic HTML/GSAP transparent overlays and frame checking (`npx hyperframes check`).
- `media-downloading` — `yt-dlp` `--download-sections`, format selection, cookies, and subtitle fetching.
- `youtube-content` — Transcript extraction and cleaning (`yt-dlp` / `youtube-transcript-api`).
- `video-editing` — Multi-clip `trim`/`concat`, B-roll PiP, and ducked background music recipes.
- `remotion-video-creation` — React/Remotion motion graphics rules when using `--overlay remotion`.
- `media-use` / `reverse-any-video` / `style-sampling` — Sourcing assets or cloning motion timing from reference edits.
- `content-engine` / `social-publisher` — Writing platform captions/hooks and scheduling posts.

---

## 4. MCP Server (All AI Platforms)

`dropzone-clipper-mcp` supports **stdio** (local desktop/CLI clients) and **Streamable HTTP / SSE** (remote/web/hosted clients) from the same server.

### Local Desktop & CLI Clients (`stdio`)

All local clients launch `dropzone-clipper-mcp` over stdio (use `--config "/mnt/storage/QuiK clip/CLIPPING/config.json"` or `DROPZONE_CONFIG` if running outside the repo):

- **Claude Desktop** (`claude_desktop_config.json`):
  ```json
  {
    "mcpServers": {
      "dropzone-clipper": {
        "command": "uv",
        "args": ["--directory", "/mnt/storage/QuiK clip/CLIPPING", "run", "dropzone-clipper-mcp"]
      }
    }
  }
  ```

- **Claude Code**:
  ```bash
  claude mcp add dropzone-clipper -- uv --directory "/mnt/storage/QuiK clip/CLIPPING" run dropzone-clipper-mcp
  ```

- **Cursor** (`.cursor/mcp.json`):
  ```json
  {
    "mcpServers": {
      "dropzone-clipper": {
        "command": "uv",
        "args": ["--directory", "/mnt/storage/QuiK clip/CLIPPING", "run", "dropzone-clipper-mcp"]
      }
    }
  }
  ```

- **VS Code / GitHub Copilot** (`.vscode/mcp.json`):
  ```json
  {
    "servers": {
      "dropzone-clipper": {
        "type": "stdio",
        "command": "uv",
        "args": ["--directory", "/mnt/storage/QuiK clip/CLIPPING", "run", "dropzone-clipper-mcp"]
      }
    }
  }
  ```

- **Windsurf / Cline / Codex CLI / Gemini CLI** (`mcpServers` JSON or TOML equivalent):
  ```json
  {
    "mcpServers": {
      "dropzone-clipper": {
        "command": "uv",
        "args": ["--directory", "/mnt/storage/QuiK clip/CLIPPING", "run", "dropzone-clipper-mcp"]
      }
    }
  }
  ```

- **Hermes** (`~/.hermes/config.yaml`):
  ```yaml
  mcp_servers:
    dropzone-clipper:
      command: uv
      args: ["--directory", "/mnt/storage/QuiK clip/CLIPPING", "run", "dropzone-clipper-mcp"]
  ```

### Remote Streamable HTTP (ChatGPT, Claude.ai, Hosted Agents, SaaS)

Start the HTTP server with Bearer API-key auth and a public base URL so rendered clips include `download_url` links (`/downloads/{filename}`) and `/health` readiness checks:

```bash
export DROPZONE_API_KEYS_JSON='{"dz_live_secret": {"user_id": "creator1", "tier": "pro"}}'
export DROPZONE_PUBLIC_BASE_URL="https://clip.example.com"
uv --directory "/mnt/storage/QuiK clip/CLIPPING" run dropzone-clipper-mcp \
  --transport streamable-http --host 0.0.0.0 --port 8000 --stateless
```

Remote clients connect to `https://clip.example.com/mcp` with header `Authorization: Bearer dz_live_secret` (or `/sse` with `--transport sse`).
