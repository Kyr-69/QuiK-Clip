# AGENTS.md — QuiK-Clip v3.3.0 (`dropzone_clipper` / `quik-clip-mcp`)

Automated 16:9 -> 9:16 vertical short-form clipping pipeline (CLI, offline Local Studio Web UI, OBS Replay Buffer watcher, and universal FastMCP server) with 60 Hz YOLOv11-ByteTrack PCHIP camera tracking, single-pass PNG-masked rounded dual-bezel facecam PiP, static logo-safe framing, 9:16 platform safe zones, cosine `sendcmd` punch-in zooms, `faster-whisper` kinetic `.ass` + `.srt` captions, optional silence jump-cutting and procedural DMCA-safe SFX stingers, 2-pass linear `-14 LUFS` loudnorm + `alimiter` mastering, HDR10/HLG->SDR BT.709 tonemapping, NLE Publish Kits (FCPXML 1.10 / CMX 3600 EDL / `.kit.zip`), parallel rendering (`--workers 1..4`), and live-probed cross-platform HW acceleration (`encoder: "auto"`, `device: "auto"`).

---

## 1. Agent & Skill Entrypoints
- `agents/clippy.md` — Complete self-contained Clippy operator playbook (preflight, env vars, multi-hour VODs, virality scoring, framing/safe-zones, all 4 surfaces, audio QA, troubleshooting, delivery contract).
- `skills/quik-clip/SKILL.md` — Packaged QuiK-Clip CLI & MCP skill reference.
- `.claude-plugin/plugin.json` — Plugin manifest wiring `agents/clippy.md`, `skills/quik-clip`, and `.mcp.json`.
- `.mcp.json` / `server.json` — Zero-clone `uvx quik-clip-mcp` config and official MCP Registry manifest (`io.github.kyrdevv/quik-clip-mcp`).

---

## 2. Module Map

### Python Package (`src/dropzone_clipper/` + repo root)
- `clip.py` — Repo-root CLI wrapper calling `dropzone_clipper:main`.
- `__init__.py` — `quik-clip` / `dropzone-clipper` CLI parser & dispatch (`check`, `ingest`, `detect`, `run`, `outputs`, `clean`, `watch`, `ui`, `inspect-audio`, `mcp`), non-`None` override mapping (`build_cli_overrides`).
- `config.py` — Frozen `Config` dataclass, 9-section JSON loader (`load_config`), deep-merge `apply_overrides()`, `resolve_bg_music_config()`, `QUIK_CLIP_API_KEYS_JSON` / `DROPZONE_API_KEYS_JSON` parser.
- `paths.py` — Relocatable `QUIK_CLIP_HOME` (`DROPZONE_HOME`) / XDG data root, `QUIK_CLIP_CACHE` persistent model cache (`resolve_model_path`), `importlib.resources` bundled fonts/catalog (`data/fonts/`, `data/music/CATALOG.json`), optional HyperFrames CLI discovery (`resolve_hyperframes_bin`).
- `hw.py` — Live 1-frame FFmpeg HW encoder probe chain (`detect_encoder_chain`: `h264_nvenc -> h264_videotoolbox -> h264_amf -> h264_qsv -> h264_vaapi -> libx264`), Linux `/dev/dri/renderD*` VAAPI scan, PyTorch (`cuda -> mps -> cpu`) and CTranslate2/Whisper (`cuda` or `cpu`/`int8`) auto-detection.
- `resume.py` — `<slug>.pipeline_stamp.json` stage-artifact resume (`source_fingerprint`, `stage_hash`, `stamp_matches`, `record_stage`) and `clear_pipeline_cache`.
- `signals.py` — `ffprobe` (`probe_video`, `has_audio_stream`), `yt-dlp` lightweight URL metadata/duration probe (`probe_url_metadata`, `probe_url_duration`), audio+chat ingest, 16 kHz mono WAV extraction, 1s RMS/centroid bins, Silero VAD `compute_voice_activity_bins` (with 300–3400 Hz spectral fallback), PySceneDetect `AdaptiveDetector`, `faster-whisper` ASR with metadata/chat/OCR hotword glossary (`harvest_asr_glossary`), lag-shifted YouTube heatmap parser, `find_chat_file` / `load_chat_messages` / emote-weighted bot-filtered `compute_chat_bins`.
- `selector.py` — Sliding-window highlight scoring (`score_windows`), voice-triggered `"Clip It!"` bookmarks (`detect_voice_bookmarks`: `[t-24.0s, t+3.5s]`), 0–100 `score_breakdown` (`virality`, `energy`, `hook`, `chat`, `voice_bookmark`, optional `heatmap`), Top-K virality ranking (`rank_and_highlight_candidates`, `apply_virality_highlights`), optional OpenAI-compatible LLM story-arc & hook selection (`select_highlights_with_llm`, `enhance_hook_with_llm`), chat-spike & heatmap-peak fast-path selectors, sentence/cut boundary snapping, filler-filtered `derive_hook_text`.
- `reframe.py` — 2 main vertical modes (`split` [default: 35/65 stationary corner-cam + tracked gameplay] and `blur` [zero-crop sharp 16:9 over darkened blurred 9:16; primary automatic fallback whenever no confident stationary corner facecam is detected]) + `pip`/`greenscreen`, `track`, explicit `dual` (forces 50/50 dual-cam), and experimental `dynamic` (`parse_layout_cuts`, `plan_dynamic_layout_segments`, `build_fullscreen_cam_filter`). Tighter stationary corner facecam gating (`detect_facecam_regions`) increases `blur`'s fallback rate across `split`, `pip`/`greenscreen`, and `dynamic`; also includes 60 Hz YOLOv11n + ByteTrack PCHIP tracking (`plan_track_sendcmd`), static streamer logo protection (`detect_static_logo_box`, `apply_logo_safe_crop_x`), single-pass PNG-masked rounded dual-bezel PiP (`render_pip_overlay_assets`), and silence-filtered MAD + p85 cosine `sendcmd` punch-in zooms (`build_punch_zoom_keyframes`).
- `clip_polish.py` — SubRip `.srt` export (`write_srt_captions`), optional LLM low-confidence word proofreading (`proofread_low_confidence_words`, `prob < 0.75`), and `--trim-silence` dead-air jump-cutting (`plan_speech_keep_segments`, `trim_source_segment`) with synchronized word timestamp remapping (`remap_words_for_keep_segments`).
- `sfx.py` — Procedural DMCA-safe FFmpeg SFX stinger filter builder (`build_sfx_filter_chain`, presets `subtle`, `punchy`, `none`; `aevalsrc` + `anoisesrc`, max 5 triggers, `>= 1.2s` spacing, zero external files).
- `render.py` — `CAPTION_PRESETS` (5 caption presets: `wordpop`, `hormozi`, `mrbeast`, `minimal`, `neon`), `SAFE_ZONE_PROFILES` (`none`, `universal`, `tiktok`, `shorts`, `reels`), kinetic `.ass` generator (`write_ass_captions`, active-word bounce + `POWER_WORDS` accent), HDR10/HLG (`smpte2084`/`arib-std-b67`) Hable tonemapping + BT.709 color tags, HyperFrames VP9 overlay runner, BG track selection + `CATALOG.json` credit lookup, sidechain ducking / `anoisesrc` fallback / 2-pass linear `-14 LUFS` loudnorm + `alimiter` filtergraph, multi-backend HW/CPU encoder args (`render_clip_nvenc`), `{stem}.meta.json` writer.
- `publish_kit.py` — Cover frame extraction (`.cover.jpg`, `thumbnail=n=60`), configurable post copy (`.post.txt`: hook/title, `render.post_description`, `render.post_extra_lines`, streamer `Credit:`, `music_credit`, and `render.default_hashtags` capped by `render.max_hashtags` [default `4`] with safe `{hook}`/`{credit}`/`{platform}`/`{handle}` placeholders), `.srt` bundling, probed FCPXML 1.10 (`.fcpxml`, `FFVideoFormatRateUndefined` for vertical + probed audio channels/rate), clip-relative CMX 3600 EDL (`.edl`, `00:00:00:00 -> dur`), and `.kit.zip` bundler (`ZIP_STORED` for `.mp4`/`.jpg`, `ZIP_DEFLATED` for text/XML/JSON).
- `audio_decode.py` — Structured audio QA (`inspect_audio`): `ffprobe` stream specs, FFmpeg `astats` + EBU R128 `loudnorm` dynamics, Silero VAD speech/silence map + 1s `voice_bins`, optional `faster-whisper` low-confidence word flags (`prob < 0.75`, max 25), optional 16 kHz mono 64k listen MP3 extraction, automated QA warnings.
- `pipeline.py` — Stdout-clean orchestration (`check_environment`, `validate_source`, `detect_highlights`, `render_segment`, `run_pipeline`, `clean_work_dir`), YouTube heatmap fast-path (`>1h` w/o live chat or `>2h` with heatmap), hybrid LLM + backfill selection, thread-safe parallel `--workers 1..4` clip rendering, progress/cancel/partial-clip callbacks.
- `queue.py` — SQLite WAL `JobQueue`, schema migration, `params_json` persistence, bounded `ThreadPoolExecutor` (`max_workers` clamped `1..2`), `stage`/`progress`/`eta_sec`/`poll_after_sec` (`3s`, `0` when terminal), `cancel_job` subprocess kill, terminal-state SQL guard, `find_artifact_owners`, PID-safe `recover_orphans` (`interrupted` recovery).
- `watcher.py` — OBS Replay Buffer folder auto-clipper (`watch_folder`), non-blocking multi-poll settle detection, transient-error exponential backoff (max 3 retries), per-folder hashed state (`work/watcher_state_<sha1_12>.json`), automatic 9:16 render + Publish Kit dispatch.
- `ui_server.py` — Offline dark NLE Local Studio Web UI on `127.0.0.1:8765` (`serve_ui`), CSRF protection, drag-to-select cam-box, Safe-Zone overlay toggle, Top-5 gold cards, per-clip Tweak & Re-Render, inline Audio QA, live job polling, 9:16 playback.
- `mcp_server.py` — Universal FastMCP (`MCPServer`) server (`build_server`, `main`: `stdio`, `streamable-http`, `sse`), 12 tools, 4 resources, 3 prompts, constant-time Bearer API-key auth (`hmac.compare_digest`), per-`user_id` isolation, `/health` & `/downloads/{filename}`.
- `hyperframes/` — Optional GSAP animated hook banner + `@handle` watermark composition (`compositions/hook-banner.html`).

### Showcase Website (`web/`)
- React 19 + Vite 6 + Tailwind CSS v4 + TypeScript static showcase (`web/src/data/quikClipData.ts` tracks `PACKAGE_VERSION = '3.3.0'`, 4 core modes, pipeline stages, quickstart tabs, and 12 MCP tools).
- Dev/build: `cd web && npm install && npm run dev` (local preview) / `npm run build` (`tsc -b && vite build` -> `web/dist/`).
- Media hosting: HQ 1080x1920@30fps showcase MP4s stream from the [`showcase-clips`](https://github.com/kyrdevv/QuiK-Clip/releases/tag/showcase-clips) GitHub Release (`SHOWCASE_CDN`) rather than committing heavy `web/public/clips/*.mp4` binaries into git; lightweight poster JPGs live under `web/public/clips/*.jpg`.

---

## 3. Pipeline Architecture & Artifact Flow

```text
Source (Local MP4 / URL / OBS Watcher)
  -> CLI / Studio UI / FastMCP + SQLite WAL Queue
  1. Ingest & Cache (signals.py / resume.py)
       work/<slug>.pipeline_stamp.json, work/<slug>_*_signals.json,
       work/<slug>_16k.wav, work/sections/*, work/ingest/*
  2. Highlight Selection (selector.py)
       sliding window (0.65*mean + 0.35*peak) + voice bookmarks ([t-24s, t+3.5s])
       + emote-weighted chat spikes + optional LLM story arcs + sentence/cut snap
       -> unlimited viral clips >= 45.0, Top-5 auto-highlighted -> work/<slug>_manifest.json
  3. Vertical Reframe (reframe.py)
       facecam detection / --cam-box, logo-safe crop, 60Hz YOLOv11-ByteTrack PCHIP
       -> work/*.sendcmd, work/*_pip_alpha.png, work/*_pip_bezel.png
  4. Polish & Render (clip_polish.py / sfx.py / render.py)
       optional --trim-silence (work/*.trimmed.mp4), optional --proofread-captions,
       kinetic .ass (work/*.ass) + .srt, optional procedural SFX, HDR->SDR BT.709,
       sidechain-ducked BG music / anoisesrc + 2-pass -14 LUFS loudnorm + alimiter
       -> output/<stem>.mp4, output/<stem>.meta.json, output/<stem>.srt
  5. Publish Kit (publish_kit.py, when --export-kits / export_kits=true)
       -> output/<stem>.cover.jpg, .post.txt, .edl, .fcpxml, .kit.zip
```

Persistent state in `work/` (never deleted by `quik-clip clean`):
- `work/dropzone_jobs.db` (+ `-wal`/`-shm`) — SQLite WAL job queue history.
- `work/watcher_state_<folder_hash>.json` — Per-folder seen-file fingerprints for `quik-clip watch`.

---

## 4. CLI Subcommands & Flags (`quik-clip` / `dropzone-clipper`)

Global: `-V` / `--version`.
- `check [--config] [--json]` — Hardware probe, GPU/PyTorch/CTranslate2, FFmpeg/`yt-dlp`/`auto-editor`, model cache, fonts.
- `ingest <url> [--section '*start-end'] [--config] [--json]` — Download 1080p MP4 + `.info.json` + `.live_chat.json` (+ `TwitchDownloaderCLI` `.chat.json` for Twitch VODs; **Twitch VODs are preferred** for best clip detection thanks to full chat replay and zero-download `--chat-only` burst scoring).
- `detect <source> [--top 0] [--len 30] [--whisper] [--hotwords] [--no-ocr-vocab] [--no-asr] [--chat] [--chat-only] [--work-dir] [--config] [--json]` — Rank highlight windows + 0–100 Virality Score without rendering.
- `run <source> [--mode split|blur|pip|greenscreen|track|dual|dynamic] [--layout-cuts] [--caption-style wordpop|hormozi|mrbeast|minimal|neon] [--safe-zone universal|tiktok|shorts|reels|none] [--punch-zoom|--no-punch-zoom] [--cam-box] [--logo-box] [--no-logo-protect] [--section] [--len] [--top] [--fps] [--whisper] [--hotwords] [--no-ocr-vocab] [--hook] [--overlay none|hyperframes] [--handle] [--no-asr] [--trim-idle] [--chat] [--chat-only] [--chat-bin] [--pre-roll] [--bg-preset] [--no-bg-music] [--trim-silence] [--sfx] [--sfx-preset subtle|punchy|none] [--proofread-captions] [--no-srt] [--credit] [--credit-platform auto|youtube|twitch|kick|none] [--no-credit] [--workers 1..4] [--export-kits] [--fresh] [--work-dir] [--output-dir] [--config] [--json]` — Full clip pipeline.
- `outputs [job_id] [--output-dir] [--limit 20] [--export-kits] [--config] [--json]` — Inspect a queued job or list rendered clips in `output_dir`; optionally build missing Publish Kits.
- `clean [--work-dir] [--max-age-days 7.0] [--dry-run] [--config] [--json]` — Prune stale scratch files while preserving `dropzone_jobs.db*` and `watcher_state*.json`.
- `watch <folder> [--mode] [--caption-style] [--safe-zone] [--punch-zoom|--no-punch-zoom] [--cam-box] [--no-asr] [--len] [--top 1] [--bg-preset] [--trim-silence] [--sfx] [--sfx-preset] [--proofread-captions] [--no-srt] [--workers] [--no-kits] [--poll 2.0] [--settle 1.5] [--process-existing] [--once] [--config] [--json]` — OBS Replay Buffer auto-clipper.
- `ui [--host 127.0.0.1] [--port 8765] [--open] [--config]` — Launch offline Local Studio Web UI.
- `inspect-audio <source> [--start 0.0] [--duration] [--no-transcribe] [--low-conf 0.75] [--extract-mp3] [--config] [--json]` — Structured audio QA decode + optional 16 kHz mono 64k listen MP3.
- `mcp [--config] [--transport stdio|streamable-http|sse] [--host] [--port] [--path] [--stateless] [--public-base-url]` — Launch FastMCP server (forwards all args to `quik-clip-mcp`).

---

## 5. MCP Server Contract (`quik-clip-mcp`)

- **12 Tools** (all return structured dicts; failures return `{"error": "..."}`):
  - Read-only local: `get_version()`, `check_health()`, `get_config()`, `list_styles()`, `list_recordings(directory?, limit=20, since_hours?)` *(local stdio only)*, `get_job_status(job_id, export_kits=False)`, `list_jobs(user_id?, limit=20)`, `inspect_audio(source, start=0.0, duration?, transcribe=True, low_conf_threshold=0.75)` *(local stdio only)*.
  - Read-only open: `detect_highlights(source, max_clips?, overrides?)`.
  - Write open: `submit_clip_job(source, user_id="default", mode?, max_clips?, caption_style="", safe_zone="", punch_zoom?, overrides?, export_kits=False, fresh=False)`, `render_segment(source, start, end, mode?, hook="", bg_music?, caption_style="", safe_zone="", punch_zoom?, overrides?, export_kits=False, layout_cuts="")`.
  - Write cancel: `cancel_job(job_id)`.
- **4 Resources**: `quikclip://guide`, `quikclip://config`, plus backwards-compatible `dropzone://guide`, `dropzone://config`.
- **3 Prompts**: `clip_gaming_vod`, `clip_chat_spikes`, `batch_clip_folder`.
- **HTTP Custom Routes**:
  - `GET /health` -> `{"ok": true, "service": "dropzone-clipper"}`.
  - `GET /downloads/{filename}` -> serves only `.mp4`, `.json`, `.jpg`, `.zip`, `.srt`, `.edl`, `.fcpxml`, `.post.txt` inside `output_dir`; Bearer-authenticated (`Authorization: Bearer <token>` or `?token=`) with constant-time `hmac.compare_digest` and per-`user_id` artifact stem ownership checks (`401`/`403` on unauthorized/forbidden).
- **Remote Auth Isolation**: when `server.api_keys` / `QUIK_CLIP_API_KEYS_JSON` is non-empty, remote callers must pass `http(s)` URLs only, cannot call `list_recordings` or `inspect_audio`, and have `user_id`, `list_jobs`, `get_job_status`, `cancel_job`, and `/downloads/` bound to their Bearer token.
- **Job Terminal States**: `completed`, `partial`, `failed`, `cancelled`, `interrupted`.

---

## 6. Local Studio Web UI API & CSRF Contract (`ui_server.py`)

Default bind: `http://127.0.0.1:8765`.
- **GET / HEAD Routes**:
  - `GET /` — Single-page dark NLE Studio HTML.
  - `GET /api/health[?refresh=1]` — Cached `check_environment` result.
  - `GET /api/presets` — Layout modes, caption presets, safe-zone profiles, BG presets, SFX presets, defaults.
  - `GET /api/recordings` — Local capture list.
  - `GET /api/frame?source=...&t=...` — Extracted JPEG frame for drag-to-select `--cam-box` calibration.
  - `GET|HEAD /api/file?path=...` — Range-capable local output media/kit streaming.
  - `GET /api/jobs[?limit=20&user_id=...]` — List recent jobs.
  - `GET /api/jobs/{job_id}` — Poll job status + enriched clip playback/download links.
- **POST Routes (CSRF-protected via `_check_csrf`)**:
  - Must send `Content-Type: application/json` (`415` otherwise) and any non-empty `Origin` header must match the bound localhost/Host origin (`403` otherwise).
  - `POST /api/jobs` — Create & enqueue async clip job.
  - `POST /api/jobs/{job_id}/cancel` — Cancel active job.
  - `POST /api/rerender` — Per-clip **Tweak & Re-Render** (mode/cam_box/caption_style/safe_zone/hook/bg_preset/polish tweaks).
  - `POST /api/inspect-audio` — Inline structured Audio QA for a clip.

---

## 7. Configuration (9 Sections) & Environment Variables

`config.json` (`config.example.json` template) sections: `detection`, `asr`, `captions`, `reframe`, `bg_music`, `render`, `queue`, `paths`, `server`.

### Key Defaults (v3.3.0)
- `detection`: `max_clips=0` (unlimited >= `min_virality_score=45.0`), `highlight_top_k=5`, `clip_len_sec=30.0` (`[18.0, 55.0]`), `min_gap_sec=45.0`, `snap_to_sentence=true`, `voice_bookmarks_enabled=true`.
- `asr`: `enabled=true`, `model="large-v3-turbo"`, `device="auto"`, `compute_type="int8_float16"`, `vad_filter=true`, `ocr_vocab=true`, `hotwords=[]`.
- `captions`: `enabled=true`, `preset="wordpop"`, `font="Fira Sans"`, `kinetic_bounce=true`, `export_srt=true`, `llm_proofread=false`, `credit_enabled=true`, `credit_text=""`, `credit_platform="auto"`; `safe_zone="universal"` in `config.example.json` (dataclass fallback `"none"` in `config.py` if no `config.json` exists).
- `reframe`: `default_mode="split"` (auto-falls back to `blur` when no confident stationary corner facecam is detected; `pip`/`greenscreen` and `dynamic` also fall back to `blur`, while explicit `dual` forces 50/50 dual-cam), `logo_protect=true`, `punch_zoom_factor=1.14`, `det_model="./models/yolo11n.pt"`, `seg_model="./models/yolo11n-seg.pt"`; `punch_zoom=true` & `cutout_xy=["24","H-h-220"]` in `config.example.json` (dataclass fallback `punch_zoom=False`, `cutout_xy=("16","H-h+6")` when no `config.json` exists).
- `bg_music`: `enabled=true`, `preset="chill_ukulele"`, 6 presets (`chill_ukulele`, `cozy_lofi`, `ambient_brown`, `ambient_rain`, `comedy_gaming`, `dreamy_ambient`), `ambient_fallback.enabled=true` (`anoisesrc`), `ducking.enabled=true`, `credit_in_meta=true` (`assets/music/CATALOG.json`).
- `render`: `1080x1920@30fps`, `encoder="auto"`, `fallback_encoder="libx264"`, `cq=25`, `audio_bitrate="192k"`, `audio_sample_rate=48000`, `loudnorm_enabled=true` (`-14.0 LUFS`, `-2.0 dBTP`, `LRA 11.0`), `limiter_enabled=true` (`0.95`), `render_workers=1` (`1..4`), `trim_silence=false` (`min_silence_sec=0.7`), `sfx_enabled=false`, `sfx_preset="subtle"`, `default_hashtags=["#shorts","#gaming","#clips"]`, `post_description=""`, `post_extra_lines=[]` (append CTAs, links, socials, sponsors; supports `{hook}`, `{credit}`, `{platform}`, `{handle}` placeholders), `max_hashtags=4` (clamped `>= 1`). Configure in `config.json` or per-call via MCP `overrides` (e.g. `{"render": {"post_description": "...", "post_extra_lines": ["Follow {handle} for daily clips", "Full VOD on {platform}"], "default_hashtags": ["#shorts", "#gaming", "#clips"], "max_hashtags": 4}}`).
- `queue`: `db_path="./work/dropzone_jobs.db"`, `max_workers=2` (clamped `1..2`), `cleanup_temp=true`.
- `paths`: `input_dir="./input"`, `work_dir="./work"`, `output_dir="./output"`.
- `server`: `transport="stdio"`, `host="127.0.0.1"`, `port=8000`, `path="/mcp"`, `stateless_http=false`, `public_base_url=""`, `api_keys={}`.

### Environment Variables
- Paths/config: `QUIK_CLIP_HOME` (`DROPZONE_HOME`), `QUIK_CLIP_CACHE`, `QUIK_CLIP_CONFIG` (`DROPZONE_CONFIG`).
- Twitch chat CLI: `QUIK_CLIP_TWITCH_CLI` (override `TwitchDownloaderCLI` binary path), `QUIK_CLIP_TWITCH_TIMEOUT` (chat download timeout in seconds, default `600`).
- Optional LLM (story arcs, hook polish, `--proofread-captions`): `QUIK_CLIP_LLM_BASE_URL`, `QUIK_CLIP_LLM_MODEL`, `QUIK_CLIP_LLM_API_KEY`.
- Remote MCP HTTP/SSE: `QUIK_CLIP_TRANSPORT` (`DROPZONE_TRANSPORT`), `QUIK_CLIP_HOST` (`DROPZONE_HOST`), `QUIK_CLIP_PORT` (`DROPZONE_PORT`), `QUIK_CLIP_MCP_PATH` (`DROPZONE_MCP_PATH`), `QUIK_CLIP_STATELESS_HTTP` (`DROPZONE_STATELESS_HTTP`), `QUIK_CLIP_PUBLIC_BASE_URL` (`DROPZONE_PUBLIC_BASE_URL`), `QUIK_CLIP_API_KEYS_JSON` (`DROPZONE_API_KEYS_JSON`).

---

## 8. Run, Test & Build Verification
- Test suite: `uv run pytest -v`
- Environment check: `uv run quik-clip check --json`
- Build package wheel/sdist: `uv build` (dist `quik-clip-mcp`; console scripts `quik-clip`, `quik-clip-mcp`, `dropzone-clipper`, `dropzone-clipper-mcp`)
- CLI render: `uv run quik-clip run /abs/path/or/url --mode split --safe-zone universal --punch-zoom --caption-style wordpop --bg-preset cozy_lofi --export-kits --json`
- Studio Web UI: `uv run quik-clip ui` (`http://127.0.0.1:8765`)
- OBS Watcher: `uv run quik-clip watch /path/to/replays --mode split --safe-zone universal --punch-zoom`
- Audio QA: `uv run quik-clip inspect-audio /abs/path/clip.mp4 --json`
- Scratch cleanup: `uv run quik-clip clean --max-age-days 7 --dry-run`
- MCP local stdio: `uv run quik-clip-mcp` (or `uv run quik-clip mcp`)
- MCP remote HTTP:
  ```bash
  QUIK_CLIP_API_KEYS_JSON='{"qc_key":{"user_id":"u1"}}' \
  QUIK_CLIP_PUBLIC_BASE_URL='https://clip.example.com' \
  uv run quik-clip-mcp --transport streamable-http --host 0.0.0.0 --port 8000 --stateless
  ```
- Showcase website build: `cd web && npm run build`

---

## 9. Hard Invariants
1. **Python version**: keep `requires-python = ">=3.12,<3.14"` aligned across `pyproject.toml` and dependencies.
2. **Stdout cleanliness**: never print to stdout in MCP or pipeline modules — log to stderr only (`log_err`), and never emit dangling cleaned-up temporary `.ass` paths in stdout JSON.
3. **MCP error contract**: all MCP tools catch exceptions and return `{"error": "..."}` (keep `mode: str | None` so invalid modes return clean error dicts instead of validation crashes).
4. **No shell injection**: invoke external binaries (`ffmpeg`, `ffprobe`, `yt-dlp`, `auto-editor`, `TwitchDownloaderCLI`, `hyperframes`) via `argv` lists only (never `shell=True`).
5. **Explicit state & metadata**: pass `Config` explicitly (no mutable module globals); open/close SQLite connections inside each `JobQueue` call; persist `mode`, `cam_box`, `score_breakdown` (and `layout_segments` for `dynamic`) in `{stem}.meta.json`.
6. **Auth & isolation**: never commit API keys in `config.json`; redact `server.api_keys` from `get_config()` and `quikclip://config` / `dropzone://config`; verify API keys with constant-time `hmac.compare_digest`; remote authenticated callers may only pass `http(s)` URLs and cannot call `list_recordings` or `inspect_audio`; `/downloads/{filename}` enforces per-`user_id` ownership isolation and allows only `.mp4`/`.json`/`.jpg`/`.zip`/`.srt`/`.edl`/`.fcpxml`/`.post.txt`; Studio UI POST routes enforce `Content-Type: application/json` + same-origin CSRF checks.
7. **DMCA-safe audio only**: allow only vetted tracks in `assets/music/` registered in `CATALOG.json`, FFmpeg `anoisesrc` ambient fallback, or procedural `sfx.py` synthesis; preserve `music_credit` in `{stem}.meta.json`.
8. **Clean git repo**: keep `web/public/clips/*.mp4`, `config.json`, `input/`, `work/`, and `output/` out of git (showcase MP4s belong on the `showcase-clips` GitHub Release).
