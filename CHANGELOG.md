# Changelog

All notable changes to **QuiK-Clip** (`quik-clip-mcp` / `dropzone_clipper`) are documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and [Semantic Versioning](https://semver.org/).

## [3.3.0] - 2026-12-07

### Added
- **TwitchDownloaderCLI Chat Virality Detection & Fast-Path (`signals.py`, `selector.py`, `pipeline.py`)**:
  - Dedicated `TwitchDownloaderCLI` discovery (`QUIK_CLIP_TWITCH_CLI` / `PATH`), timeout/error handling (`QUIK_CLIP_TWITCH_TIMEOUT`), and `check_environment` reporting (`twitch_downloader_cli`).
  - Zero-download Twitch VOD `--chat-only` fast-path (`_resolve_twitch_vod_chat`) that fetches/caches `.chat.json` via `TwitchDownloaderCLI` and slices only winning windows without downloading full VODs.
  - Adaptive chat burst scoring (`burst_z` via rolling local MAD + global MAD), per-author repeat spam decay & unique-author diversity penalties, stretched hype/emote/bits/`clip_calls` weighting, stream sign-off/outro suppression, cross-signal chat+audio/hook synergy bonuses, and reaction-curve onset/tail window snapping (`_snap_chat_reaction_window`) with binary-search indexing.
- **In-Clip Streamer Credit Badge & Publish Kit Attribution (`render.py`, `pipeline.py`, `publish_kit.py`, `mcp_server.py`, `config.py`)**:
  - Persistent top-left safe-zone `.ass` streamer credit pill with ASS `\p1` vector platform logos (YouTube, Twitch, Kick), proportional glyph width estimation/truncation, and automatic hook collision avoidance.
  - Auto-resolved from VOD metadata (`.info.json`, `probe_url_metadata`, or header-only `extract_chat_streamer_metadata` for large `.chat.json` files) or configured via `captions.credit_enabled`, `captions.credit_text`, `captions.credit_platform`, CLI (`--credit`, `--credit-platform`, `--no-credit`), and MCP (`submit_clip_job`, `render_segment`).
  - Persisted in `{stem}.meta.json` (`credit_text`, `credit_platform`) and formatted as `Credit: <name> (<Platform>)` in Publish Kit `.post.txt`.
- **Website Social Preview & Showcase Credits (`web/`)**:
  - Added OpenGraph/Twitter card metadata and `web/public/social-preview.png` (`1280x640`), plus interactive platform-badged streamer credit links inside `StudioPreviewFrame`.

### Fixed
- **Opening Start-of-Clip Motion Tracking (`reframe.py`)**:
  - Replaced greedy first-frame track locking with offline per-scene opening look-ahead consensus (`_resolve_scene_track_targets`), spatial bridging for unconfirmed (`id=None`) ByteTrack detections, start-of-scene missed-detection backfill, linear mid-scene dropout bridging, clip-boundary scene-cut filtering, and velocity-matched opening lead-in so clips lock onto moving subjects cleanly from frame 0.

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
