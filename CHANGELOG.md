# Changelog

All notable changes to **QuiK-Clip** (`quik-clip-mcp` / `dropzone_clipper`) are documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and [Semantic Versioning](https://semver.org/).

## [Unreleased] — v3.3.0 Roadmap

### Planned
- **Chat-Driven Clip Detection Overhaul**: perfecting highlight/clip detection via chat signals — higher-precision emote/burst spike modeling, tighter Twitch chat replay integration, smarter pre-roll/payoff boundary snapping from chat reaction curves, and deeper chat-to-speech/audio fusion.
- **Twitch-First VOD Recommendation**: documented why Twitch VODs yield the strongest automated highlight detection thanks to full downloadable timestamped chat logs (`TwitchDownloaderCLI` `.chat.json`).

## [3.2.0] - 2026-12-06

### Added
- **Clip Polish & Retention (`clip_polish.py`, `sfx.py`)**:
  - `--trim-silence` dead-air jump-cutting with synchronized word and caption timestamp remapping.
  - SubRip (`.srt`) subtitle sidecar export enabled by default (`export_srt=True`, opt out via `--no-srt`), automatically bundled into Publish Kits (`.kit.zip`) and served via MCP `/downloads/`.
  - Optional `--proofread-captions` (`llm_proofread=False` default) LLM proofreading for low-confidence `faster-whisper` words using `QUIK_CLIP_LLM_*`.
  - Procedural DMCA-safe audio stingers (`--sfx`, `--sfx-preset subtle|punchy|none`; `sfx_enabled=False` default) triggered on hook intros and punch-in zooms with zero external assets.
- **Performance & Local Studio UX (`ui_server.py`, `pipeline.py`)**:
  - Thread-safe parallel clip rendering via `--workers 1..4` (`render_workers=1` default).
  - Local Studio Web UI per-clip **Tweak & Re-Render** (`POST /api/rerender`), inline **Audio QA** (`POST /api/inspect-audio`), and v3.2 advanced controls.
- **Audio QA, ASR Hotwords & Logo Protection (`audio_decode.py`, `signals.py`, `reframe.py`)**:
  - `quik-clip inspect-audio` CLI subcommand and `inspect_audio` MCP tool (**12 MCP tools** total) reporting `ffprobe` stream specs, EBU R128 LUFS/true-peak dynamics, Silero VAD speech/silence maps, and low-confidence ASR words.
  - Silero VAD speech ratio scoring and metadata/chat/OCR hotword glossary harvesting (`--hotwords`, `--no-ocr-vocab`).
  - Automatic static streamer logo detection and logo-safe crop framing (`--logo-box`, `--no-logo-protect`).
- **Experimental Mid-Clip Style Switching**:
  - `--mode dynamic` with auto reaction/stunt spike cuts or manual `--layout-cuts` for single-pass PiP ↔ fullscreen facecam cuts, persisted under `layout_segments` in `{stem}.meta.json`.

### Changed
- **Smart Split + Dual Merge**: merged `dual` into `split` (`build_smart_split_filter`: corner facecam top + tracked gameplay bottom, or automatic 50/50 side-by-side dual-cam fallback when no corner cam is found; legacy `--mode dual` alias preserved) with divider-aware `.ass` hook alignment (`35%` vs `50%`).
- **Unlimited Viral Detection + Top-5 Highlighting**: defaulted `max_clips=0` (`min_virality_score=45.0`) so full VODs surface all viral candidates without an artificial cap, automatically highlighting the Top 5 by Virality Score (`highlight_top_k=5`, `highlighted`, `virality_rank`, `badge`, `highlighted_clips`, and gold Studio UI cards).

## [3.0.0]

### Added
- Packaged PyPI & MCP Registry release (`quik-clip-mcp` / `uvx quik-clip-mcp`) with CLI (`quik-clip`), offline dark NLE Local Studio Web UI (`quik-clip ui`), OBS Replay Buffer auto-clipper (`quik-clip watch`), and FastMCP server (`stdio`, `streamable-http`, `sse`) with SQLite WAL job queue and Bearer API-key user isolation.
- Single-pass PNG-masked rounded dual-bezel facecam PiP (`--mode pip` / `--mode greenscreen`), 60 Hz YOLOv11n-ByteTrack PCHIP tracking, HDR10/HLG-to-SDR BT.709 tonemapping, 9:16 platform safe zones (`--safe-zone`), and cosine `sendcmd` audio-peak punch-in zooms (`--punch-zoom`).
- 5 kinetic word-synced `.ass` caption presets (`wordpop`, `hormozi`, `mrbeast`, `minimal`, `neon`), voice-triggered `"Clip It!"` bookmarks, emote-weighted bot-filtered chat spikes, optional LLM story-arc selection, 2-pass linear `-14 LUFS` DMCA-safe ducked audio (`CATALOG.json` + `anoisesrc` fallback), cross-platform `encoder: "auto"` / `device: "auto"` probing, and FCPXML 1.10 + CMX 3600 EDL Publish Kits (`.kit.zip`).
