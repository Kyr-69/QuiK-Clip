<!-- mcp-name: io.github.kyrdevv/quik-clip-mcp -->

<p align="center">
  <img src="assets/banner.svg" alt="QuiK-Clip — Automated 16:9 to 9:16 Short-Form Clipper" width="100%" />
</p>

<p align="center">
  <a href="https://pypi.org/project/quik-clip-mcp/"><img src="https://img.shields.io/pypi/v/quik-clip-mcp?style=flat-square&color=FF0033&label=PyPI" alt="PyPI" /></a>
  <a href="https://github.com/kyrdevv/QuiK-Clip/releases/latest"><img src="https://img.shields.io/github/v/release/kyrdevv/QuiK-Clip?style=flat-square&color=18181B&label=Release" alt="Release" /></a>
  <img src="https://img.shields.io/badge/Python-3.12%2B-18181B?style=flat-square&logo=python&logoColor=white" alt="Python 3.12+" />
  <img src="https://img.shields.io/badge/FFmpeg-NVENC%20%C2%B7%20VideoToolbox%20%C2%B7%20AMF%20%C2%B7%20QSV%20%C2%B7%20VAAPI-18181B?style=flat-square&logo=ffmpeg&logoColor=007808" alt="FFmpeg" />
  <img src="https://img.shields.io/badge/YOLOv11-ByteTrack%2060Hz-18181B?style=flat-square&logoColor=white" alt="YOLOv11" />
  <img src="https://img.shields.io/badge/MCP-12%20Tools%20%7C%20FastMCP-9146FF?style=flat-square" alt="MCP Server" />
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-18181B?style=flat-square" alt="License: MIT" /></a>
  <a href="https://github.com/kyrdevv/QuiK-Clip/stargazers"><img src="https://img.shields.io/github/stars/kyrdevv/QuiK-Clip?style=flat-square&logo=github&color=18181B" alt="GitHub Stars" /></a>
</p>

<p align="center">
  <a href="https://quik-clip-rho.vercel.app/"><strong>Live Showcase</strong></a> &nbsp;·&nbsp;
  <a href="#features">Features</a> &nbsp;·&nbsp;
  <a href="#suggested-workflow">Suggested Workflow</a> &nbsp;·&nbsp;
  <a href="#4-clip-styles">4 Clip Styles</a> &nbsp;·&nbsp;
  <a href="#quickstart--cli-reference">Quickstart</a> &nbsp;·&nbsp;
  <a href="#mcp-server">MCP Server</a> &nbsp;·&nbsp;
  <a href="#static-website-web">Website</a> &nbsp;·&nbsp;
  <a href="CHANGELOG.md">Changelog</a>
</p>

<p align="center">
  <a href="https://github.com/kyrdevv/QuiK-Clip/releases/download/showcase-clips/demo-before-after.mp4">
    <img src="https://github.com/kyrdevv/QuiK-Clip/releases/download/showcase-clips/demo.gif" alt="QuiK-Clip Before & After Demo — 16:9 Raw Stream VOD to 9:16 Vertical Short with 60Hz Tracking, Facecam PiP, and Karaoke Captions" width="100%" />
  </a>
  <br />
  <sub><em>16:9 raw stream VOD &rarr; 9:16 post-ready Short in one local command (<a href="https://github.com/kyrdevv/QuiK-Clip/releases/download/showcase-clips/demo-before-after.mp4">watch HD MP4 with audio</a> &nbsp;·&nbsp; <a href="https://quik-clip-rho.vercel.app/">try all 4 styles live</a>).</em></sub>
</p>

<p align="center">
  <strong>A 100% free, local, open-source (MIT) alternative to Powder.gg, OpusClip, and Eklipse — zero watermarks, zero limits, zero monthly fees.</strong>
</p>

**QuiK-Clip v3.3.0** (`quik-clip-mcp` / `dropzone_clipper`) is a packaged local-first and remote-capable automated clipping pipeline (CLI, Local Studio Web UI, OBS replay watcher, and universal FastMCP server) that turns 16:9 videos and livestreams into post-ready **9:16 vertical short-form clips** (`1080x1920@30fps`, `SAR 1:1`, 30s default) with 60 Hz YOLOv11-ByteTrack PCHIP camera tracking, 5 kinetic word-synced `.ass` caption presets, in-clip platform-badged streamer credits, `.srt` subtitle export, 9:16 platform safe zones, audio-peak punch-in zooms, optional silence jump-cutting and procedural DMCA-safe SFX stingers, ducked background audio, Publish Kits (`.cover.jpg`, `.post.txt`, `.srt`, FCPXML 1.10 `.fcpxml`, CMX 3600 `.edl`, `.kit.zip`), parallel rendering (`--workers 1..4`), and cross-platform GPU acceleration (`encoder: "auto"`).

> [!TIP]
> **Live on PyPI — zero clone required:** run `uvx quik-clip-mcp` for the MCP server, or `uv tool install quik-clip-mcp && quik-clip ui` to open the offline dark NLE Studio at `http://127.0.0.1:8765` with interactive drag-to-select facecam preview, live render progress, and 9:16 playback.

> For AI coding agents and cold-start operators, see [AGENTS.md](AGENTS.md), [agents/clippy.md](agents/clippy.md), [skills/quik-clip/SKILL.md](skills/quik-clip/SKILL.md), or the MCP resources `quikclip://guide` and `quikclip://config`.

---

## Features

- **Multi-Signal, Voice Bookmarks & Emote-Weighted Chat Detection** — Combines 1s-bin RMS dBFS & spectral centroid peaks, `faster-whisper` transcripts (`large-v3-turbo` default + Silero VAD), `PySceneDetect` cuts, YouTube most-replayed heatmaps, **emote-weighted bot-filtered chat spikes** (weights hype emotes like `KEKW`, `LUL`, `POG`, `CLUTCH`, `💀`, `🔥` 2.5–3× while filtering bot authors such as `Nightbot`/`StreamElements` and `!commands`), and **voice-triggered `"Clip It!"` bookmarks** (saying *"clip that"*, *"clip it"*, or *"save that"* on stream auto-anchors `[t-24s, t+3.5s]` at top priority). Optionally set `QUIK_CLIP_LLM_BASE_URL` + `QUIK_CLIP_LLM_MODEL` (local Ollama, OpenAI, DeepSeek, or Gemini) to pick complete funny/clutch story arcs and hooks automatically.
- **Clean Cuts, Unlimited Viral Detection & Top-5 Virality Highlighting (0–100)** — Sliding-window scoring (`0.65*mean + 0.35*peak`) snapped to natural sentence boundaries and scene cuts, filler-filtered auto-derived hook headlines, and **unlimited viral clip detection per VOD** by default (`max_clips=0`, `min_virality_score=45.0`) with no artificial cap unless you pass `--top N`. Every clip gets a transparent **Virality Score (0–100)** breakdown (`energy`, `hook`, `chat`, `voice_bookmark`), and the **Top 5** clips (`highlight_top_k=5`) are automatically highlighted over the rest (`highlighted`, `virality_rank`, `badge`, `highlighted_clips`, and gold-highlighted Studio UI cards).
- **2 Main 9:16 Clip Styles (`split` & `blur`) + Optional Layouts & Audio-Peak Punch-In Zooms** — **Smart Split** (`--mode split`, default) pairs a confident stationary corner facecam (35%) with 60 Hz tracked gameplay (65%), and **Cinema Blur** (`--mode blur`) preserves the full 16:9 frame zero-crop as the best and first automatic fallback whenever no confident corner facecam is detected (tighter facecam gating increases `blur`'s fallback rate across `split`, `pip`/`greenscreen`, and experimental `dynamic`, while explicit `--mode dual` still forces 50/50 dual-cam). Also includes rounded dual-bezel Facecam PiP (`--mode pip` / `--mode greenscreen`), 60 Hz YOLOv11n + ByteTrack PCHIP Auto-Follow (`--mode track`), automatic HDR10/HLG-to-SDR BT.709 tonemapping, and **audio-peak punch-in zooms** (`--punch-zoom` / `--no-punch-zoom`) delivering smooth single-pass cosine `sendcmd` zoom pulses (`1.0x -> 1.14x`) on energy spikes.
- **Kinetic ASS Captions, Power-Word Emphasis & 9:16 Platform Safe Zones** — 5 pause/punctuation-aware word-synced `.ass` karaoke presets (`--caption-style`: `wordpop`, `hormozi`, `mrbeast`, `minimal`, `neon`) using bundled `Fira Sans` with **kinetic word bounce** (active-word scale pop) and **power-word emphasis** (contrasting accent color on numbers, exclamations, and power words), **9:16 platform safe zones** (`--safe-zone universal|tiktok|shorts|reels|none`) protecting hooks, captions, and facecam PiP from TikTok/Reels/Shorts UI bars, plus optional HyperFrames GSAP transparent VP9 hook overlays.
- **Local Studio Web UI (`quik-clip ui`)** — Offline dark NLE workbench on `127.0.0.1:8765` with URL/local picker, interactive drag-to-select facecam box preview, **interactive Safe-Zone dead-zone overlay toggle**, Virality Score breakdown cards (gold Top-5 highlights), per-clip **Tweak & Re-Render** (`/api/rerender`), inline **Audio QA** (`/api/inspect-audio`), live progress, 9:16 playback, and Publish Kit downloads.
- **OBS Replay Buffer Auto-Clipper (`quik-clip watch`)** — Watches your replay folder (e.g. `quik-clip watch ~/Videos/Replays`) and auto-renders 9:16 clips + Publish Kits in the background whenever you save a replay.
- **Clip Polish, Configurable Post Copy, NLE Publish Kits & DMCA-Safe Mastering** — Optional `--trim-silence` dead-air jump-cutting with synced caption remapping, optional `--proofread-captions` LLM proofreading for low-confidence Whisper words, procedural DMCA-safe `--sfx` hook/punch-zoom stingers (`subtle`/`punchy`), and thread-safe `--workers 1..4` parallel rendering. Publish Kits bundle `.cover.jpg`, configurable `.post.txt` copy (**hook/title, post description, extensible extra lines for CTAs/links/socials/sponsors, streamer credit, music credit, and hashtags** with `{hook}`/`{credit}`/`{platform}`/`{handle}` placeholders), `.srt` subtitles, **FCPXML 1.10** (`.fcpxml`), and clip-relative **CMX 3600 EDL** (`.edl`) timelines for DaVinci Resolve, Final Cut Pro, and Premiere Pro — paired with 6 sidechain-ducked DMCA-safe audio presets (`anoisesrc` ambient fallback, `CATALOG.json` attribution credits in `{stem}.meta.json`, true 2-pass `-14 LUFS` `48 kHz` AAC mastering).
- **Cross-Platform HW Acceleration & Universal MCP** — `encoder: "auto"` and `device: "auto"` run live FFmpeg HW encoder probes for NVIDIA NVENC/CUDA, Apple Silicon VideoToolbox/MPS, AMD AMF/VAAPI, Intel QSV, and CPU `libx264`/`int8` fallback, backed by a FastMCP server (`stdio`, `streamable-http`, `sse`), SQLite WAL job queueing, optional Bearer API-key user isolation, and `quik-clip clean` scratch cache pruning.

---

## Suggested Workflow

**VOD URL → AI Agent → 9:16 Publish Kits** — QuiK-Clip never requires downloading a full multi-GB stream upfront.

### Step 1 — Send a VOD link to your AI agent (or CLI)

- **Twitch VODs *(Recommended for best clip detection)*** — `https://www.twitch.tv/videos/<vod_id>`
  QuiK-Clip automatically fetches full timestamped chat replay via `TwitchDownloaderCLI` (`.chat.json`), unlocking emote-weighted (**2.5–3×** hype emotes like `KEKW`, `LUL`, `POG`, `CLUTCH`, `💀`, `🔥`), bot-filtered (`Nightbot`, `StreamElements`, `!commands`) chat-spike scoring (`--chat` / `--chat-only`) alongside Silero VAD audio energy, `faster-whisper` transcripts, and `"Clip It!"` voice bookmarks.
- **YouTube VODs *(Also supported)*** — `https://www.youtube.com/watch?v=<id>`
  `probe_url_metadata()` reads YouTube Most-Replayed heatmaps and automatically activates the **zero-OOM heatmap fast-path** on long VODs (`>1h` without live chat, or `>2h` with a heatmap) without downloading multi-GB video upfront, falling back to lightweight audio + `live_chat`/subs + `--download-sections` slicing when needed. *Note: YouTube VODs frequently lack downloadable live chat replay, which is why Twitch VODs yield stronger chat-spike accuracy.*

### Step 2 — AI inspects & detects highlights first

Send a single prompt in **Claude Code, Cursor, Codex, or Hermes** with `quik-clip-mcp` attached:

> *"Scan `https://www.twitch.tv/videos/2458193012` for viral highlights first, show me the Top 5 ranked moments, then render them in Smart Split with `hormozi` captions and Publish Kits."*

Your AI agent runs the lightweight inspection chain first:

1. `check_health()` — verifies GPU/HW encoder (`NVENC`, `VideoToolbox`, `AMF`, `QSV`, `VAAPI`, or CPU fallback) and required tools.
2. `detect_highlights(source)` — pulls lightweight audio + chat (or YouTube heatmap metadata), scores every window (**0–100 Virality Score**), discovers unlimited viral candidates (`>= 45.0`), and flags the **Top 5** (`highlighted_clips`, `virality_rank`, `badge`).

### Step 3 — AI downloads only winning slices & renders 9:16 Publish Kits

1. `submit_clip_job(source, mode="split", export_kits=true)` *(or `render_segment(source, start, end, ...)` for specific approved windows)* downloads **only** the winning 1080p60 timestamp ranges (`yt-dlp --download-sections --force-keyframes-at-cuts`) and renders 9:16 vertical clips in Smart Split (auto-falling back cleanly to Cinema Blur when no confident stationary corner facecam is detected) with 60 Hz YOLOv11-ByteTrack panning, platform safe zones, kinetic `.ass` captions, and `-14 LUFS` sidechain-ducked audio.
2. Polls `get_job_status(job_id)` until terminal, optionally runs `inspect_audio()` QA (local `stdio`), and delivers `.mp4`, `.cover.jpg`, `.post.txt`, `.srt`, `.fcpxml`, `.edl`, and `.kit.zip`.

**CLI equivalent** *(preview first anytime with `quik-clip detect "<url>" --json`)*:

```bash
# Twitch VOD (auto-fetches .chat.json via TwitchDownloaderCLI + slices winning windows only)
quik-clip run "https://www.twitch.tv/videos/<vod_id>" --mode split --caption-style hormozi --export-kits

# YouTube VOD (auto-uses zero-OOM Most-Replayed heatmap fast-path on long VODs + slices winners only)
quik-clip run "https://www.youtube.com/watch?v=<id>" --mode split --caption-style wordpop --export-kits
```

---

## 4 Clip Styles

**Smart Split (`split`, default)** and **Cinema Blur (`blur`, primary fallback)** are the two main vertical modes. Tighter stationary corner facecam gating increases `blur`'s automatic fallback rate whenever a confident corner webcam is not detected.

| Style | CLI Flag | Layout | Best For |
| --- | --- | --- | --- |
| **Smart Split** *(default · main)* | `--mode split` *(explicit `--mode dual` forces 50/50)* | Stacks a confident stationary corner facecam top (35%) over 60 Hz tracked gameplay bottom (65%), and auto-falls back cleanly to `blur` when no confident corner cam is detected (pass `--mode dual` to force a 50/50 side-by-side dual-cam vertical stack) | Gaming streams, reaction VODs, horror games, commentary (explicit `dual` for podcasts, interviews, co-op streams) |
| **Cinema Blur** *(main · primary fallback)* | `--mode blur` | Full 16:9 frame centered sharp over a darkened blurred 9:16 backdrop (zero crop) — the best and first automatic fallback for `split`, `pip`/`greenscreen`, and `dynamic` when no confident corner facecam is found | IRL / wide full-HUD moments, esports plays, non-facecam clips, slides, cinematic clips where cropping loses context |
| **Facecam PiP** | `--mode pip` / `--mode greenscreen` | Rounded dual-bezel facecam PiP over 60 Hz YOLOv11-tracked vertical gameplay (auto-falls back to `blur` if no confident stationary corner facecam is found) | Gameplay + corner facecam streams when you prefer a floating PiP overlay over split stack |
| **Auto-Follow** | `--mode track` | 60 Hz YOLOv11n + ByteTrack PCHIP smooth virtual camera with deadzone, challenger hysteresis, and hard-cut resets | IRL VODs, vlogs, tutorials, or when the facecam/person is the main entertainment (stunts, walking, reactions) |

> **Experimental mid-clip style switching (`--mode dynamic` — Dynamic Cut):** starts in rounded facecam PiP, cuts to fullscreen facecam on automatic reaction/stunt spikes or explicit timestamps (`--layout-cuts '0:pip,11.5:fullscreen,16.5:pip'`), and cuts back to PiP; auto-falls back to `blur` when no confident stationary corner facecam is found (best for reaction spikes, backflips, chair jumps, and mid-clip IRL stunts; resolved windows are persisted under `layout_segments` in `{stem}.meta.json`).

---

## Pipeline & Core Modules

```text
Source (MP4 / URL / OBS Watch) ──► CLI / Studio UI / FastMCP + SQLite Queue (mcp_server.py / queue.py)
  └─► 1. Config & Orchestration (config.py / pipeline.py) — 9-section config.json + auto HW/device detection
  └─► 2. Signals (signals.py)          — ffprobe, yt-dlp, faster-whisper, RMS/centroid, PySceneDetect, heatmap, emote-weighted chat
  └─► 3. Selection (selector.py)       — sliding window (0.65*mean + 0.35*peak), voice bookmarks, chat spikes, Virality Score (0–100), optional LLM arcs
  └─► 4. Reframe (reframe.py)          — 4 core layouts (+ experimental dynamic), 60Hz YOLOv11-ByteTrack PCHIP, safe-zone clamping, cosine sendcmd punch-in zooms
  └─► 5. Render (render.py)            — 5 kinetic .ass presets (word bounce + power-word accent), BG ducking/anoisesrc, auto HW encode, .meta.json
```

### Core Modules

| Path | Responsibility |
| --- | --- |
| [CHANGELOG.md](CHANGELOG.md) | Release notes for QuiK-Clip v3.3.0, v3.2.0, and v3.0.0 |
| [AGENTS.md](AGENTS.md) | Concise cold-start reference for AI coding agents (module map, run/verify commands, hard invariants) |
| [agents/clippy.md](agents/clippy.md) | Portable Clippy specialist agent (9:16 clipping workflow, framing/audio guardrails, visual/technical QA checklist) |
| [server.json](server.json) / [.mcp.json](.mcp.json) | Official MCP Registry manifest (`io.github.kyrdevv/quik-clip-mcp`) and zero-clone `uvx quik-clip-mcp` config |
| [skills/quik-clip/SKILL.md](skills/quik-clip/SKILL.md) | Bundled agent skill + Claude Code / Codex plugin marketplace manifests (`.claude-plugin/plugin.json`) |
| [Dockerfile](Dockerfile) | Slim self-hosted container running `quik-clip-mcp` over Streamable HTTP with `/health` |
| [config.example.json](config.example.json) | 9-section config template (`detection`, `asr`, `captions`, `reframe`, `bg_music`, `render`, `queue`, `paths`, `server`) |
| [assets/music/CATALOG.json](assets/music/CATALOG.json) | DMCA-safe music pack attribution catalog (also bundled in wheel `data/music/`) |
| [clip.py](clip.py) | Repo-root CLI wrapper calling `dropzone_clipper:main` (`check`, `ingest`, `detect`, `run`, `outputs`, `clean`, `ui`, `watch`, `inspect-audio`, `mcp`) |
| [src/dropzone_clipper/__init__.py](src/dropzone_clipper/__init__.py) | `quik-clip` CLI (`check`, `ingest`, `detect`, `run`, `outputs`, `clean`, `ui`, `watch`, `inspect-audio`, `mcp`, `--caption-style`, `--json`, `--version`, `--export-kits`, `--fresh`) |
| [src/dropzone_clipper/paths.py](src/dropzone_clipper/paths.py) | Relocatable `QUIK_CLIP_HOME` / XDG data + model cache + `importlib.resources` bundled fonts/catalog resolver |
| [src/dropzone_clipper/resume.py](src/dropzone_clipper/resume.py) | `pipeline_stamp.json` stage-artifact resume and `--fresh` cache invalidation |
| [src/dropzone_clipper/publish_kit.py](src/dropzone_clipper/publish_kit.py) | Cover frame (`.cover.jpg`), post copy (`.post.txt`), `.srt` subtitles, FCPXML 1.10 (`.fcpxml`), CMX 3600 EDL (`.edl`), and Publish Kit (`.kit.zip`) generator |
| [src/dropzone_clipper/clip_polish.py](src/dropzone_clipper/clip_polish.py) | SubRip (`.srt`) sidecar export, optional LLM low-confidence caption proofreading (`--proofread-captions`), and `--trim-silence` jump-cutting with synced word remapping |
| [src/dropzone_clipper/sfx.py](src/dropzone_clipper/sfx.py) | Procedural DMCA-safe FFmpeg SFX stinger generator (`subtle` / `punchy` / `none`) for hook & punch-zoom impacts |
| [src/dropzone_clipper/config.py](src/dropzone_clipper/config.py) | Frozen `Config` dataclass, JSON loader, `apply_overrides()`, `encoder: "auto"` / `device: "auto"`, `resolve_bg_music_config()`, `QUIK_CLIP_API_KEYS_JSON` (legacy `DROPZONE_*` supported) |
| [src/dropzone_clipper/pipeline.py](src/dropzone_clipper/pipeline.py) | Stdout-clean orchestration (`check_environment`, `detect_highlights`, `render_segment`, `run_pipeline`, progress/cancel callbacks) |
| [src/dropzone_clipper/signals.py](src/dropzone_clipper/signals.py) | `ffprobe`, `yt-dlp` ingest & duration probe, 16 kHz WAV extraction, RMS/centroid bins, PySceneDetect, `faster-whisper` ASR, heatmap & chat parsers |
| [src/dropzone_clipper/selector.py](src/dropzone_clipper/selector.py) | `score_windows()`, `select_chat_spike_windows()`, optional LLM story-arc selection (`QUIK_CLIP_LLM_*`), cut/speech snapping, filler-filtered `derive_hook_text()` |
| [src/dropzone_clipper/reframe.py](src/dropzone_clipper/reframe.py) | 2 main vertical layouts (`split` default + `blur` primary fallback) plus `pip`/`greenscreen`, `track`, explicit `dual`, and experimental `dynamic`; tighter stationary corner facecam gating -> `blur` fallback, 60 Hz YOLOv11n + ByteTrack PCHIP panning, studio rounded dual-bezel PiP |
| [src/dropzone_clipper/render.py](src/dropzone_clipper/render.py) | 5 `.ass` caption presets, HyperFrames VP9 overlay runner, BG music + `anoisesrc` + EQ/ducking/loudnorm/limiter filtergraph, cross-platform HW encode (`encoder: "auto"`), `.meta.json` |
| [src/dropzone_clipper/queue.py](src/dropzone_clipper/queue.py) | SQLite WAL `JobQueue`, bounded `ThreadPoolExecutor`, stage/ETA/`poll_after_sec`, `cancel_job` subprocess kill, `partial`/`interrupted` recovery |
| [src/dropzone_clipper/mcp_server.py](src/dropzone_clipper/mcp_server.py) | Universal FastMCP server (`stdio`, `streamable-http`, `sse`), 12 tools (including `inspect_audio`), 4 resources, 3 prompts, Bearer auth, `/health` & `/downloads/{filename}` |
| [hyperframes/compositions/hook-banner.html](hyperframes/compositions/hook-banner.html) | Animated top hook pill (0–4s) + persistent `@handle` watermark driven by GSAP |

---

## Quickstart & CLI Reference

### 1. Install (Live on PyPI)

Requires **Python 3.12+**, **[uv](https://docs.astral.sh/uv/)**, and **FFmpeg** on `PATH`. Cross-platform HW acceleration (`encoder: "auto"`, `device: "auto"`) auto-detects **NVIDIA NVENC/CUDA**, **Apple Silicon VideoToolbox/MPS**, **AMD AMF/VAAPI**, **Intel QSV**, and falls back cleanly to CPU `libx264`/`int8`.

```bash
# 1-line zero-clone MCP server (live on PyPI)
uvx quik-clip-mcp

# Or install the CLI, Studio UI, OBS watcher, and MCP server globally
uv tool install quik-clip-mcp

# Verify GPU/HW encoders, FFmpeg, YOLOv11, faster-whisper, and CLI tools
quik-clip check

# Launch the offline Local Studio Web UI (http://127.0.0.1:8765)
quik-clip ui

# Watch OBS Replay Buffer saves and auto-render 9:16 clips + Publish Kits
quik-clip watch ~/Videos/Replays --mode split --export-kits

# Prune stale work_dir scratch files (preserves SQLite jobs DB & watcher state)
quik-clip clean --max-age-days 7 --dry-run
```

<details>
<summary>Install from source (development)</summary>

```bash
git clone https://github.com/kyrdevv/QuiK-Clip.git
cd QuiK-Clip
uv sync
cp config.example.json config.json   # optional local overrides (gitignored)
uv run python clip.py check
uv run pytest -v
```

</details>

### 2. Render Vertical Clips

Defaults from `config.json`: **30s**, `1080x1920@30fps`, `mode=split` (auto-falls back to `blur` when no confident stationary corner facecam is detected), `caption_style=wordpop`, `max_clips=0` (unlimited viral clips above `min_virality_score=45.0`, with Top 5 highlighted via `highlight_top_k=5`), `bg_preset=chill_ukulele`, `encoder=auto`, `device=auto`.

```bash
# Quick run on a local recording or YouTube/Twitch URL (renders all viral clips above score 45; Top 5 highlighted)
quik-clip run input.mp4 --mode split --caption-style hormozi --bg-preset cozy_lofi --export-kits

# Experimental mid-clip style switching (auto spike cuts, or manual timestamps via --layout-cuts)
quik-clip run input.mp4 --mode dynamic --layout-cuts '0:pip,11.5:fullscreen,16.5:pip' --export-kits

# Full studio options
quik-clip run input.mp4 \
  --mode split \
  --caption-style mrbeast \
  --bg-preset cozy_lofi \
  --whisper small \
  --overlay hyperframes \
  --handle '@dropzoneclips' \
  --len 30 \
  --top 3 \
  --export-kits \
  --output-dir output

# Optional: enable LLM story-arc highlight selection (Ollama, OpenAI, DeepSeek, Gemini)
export QUIK_CLIP_LLM_BASE_URL="http://127.0.0.1:11434/v1"
export QUIK_CLIP_LLM_MODEL="qwen2.5:14b"
# export QUIK_CLIP_LLM_API_KEY="sk-..."   # required for hosted endpoints
quik-clip run input.mp4 --mode split --export-kits
```

### Key Flags (`quik-clip run`)

| Flag | Default (`config.json`) | Purpose |
| --- | --- | --- |
| `--config` | `./config.json` | Optional path to a custom config JSON |
| `--mode` | `split` | Main modes: `split` (default; corner-cam + tracked gameplay, auto-falls back to `blur`) & `blur` (zero-crop primary fallback); plus `pip` / `greenscreen`, `track`, explicit `dual` (forces 50/50 dual-cam), and experimental `dynamic` (`pip`/`dynamic` also fall back to `blur`) |
| `--layout-cuts` | `""` | Optional manual mid-clip cuts for experimental `--mode dynamic` (e.g. `0:pip,11.5:fullscreen,16.5:pip`) |
| `--caption-style` | `wordpop` | `.ass` caption preset with kinetic word bounce & power-word accent: `wordpop`, `hormozi`, `mrbeast`, `minimal`, `neon` |
| `--safe-zone` | `universal` | 9:16 platform safe zone (`universal`, `tiktok`, `shorts`, `reels`, `none`) keeping hooks, captions, and facecam PiP clear of UI bars |
| `--punch-zoom` / `--no-punch-zoom` | `true` | Toggle smooth single-pass cosine `sendcmd` punch-in zooms (`1.0x -> 1.14x`) on audio energy spikes |
| `--cam-box` | `""` | Manual webcam crop `x,y,w,h` for `pip`/`greenscreen`/`split`/`dynamic` (auto-detected if omitted) |
| `--section` | `""` | Optional `yt-dlp --download-sections` range (e.g. `*815-850`) |
| `--len` | `30.0` | Target clip duration in seconds |
| `--top` | `0` (unlimited) | Max non-overlapping clips to render; `0` = unlimited viral clips above `min_virality_score` (`45.0`), with Top 5 highlighted (`highlight_top_k=5`) |
| `--fps` | `30` | Output constant frame rate |
| `--whisper` | `large-v3-turbo` | `faster-whisper` model (`tiny`, `base`, `small`, `medium`, `large-v3-turbo`) |
| `--hook` | `""` | Top hook banner text (auto-derived from clip speech or LLM if omitted) |
| `--overlay` | `none` | `none` or `hyperframes` (animated VP9 WebM hook pill + watermark) |
| `--handle` | `@dropzoneclips` | Creator watermark handle for HyperFrames |
| `--bg-preset` | `chill_ukulele` | DMCA-safe BG preset (`chill_ukulele`, `cozy_lofi`, `ambient_brown`, `ambient_rain`, `comedy_gaming`, `dreamy_ambient`) |
| `--no-bg-music` | `false` | Disable background music and `anoisesrc` ambient fallback |
| `--no-asr` | `false` | Skip Whisper transcription and burned-in captions |
| `--no-srt` | `false` | Disable SubRip (`.srt`) sidecar subtitle export (`export_srt=true` by default; bundled in Publish Kits) |
| `--credit` | `""` (auto) | Override in-clip streamer credit badge text (auto-detected from VOD/chat metadata by default; also written to `.post.txt`) |
| `--credit-platform` | `auto` | Streamer credit vector badge icon: `auto`, `youtube`, `twitch`, `kick`, or `none` |
| `--no-credit` | `false` | Disable the in-clip streamer credit badge |
| `--proofread-captions` | `false` | Run optional LLM proofreading on low-confidence Whisper words (requires `QUIK_CLIP_LLM_*`) |
| `--trim-silence` | `false` | Jump-cut dead-air pauses with synchronized word/caption timestamp remapping |
| `--sfx` / `--sfx-preset` | `false` / `subtle` | Enable procedural DMCA-safe hook & punch-zoom audio stingers (`subtle`, `punchy`, `none`) |
| `--workers` | `1` | Parallel clip render workers (`1..4`) |
| `--trim-idle` | `false` | Strip static idle frames first via `auto-editor` |
| `--chat` | `""` | Path to TwitchDownloader chat JSON or `yt-dlp` `.live_chat.json` (emote-weighted 2.5–3×, bot & `!command` filtered) |
| `--chat-only` | `false` | Select clips directly from chat spikes without scanning full VOD |
| `--chat-bin` | `10.0` | Chat spike bin width in seconds |
| `--pre-roll` | `20.0` | Seconds before chat spike to start clip |
| `--export-kits` | `false` | Generate `.cover.jpg`, `.post.txt` (hook, description, extra lines, credits, hashtags), `.srt`, `.fcpxml`, `.edl`, and `.kit.zip` Publish Kits |
| `--fresh` | `false` | Bypass cached signal/stamp files and re-analyze from scratch |
| `--work-dir` | `./work` | Intermediate `.wav`, `.ass`, `.sendcmd`, `.webm`, and signal cache directory |
| `--output-dir` | `./output` | Destination folder for final MP4s, `.meta.json` sidecars, and Publish Kits |

### Configurable Post Copy (`.post.txt` & Delivery Copy)

Every Publish Kit `.post.txt` (and clip delivery block) renders in order: **hook/title**, optional **post description** (`render.post_description`), any number of **extra lines** (`render.post_extra_lines` — CTAs, channel links, socials, promo codes, sponsors, etc.), **streamer credit** (`Credit: <name> (<Platform>)`), **music credit**, and **hashtags** (`render.default_hashtags`, capped by `render.max_hashtags`, default `4`). Both `post_description` and `post_extra_lines` support `{hook}`, `{credit}`, `{platform}`, and `{handle}` placeholders (unknown braces stay literal).

Set defaults in `config.json` (`render.*`) or override per call via MCP `overrides`:

```json
{
  "render": {
    "post_description": "Best moment from {credit} live on {platform}!",
    "post_extra_lines": [
      "Follow {handle} for daily clips",
      "Full VOD on {platform}"
    ],
    "default_hashtags": ["#shorts", "#gaming", "#clips"],
    "max_hashtags": 4
  }
}
```

### Manual Long-VOD Slicing (`yt-dlp` Power-User Recipe)

`quik-clip detect` and `quik-clip run` already automate lightweight audio/chat ingest, the YouTube heatmap fast-path, and section-only downloads (see [Suggested Workflow](#suggested-workflow)). If you want manual control over individual `yt-dlp` slices before rendering:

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

### Exposed Tools (12), Resources (4) & Prompts (3)

| Tool | Access | Description |
| --- | --- | --- |
| `get_version()` | Read | Returns installed `quik-clip-mcp` version, install mode (`repo`/`package`), and data/cache roots |
| `check_health()` | Read | Verifies GPU/HW encoders (NVENC, VideoToolbox, AMF, QSV, VAAPI), PyTorch, FFmpeg, `yt-dlp`, `faster-whisper`, model cache, and binary readiness |
| `get_config()` | Read | Returns the active 9-section config dict with `server.api_keys` redacted |
| `list_styles()` | Read | Lists all 4 core vertical layout modes (+ experimental `dynamic`), 5 caption presets, and 6 DMCA-safe background audio presets |
| `list_recordings(directory?, limit?, since_hours?)` | Read | Scans local OBS/recording folder newest-first (local `stdio` only; disabled for remote HTTP callers) |
| `detect_highlights(source, overrides?)` | Read | Previews ranked `[start, end]` highlight candidates with Virality Score (0–100) breakdown (`energy`, `hook`, `chat`, `voice_bookmark`) without rendering |
| `submit_clip_job(source, ..., export_kits?, fresh?)` | Write | Enqueues an async multi-clip render job in the SQLite WAL queue with progress & cancellation |
| `get_job_status(job_id, export_kits?)` | Read | Polls `status`, `stage`, `progress`, `eta_sec`, `poll_after_sec`, rendered clips, and optional Publish Kits |
| `cancel_job(job_id)` | Write | Safely terminates active FFmpeg/`yt-dlp` subprocesses and keeps already-rendered clips |
| `list_jobs(user_id?, limit?)` | Read | Lists recent jobs (scoped to caller on remote HTTP) |
| `render_segment(source, start, end, ..., export_kits?)` | Write | Synchronously renders one exact `[start, end]` clip with optional Publish Kit |
| `inspect_audio(source, start?, duration?, transcribe?, low_conf_threshold?)` | Read | Decodes stream specs, EBU R128 LUFS/true-peak loudness, Silero VAD speech map, and low-confidence ASR words (local `stdio` only) |

- **Resources**: `quikclip://guide`, `quikclip://config` (plus `dropzone://guide` and `dropzone://config` aliases).
- **Prompts**: `clip_gaming_vod`, `clip_chat_spikes`, `batch_clip_folder`.
- **HTTP Routes**: `GET /health` and `GET /downloads/{filename}` (`.mp4`, `.json`, `.jpg`, `.zip`, `.srt`, `.edl`, `.fcpxml`, `.post.txt` only, Bearer-protected when API keys are configured).

### Zero-Clone Install (`uvx` / PyPI)

```bash
# Run MCP server directly from PyPI with uvx
uvx quik-clip-mcp

# Or install CLI + Studio UI + OBS watcher + MCP globally
uv tool install quik-clip-mcp   # or: pip install quik-clip-mcp
quik-clip --version
quik-clip check --json
quik-clip ui
quik-clip watch ~/Videos/Replays --mode split --export-kits
quik-clip run input.mp4 --mode split --caption-style wordpop --export-kits --json
quik-clip mcp

# Claude Code
claude mcp add quik-clip -- uvx quik-clip-mcp
```

### Local Clients (`stdio`)

Run zero-clone with `uvx quik-clip-mcp`, or from a local checkout with `uv run dropzone-clipper-mcp` (pass `--config /path/to/config.json` or `QUIK_CLIP_CONFIG` when launching from outside the repo):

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

Start the HTTP server with Bearer API-key auth and a public base URL so clips return authenticated `/downloads/{filename}` links (remote authenticated callers are restricted to `http(s)` URLs and isolated per user):

```bash
export QUIK_CLIP_API_KEYS_JSON='{"qc_live_secret": {"user_id": "creator1"}}'
export QUIK_CLIP_PUBLIC_BASE_URL="https://clip.example.com"

uvx quik-clip-mcp \
  --transport streamable-http \
  --host 0.0.0.0 \
  --port 8000 \
  --stateless
```

> Legacy `DROPZONE_*` environment variables (`DROPZONE_API_KEYS_JSON`, `DROPZONE_PUBLIC_BASE_URL`, `DROPZONE_CONFIG`) remain supported for backwards compatibility.

Connect remote MCP clients to `https://clip.example.com/mcp` with header `Authorization: Bearer <token>` (or `/sse` with `--transport sse`).

---

## Static Website (`web/`)

Live interactive 4-style studio showcase: **[https://quik-clip-rho.vercel.app/](https://quik-clip-rho.vercel.app/)** (deployed on Vercel; HQ 1080x1920@30fps showcase clips stream from the [`showcase-clips`](https://github.com/kyrdevv/QuiK-Clip/releases/tag/showcase-clips) GitHub Release so `git clone` stays lightweight).

The React 19 + Vite + Tailwind CSS v4 + TypeScript source lives in [`web/`](web/):

```bash
cd web
npm install
npm run dev     # Local dev server
npm run build   # Type-check & production build -> web/dist/
```

- **Deploy (Vercel / Cloudflare Pages)**: Set **Root Directory** to `web`, **Build Command** to `npm run build`, and **Output Directory** to `dist`.

---

## Privacy

QuiK-Clip runs **100% locally** with **zero telemetry, analytics, or user tracking**. Network requests only occur when you pass a remote URL to `yt-dlp`, download Whisper/YOLO weights on first run, or explicitly opt into `QUIK_CLIP_LLM_BASE_URL` for LLM story-arc highlight selection and hook polishing.

---

## Credits & Acknowledgments

QuiK-Clip builds on and draws inspiration from these open-source projects:

- **Packaging & MCP Inspiration**: [AutoClip](https://github.com/zhouxiaoka/autoclip) (`zhouxiaoka/autoclip`) — inspired `uvx` / MCP Registry packaging (`server.json`, `.mcp.json`), stage-stamp resume (`pipeline_stamp.json`), async `cancel_job` / `poll_after_sec` lifecycle, local recording discovery, and Publish Kits / CMX 3600 EDL exports.
- **Core Pipeline**: [FFmpeg](https://ffmpeg.org/), [Ultralytics YOLOv11](https://github.com/ultralytics/ultralytics), [faster-whisper](https://github.com/SYSTRAN/faster-whisper), [PySceneDetect](https://github.com/Breakthrough/PySceneDetect), [yt-dlp](https://github.com/yt-dlp/yt-dlp), [auto-editor](https://github.com/WyattBlue/auto-editor), [TwitchDownloader](https://github.com/lay295/TwitchDownloader), [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk), and [HyperFrames](https://www.npmjs.com/package/hyperframes).
- **Web UI & Design**: [React Bits](https://github.com/DavidHDev/react-bits) (`SoftAurora`, `BorderGlow`, `BlurText`, `GlareHover`, `DotGrid`, `RotatingText`, `SpotlightCard`, `DecryptedText`, `ClickSpark`), [Lucide](https://lucide.dev/), **Hallmark**, [unslop](https://heydamir.design/unslop) by Damir Sokolovsky (`@heydamir`, CC BY 4.0), and design inspiration from [Horizon](https://playhorizon.dev/) (`playhorizon.dev`).
- **Fonts & Audio Attribution**: [Fira Sans](https://github.com/mozilla/Fira) & [Noto Sans](https://github.com/notofonts/noto-fonts) (OFL), plus DMCA-safe attribution templates for StreamBeats, Lukrembo, massobeats, and Kevin MacLeod (Incompetech) in [`assets/music/CATALOG.json`](assets/music/CATALOG.json).

---

## License

Released under the [MIT License](LICENSE) — Copyright (c) 2026 kyrdevv.

