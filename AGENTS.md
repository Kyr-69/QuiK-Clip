# AGENTS.md — QuiK-Clip (`dropzone_clipper`)

Automated 16:9 -> 9:16 vertical short-form clipper (CLI, offline Local Studio Web UI, OBS Replay Buffer watcher, and universal FastMCP server) using 60 Hz YOLOv11-ByteTrack PCHIP tracking, rounded dual-bezel facecam PiP, 9:16 platform safe zones, audio-peak cosine `sendcmd` punch-in zooms, `faster-whisper` kinetic `.ass` captions, DMCA-safe ducked BG audio (`anoisesrc` ambient fallback), FCPXML 1.10 / CMX 3600 EDL Publish Kits, and cross-platform HW acceleration (`encoder: "auto"`, `device: "auto"`).

## Agent & Skill Entrypoints
- `agents/clippy.md` — Portable Clippy specialist agent for end-to-end clipping workflows, framing/audio guardrails, and visual/technical QA before delivery.
- `skills/quik-clip/SKILL.md` — Bundled QuiK-Clip CLI & MCP skill with workflow guide and Clippy QA checklist.
- `.claude-plugin/plugin.json` — Plugin manifest wiring `agents/clippy.md`, `skills/quik-clip`, and `.mcp.json`.

## Module Map (`src/dropzone_clipper/`)
- `clip.py` — Repo-root CLI wrapper calling `dropzone_clipper:main`.
- `__init__.py` — `quik-clip` / `dropzone-clipper` CLI (`check`, `ingest`, `detect`, `run`, `outputs`, `clean`, `ui`, `watch`, `inspect-audio`, `mcp`, `--mode pip`, `--caption-style`, `--safe-zone`, `--punch-zoom`/`--no-punch-zoom`, `--trim-silence`, `--sfx`/`--sfx-preset`, `--proofread-captions`, `--no-srt`, `--workers`, `--hotwords`, `--no-ocr-vocab`, `--logo-box`, `--no-logo-protect`, `--json`, `--version`, `--export-kits`, `--fresh`), non-None flag override mapping (`build_cli_overrides`).
- `hw.py` — Cross-platform HW video encoder (`encoder: "auto"` — live FFmpeg probe for NVENC, VideoToolbox, AMF, QSV, VAAPI, CPU `libx264`) and PyTorch/Whisper compute device (`device: "auto"`) auto-detection.
- `paths.py` — Relocatable `QUIK_CLIP_HOME`/XDG data root, persistent model cache (`resolve_model_path`), `importlib.resources` bundled fonts/catalog, optional HyperFrames lookup.
- `resume.py` — `pipeline_stamp.json` stage-artifact resume & `clear_pipeline_cache`.
- `publish_kit.py` — Cover thumbnail (`.cover.jpg`), post copy (`.post.txt`), SubRip `.srt` bundling, probed FCPXML 1.10 (`.fcpxml`, `FFVideoFormatRateUndefined` + probed mono/stereo audio channels), clip-relative CMX 3600 EDL (`.edl`, `00:00:00:00 -> dur`), and Publish Kit (`.kit.zip`) builder.
- `clip_polish.py` — SubRip (`.srt`) sidecar export (`write_srt_captions`), optional LLM proofreading for low-confidence Whisper words (`--proofread-captions`), and `--trim-silence` dead-air jump-cutting with synced word/caption timestamp remapping.
- `sfx.py` — Procedural DMCA-safe FFmpeg SFX stinger generator (`subtle`, `punchy`, `none`; zero external asset files) for hook intros and punch-zoom impacts.
- `config.py` — Frozen dataclass `Config`, 9-section JSON loader, deep-merge `apply_overrides()`, `resolve_bg_music_config()`, `QUIK_CLIP_API_KEYS_JSON` / `DROPZONE_API_KEYS_JSON` loader.
- `pipeline.py` — Stdout-clean orchestration (`check_environment`, `detect_highlights`, `render_segment`, `run_pipeline`, `validate_source`, thread-safe parallel `--workers 1..4` clip rendering, progress & cancel hooks).
- `signals.py` — `ffprobe`, `yt-dlp` ingest & `probe_url_duration`, 16 kHz WAV extraction, RMS/centroid bins, Silero VAD speech/voice ratio scoring, PySceneDetect, `faster-whisper` ASR (`resolve_whisper_device`) with metadata/chat/OCR hotword glossary (`harvest_asr_glossary`), YouTube heatmap, `load_chat_messages`, bot/`!command` filtering, and emote-weighted `compute_chat_bins`.
- `audio_decode.py` — Structured audio QA decoding (`inspect_audio`): `ffprobe` stream specs, FFmpeg `astats` + EBU R128 `loudnorm` dynamics, Silero VAD speech/silence map, optional `faster-whisper` low-confidence word flags, and 16 kHz listen MP3 extraction.
- `selector.py` — Sliding-window highlight scoring, `detect_voice_bookmarks` (`"Clip It!"` anchors), 0–100 `score_breakdown`, optional `select_highlights_with_llm` story-arc selection (`QUIK_CLIP_LLM_*`), sentence/cut snapping, chat-spike selection, filler-filtered `derive_hook_text`.
- `reframe.py` — 4 core vertical layout modes (`pip`/`greenscreen`, `track`, `split` [auto corner-cam or 50/50 dual-cam fallback; legacy alias `dual`], `blur`) plus experimental `dynamic` (single-pass mid-clip PiP ↔ fullscreen facecam switching via auto spike detection or `--layout-cuts`, recorded in `layout_segments`), 60 Hz YOLOv11n + ByteTrack PCHIP tracking, static streamer logo detection & logo-safe crop framing (`detect_static_logo_box`, `apply_logo_safe_crop_x`), single-pass PNG-masked rounded dual-bezel PiP (`pip`/`greenscreen`), facecam/dual-cam detection, `build_punch_zoom_keyframes` silence-filtered MAD + p85 `sendcmd` punch-in zooms.
- `render.py` — `CAPTION_PRESETS` (5 styles: `wordpop`, `hormozi`, `mrbeast`, `minimal`, `neon`), `SAFE_ZONE_PROFILES`, kinetic `.ass` bounce + power-word emphasis, HDR10/HLG-to-SDR BT.709 tonemapping, HyperFrames overlay runner, BG music track selection + bundled `CATALOG.json` credit lookup, EQ/ducking/`anoisesrc`/2-pass loudnorm/limiter FFmpeg filtergraph, multi-backend HW/CPU encoder args, `.meta.json` writer.
- `queue.py` — SQLite WAL job queue (`JobQueue`), `params_json` persistence, bounded `ThreadPoolExecutor` (max 2 workers), stage/ETA/`poll_after_sec`, `cancel_job` subprocess kill, terminal-state SQL guard, and PID-safe `recover_orphans` (`partial`/`interrupted` restart recovery).
- `watcher.py` — OBS Replay Buffer folder auto-clipper (`quik-clip watch`), non-blocking multi-poll settle detection, transient-error retry backoff, per-folder hashed state, and automatic 9:16 render + Publish Kit dispatch.
- `ui_server.py` — Offline dark NLE Local Studio Web UI on `127.0.0.1:8765` (`quik-clip ui`), CSRF protection (`Content-Type: application/json` + same-origin check), interactive drag-to-select facecam box, Safe-Zone dead-zone overlay toggle, Virality Score cards (gold Top-5 highlights), per-clip **Tweak & Re-Render** (`/api/rerender`), inline **Audio QA** (`/api/inspect-audio`), v3.2 advanced controls, live progress, and 9:16 playback.
- `mcp_server.py` — FastMCP (`MCPServer`) entrypoint (`quik-clip-mcp`, `stdio`, `streamable-http`, `sse`), 12 tools (including `inspect_audio`, `pip` alias, `caption_style`, `safe_zone`, `punch_zoom`, `list_styles` presets/safe zones, `hardware` in `check_health`), 4 resources (`quikclip://guide`, `quikclip://config`, plus `dropzone://` aliases), 3 prompts, constant-time API key auth (`hmac.compare_digest`), per-`user_id` ownership isolation, `/health` & `/downloads/{filename}` (`.mp4`/`.json`/`.jpg`/`.zip`/`.srt`/`.edl`/`.fcpxml`/`.post.txt`).

## Configuration & Assets
- `config.json` (`config.example.json` template): 9 sections (`detection`, `asr`, `captions`, `reframe`, `bg_music`, `render`, `queue`, `paths`, `server`).
- Defaults (v3.2.0): `1080x1920@30fps`, `max_clips=0` (unlimited viral clips per VOD above `min_virality_score=45.0`; Top-5 Virality Score highlighting via `highlight_top_k=5` -> `highlighted`, `virality_rank`, `badge`, `highlighted_clips`), `clip_len_sec=30.0`, `default_mode=greenscreen` (`pip` alias), `caption_style=wordpop`, `safe_zone=universal`, `punch_zoom=true`, `export_srt=True`, `render_workers=1`, `trim_silence=False`, `sfx_enabled=False`, `llm_proofread=False`, `bg_music.preset=chill_ukulele`, `encoder=auto`, `device=auto`.
- 6 DMCA-safe BG presets: `chill_ukulele`, `cozy_lofi`, `ambient_brown`, `ambient_rain`, `comedy_gaming`, `dreamy_ambient`.
- `assets/music/CATALOG.json` maps track keywords/subdirs to attribution credit templates written to `{stem}.meta.json`.

## Run & Verify
- Verify: `uv run pytest -v` and `uv run quik-clip check --json`
- Build wheel: `uv build` (distribution `quik-clip-mcp`, scripts `quik-clip`, `quik-clip-mcp`, `dropzone-clipper`, `dropzone-clipper-mcp`)
- CLI: `uv run quik-clip run /abs/path/or/url --mode pip --safe-zone universal --punch-zoom --caption-style wordpop --bg-preset cozy_lofi --export-kits`
- Local Studio UI: `uv run quik-clip ui` (serves `http://127.0.0.1:8765`)
- OBS Replay Watcher: `uv run quik-clip watch /path/to/replays --mode pip --export-kits`
- Clean scratch cache: `uv run quik-clip clean --max-age-days 7 --dry-run` (preserves SQLite jobs DB and per-folder watcher state)
- MCP (local stdio): `uv run quik-clip-mcp` (or `uv run quik-clip mcp`)
- MCP (remote Streamable HTTP): `QUIK_CLIP_API_KEYS_JSON='{"qc_key":{"user_id":"u1"}}' QUIK_CLIP_PUBLIC_BASE_URL='https://clip.example.com' uv run quik-clip-mcp --transport streamable-http --host 0.0.0.0 --port 8000 --stateless`
- Env vars: `QUIK_CLIP_HOME`, `QUIK_CLIP_CACHE`, `QUIK_CLIP_CONFIG`, `QUIK_CLIP_LLM_BASE_URL`, `QUIK_CLIP_LLM_MODEL`, `QUIK_CLIP_LLM_API_KEY`, `QUIK_CLIP_TRANSPORT`, `QUIK_CLIP_HOST`, `QUIK_CLIP_PORT`, `QUIK_CLIP_MCP_PATH`, `QUIK_CLIP_STATELESS_HTTP`, `QUIK_CLIP_PUBLIC_BASE_URL`, `QUIK_CLIP_API_KEYS_JSON` (legacy `DROPZONE_*` aliases still supported).

## Hard Invariants
1. Python compatibility: keep `requires-python = ">=3.12,<3.14"` aligned across `pyproject.toml` and dependencies.
2. Never print to stdout in MCP or pipeline modules — log to stderr only (`log_err`), and never emit dangling cleaned-up temporary `ass` paths in stdout JSON.
3. All MCP tools catch errors and return `{"error": "..."}` (keep `mode: str | None` so invalid modes return clean error dicts).
4. Invoke external binaries via `argv` lists only (no `shell=True`).
5. Pass `Config` explicitly (no mutable module globals); open/close SQLite connections inside each `JobQueue` call; persist `mode`, `cam_box`, and `score_breakdown` in `{stem}.meta.json`.
6. Never commit API keys in `config.json`; redact `server.api_keys` from `get_config()` and `quikclip://config` / `dropzone://config`; verify API keys with constant-time `hmac.compare_digest`; remote authenticated callers may only pass `http(s)` URLs and inspect their own jobs; `/downloads/{filename}` enforces per-`user_id` ownership isolation and serves `.mp4`/`.json`/`.jpg`/`.zip`/`.srt`/`.edl`/`.fcpxml`/`.post.txt` only.
7. DMCA-safe BG audio only (`assets/music/` tracks in `CATALOG.json` or FFmpeg `anoisesrc` fallback).
