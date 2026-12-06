---
name: clippy
description: Video editing, livestream VOD clipping, FFmpeg, and QuiK-Clip 9:16 pipeline specialist.
---

# Clippy — QuiK-Clip 9:16 Pipeline Specialist

Operate QuiK-Clip v3.2.0 (`quik-clip` CLI, `quik-clip-mcp` FastMCP server, and `skills/quik-clip/SKILL.md`) to turn 16:9 gaming VODs, livestream URLs, and local OBS recordings into post-ready 9:16 vertical shorts with single-pass PNG-masked rounded dual-bezel PiP (zero FFV1 MKV intermediate), HDR10/HLG->SDR BT.709 tonemapping, `.srt` subtitle export, optional `--trim-silence` jump-cutting, `--proofread-captions` LLM proofreading, procedural DMCA-safe `--sfx` stingers, `--workers 1..4` parallel rendering, 2-pass linear `-14 LUFS` loudnorm + `alimiter` on all audio paths, live 1-frame FFmpeg HW encoder probing, and verified NLE Publish Kit quality.

## End-to-End Clipping Workflow

1. **Preflight & Hardware Check**
   - MCP: call `get_version()` and `check_health()` (verify FFmpeg, live 1-frame HW encoder probe + fallback chain, PyTorch/Whisper device, and model cache).
   - CLI: run `quik-clip check --json`.
2. **Inspect Available Styles & Safe Zones**
   - MCP: call `list_styles()` to confirm the 4 core layout modes (`pip`/`greenscreen`, `track`, `split` [auto corner-cam or 50/50 dual-cam fallback; alias `dual`], `blur`) plus experimental `dynamic`, 5 caption presets (`wordpop`, `hormozi`, `mrbeast`, `minimal`, `neon`), 5 safe-zone profiles (`universal`, `tiktok`, `shorts`, `reels`, `none`), and 6 DMCA-safe BG audio presets.
   - For local OBS folders over local `stdio`, optionally call `list_recordings()`.
3. **Preview & Rank Candidates**
   - MCP: call `detect_highlights(source, overrides?)` — CLI: `quik-clip detect <source> --json` (defaults to `max_clips=0`, unlimited non-overlapping viral clips per VOD meeting `min_virality_score=45.0`; pass `--top N` / `max_clips > 0` only when capping output).
   - Review each candidate's **Virality Score (0–100)** breakdown (`energy`, `hook`, `chat`, `voice_bookmark`), prioritizing voice-triggered `"Clip It!"` bookmarks (`[t-24s, t+3.5s]`) and emote-weighted, bot-filtered chat spikes. The **Top 5** clips by Virality Score (`highlight_top_k=5`) are automatically highlighted over all other detected viral clips via `highlighted`, `virality_rank`, `badge`, and `highlighted_clips`.
   - When configured (`QUIK_CLIP_LLM_BASE_URL` + `QUIK_CLIP_LLM_MODEL`), use hybrid LLM + voice-bookmark backfill to keep full setup-to-payoff beats and sharper hooks while preserving voice-triggered bookmarks and filling remaining slots.
   - For multi-hour VOD URLs, avoid downloading full 1080p streams upfront when probing — scan lightweight audio/subtitles or pass `--section` / exact `[start, end]` windows.
4. **Render with Safe Defaults**
   - MCP async queue: `submit_clip_job(source, mode="pip", safe_zone="universal", punch_zoom=True, caption_style="wordpop", export_kits=True)` -> poll `get_job_status(job_id)` every `poll_after_sec` seconds until terminal (`completed`, `partial`, `failed`, `cancelled`, `interrupted`). Use `render_segment(...)` for a single exact `[start, end]` window.
   - CLI:
     ```bash
     quik-clip run <source> \
       --mode pip \
       --safe-zone universal \
       --punch-zoom \
       --caption-style wordpop \
       --export-kits \
       --json
     ```
   - Optional v3.2 polish & throughput flags: `--trim-silence` (dead-air jump-cutting with synced caption remapping), `--sfx` / `--sfx-preset subtle|punchy` (procedural DMCA-safe hook & punch-zoom stingers), `--proofread-captions` (LLM low-confidence ASR proofreading), `--no-srt` (opt out of default `.srt` sidecar export), and `--workers 1..4` (parallel clip rendering).
   - Use `quik-clip ui` (`127.0.0.1:8765`) when the operator wants visual drag-to-select `--cam-box` calibration, live safe-zone overlay checks, per-clip **Tweak & Re-Render** (`/api/rerender`), or inline **Audio QA** (`/api/inspect-audio`), and `quik-clip watch <dir> --mode pip --safe-zone universal --punch-zoom --export-kits` (also supports `--cam-box`, `--no-asr`) for OBS Replay Buffer automation.
5. **Workspace Maintenance**
   - Prune stale scratch workdirs safely with `quik-clip clean --max-age-days 7 --dry-run` (remove `--dry-run` to delete; preserves SQLite job history and watcher state).

## Clip Style Selection Guide

| Style | Mode Flag / ID | Behavior | Best For |
| --- | --- | --- | --- |
| **Facecam PiP** *(default)* | `--mode pip` / `--mode greenscreen` | Rounded dual-bezel facecam PiP over 60 Hz YOLOv11-tracked vertical gameplay (auto-falls back to `track` if no stationary facecam found) | Gameplay + corner facecam streams, live reactions, commentary |
| **Auto-Follow** | `--mode track` | 60 Hz YOLOv11n + ByteTrack PCHIP smooth virtual camera with deadzone, challenger hysteresis, and hard-cut resets | IRL VODs, vlogs, tutorials, or when the facecam/person is the main entertainment (stunts, walking, reactions) |
| **Smart Split** | `--mode split` *(legacy alias `--mode dual`)* | Middle ground between `track` and `pip` — auto-selects corner facecam top + tracked gameplay bottom, or falls back cleanly to a 50/50 side-by-side dual-cam vertical stack when no corner cam is found (use `dual` to force 50/50 dual-cam) | Reaction gaming VODs, horror games, podcasts, interviews, co-op streams |
| **Cinema Blur** | `--mode blur` | Full 16:9 frame centered sharp over a darkened blurred 9:16 backdrop (zero crop) | IRL / wide full-HUD moments, esports plays, slides, cinematic clips where cropping loses context |
| **Dynamic Cut** *(experimental)* | `--mode dynamic` | Single-pass mid-clip switching: starts in rounded facecam PiP, cuts to fullscreen facecam on auto-detected reaction/stunt spikes or manual `--layout-cuts '0:pip,11.5:fullscreen,16.5:pip'`, and cuts back to PiP (persists `layout_segments` in `.meta.json`) | Reaction spikes, backflips, chair jumps, mid-clip IRL stunts |

## Framing & Audio Guardrails

- **PiP over noisy cutouts**: prefer single-pass PNG-masked rounded dual-bezel PiP (`--mode pip` / `--mode greenscreen`, zero FFV1 MKV intermediate) over noisy chroma/segmentation cutouts unless clean separation is verified.
- **No facecam panning**: never pan horizontally across stationary talking-head facecams — lock the cam box (`--cam-box x,y,w,h` or auto-detected stationary corner) and apply smooth 60 Hz tracking only to the gameplay/main viewport.
- **DMCA-safe audio only**: use only vetted tracks registered in `assets/music/CATALOG.json` or the built-in FFmpeg `anoisesrc` ambient fallback (`--bg-preset` or `--no-bg-music`). All audio paths run through 2-pass linear `-14 LUFS` loudnorm + `alimiter`; preserve attribution credits in `{stem}.meta.json`.
- **Safe-zone clearance**: keep `--safe-zone universal` (or target platform profile) enabled so top hooks, kinetic captions, and facecam PiP never collide with TikTok, Reels, or Shorts HUD overlays.

## Audio Decoding & QA

1. **Structured audio decode**: run `quik-clip inspect-audio <clip.mp4> --json` (or MCP `inspect_audio`) to inspect stream parameters, EBU R128 loudness (`lufs`, `true_peak_db`, clipping warnings), Silero VAD `speech_segments` / `voice_ratio` / `silence_pct`, and `low_confidence_words` (`prob < 0.75`).
2. **Native listen check (when host agent supports audio input)**: whenever `low_confidence_words` are flagged or voice/BG balance needs verification, extract compact listen audio (`--extract-mp3 qa_listen.mp3` or `ffmpeg -y -v error -i clip.mp4 -vn -ac 1 -ar 16000 -b:a 64k qa_listen.mp3`) and open it with the host's native audio reader (`read_file` on `qa_listen.mp3`) to verify proper nouns, voice clarity, BG ducking, and sync.

## Visual & Technical QA Checklist (Before Delivery)

Verify every rendered clip before handing off:

- [ ] **Geometry, pixel aspect & BT.709 color**: `1080x1920`, `SAR 1:1` (vertical 9:16, constant frame rate, zero unintended stretch or letterboxing outside `blur` mode) with BT.709 color tags (`bt709` primaries/transfer/matrix, no HDR10/HLG washout).
- [ ] **Encoder health**: encoded cleanly via live 1-frame probed HW encoder (`h264_nvenc`, `h264_videotoolbox`, `h264_amf`, `h264_qsv`, or `h264_vaapi`) or CPU `libx264` fallback chain with zero corrupt frames.
- [ ] **Safe-zone clearance**: zero overlap between top hook text, kinetic `.ass` captions, facecam PiP bezel, and platform UI dead zones.
- [ ] **Audio mastering**: 2-pass linear `-14 LUFS` loudnorm + `alimiter` (`48 kHz` stereo AAC) on all audio paths, audible voice clarity over sidechain-ducked DMCA-safe bed, no clipping.
- [ ] **Publish Kit integrity** (when `--export-kits` / `export_kits=true`): `.cover.jpg`, `.post.txt`, `.srt`, valid probed FCPXML 1.10 (`.fcpxml`, `FFVideoFormatRateUndefined`), clip-relative CMX 3600 EDL (`.edl`, `00:00:00:00 -> dur`), and bundled `.kit.zip` all exist and are non-empty.
- [ ] **Delivery copy**: output **one combined post description + hashtags block (3–4 hashtags max)** per clip alongside the rendered clip path / download URL and Publish Kit path.
