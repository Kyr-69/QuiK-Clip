# AGENTS.md — Dropzone Stream Clipper (`dropzone_clipper`)

Automated 16:9 -> 9:16 vertical short-form clipper (CLI + universal FastMCP server) using YOLOv11 tracking/segmentation, `faster-whisper` karaoke `.ass` captions, DMCA-safe ducked BG audio (with `anoisesrc` ambient fallback), and NVIDIA NVENC (`libx264` fallback).

## Module Map (`src/dropzone_clipper/`)
- `clip.py` — Repo-root CLI wrapper calling `dropzone_clipper:main`.
- `__init__.py` — CLI (`check`, `ingest`, `run`), non-None flag override mapping (`build_cli_overrides`).
- `config.py` — Frozen dataclass `Config`, 10-section JSON loader, deep-merge `apply_overrides()`, `resolve_bg_music_config()`, `DROPZONE_API_KEYS_JSON` loader.
- `pipeline.py` — Stdout-clean orchestration (`check_environment`, `detect_highlights`, `render_segment`, `run_pipeline`, `validate_source`).
- `signals.py` — `ffprobe`, `yt-dlp` ingest & `probe_url_duration`, 16 kHz WAV extraction, RMS/centroid bins, PySceneDetect, `faster-whisper` ASR, YouTube heatmap & Twitch/YT chat parsing.
- `selector.py` — Sliding-window highlight scoring, sentence/cut snapping, chat-spike selection, filler-filtered `derive_hook_text`.
- `reframe.py` — 5 vertical layout modes (`greenscreen`, `track`, `split`, `blur`, `dual`), YOLOv11n + ByteTrack `sendcmd` panning, facecam detection, YOLO-seg cutout rendering.
- `render.py` — `.ass` karaoke caption generator, HyperFrames overlay runner, BG music track selection + `CATALOG.json` credit lookup, EQ/ducking/ambient fallback/loudnorm/limiter FFmpeg filtergraph, NVENC/x264 render, `.meta.json` writer.
- `queue.py` — SQLite WAL job queue (`JobQueue`), bounded `ThreadPoolExecutor` (max 2 workers), per-user monthly tier quota enforcement.
- `mcp_server.py` — FastMCP (`MCPServer`) entrypoint (`stdio`, `streamable-http`, `sse`), 7 tools, 2 resources (`dropzone://guide`, `dropzone://config`), Bearer API-key auth, tenant isolation, `/health` & `/downloads/{filename}` routes.

## Configuration & Assets
- `config.json` (`config.example.json` template): 10 sections (`detection`, `asr`, `captions`, `reframe`, `bg_music`, `render`, `queue`, `paths`, `tiers`, `server`).
- Defaults: `1080x1920@30fps`, `max_clips=8`, `clip_len_sec=30.0`, `default_mode=greenscreen`, `bg_music.preset=chill_ukulele`.
- 6 DMCA-safe BG presets: `chill_ukulele`, `cozy_lofi`, `ambient_brown`, `ambient_rain`, `comedy_gaming`, `dreamy_ambient`.
- `assets/music/CATALOG.json` maps track keywords/subdirs to attribution credit templates written to `{stem}.meta.json`.

## Run & Verify
- Verify: `uv run pytest -v` and `uv run python clip.py check`
- CLI: `uv run python clip.py run /abs/path/or/url --mode greenscreen --bg-preset cozy_lofi`
- MCP (local stdio): `uv run dropzone-clipper-mcp`
- MCP (remote Streamable HTTP): `DROPZONE_API_KEYS_JSON='{"dz_key":{"user_id":"u1","tier":"pro"}}' DROPZONE_PUBLIC_BASE_URL='https://clip.example.com' uv run dropzone-clipper-mcp --transport streamable-http --host 0.0.0.0 --port 8000 --stateless`
- Env vars: `DROPZONE_CONFIG`, `DROPZONE_TRANSPORT`, `DROPZONE_HOST`, `DROPZONE_PORT`, `DROPZONE_MCP_PATH`, `DROPZONE_STATELESS_HTTP`, `DROPZONE_PUBLIC_BASE_URL`, `DROPZONE_API_KEYS_JSON`.

## Hard Invariants
1. Never print to stdout in MCP or pipeline modules — log to stderr only (`log_err`).
2. All MCP tools catch errors and return `{"error": "..."}` (keep `mode: str | None` so invalid modes return clean error dicts).
3. Invoke external binaries via `argv` lists only (no `shell=True`).
4. Pass `Config` explicitly (no mutable module globals); open/close SQLite connections inside each `JobQueue` call.
5. Never commit API keys in `config.json`; redact `server.api_keys` from `get_config()` and `dropzone://config`; remote authenticated callers may only pass `http(s)` URLs and inspect their own jobs; `/downloads/` serves `.mp4`/`.json` only.
6. DMCA-safe BG audio only (`assets/music/` tracks in `CATALOG.json` or FFmpeg `anoisesrc` fallback).
