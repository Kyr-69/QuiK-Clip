"""Zero-dependency local Studio Web UI server (stdlib ThreadingHTTPServer)."""

from __future__ import annotations

import json
import math
import mimetypes
import re
import subprocess
import threading
import time
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from .audio_decode import inspect_audio
from .config import Config, apply_overrides
from .pipeline import check_environment, is_url, log_err, render_segment, run_pipeline, validate_source
from .queue import JobQueue
from .signals import probe_video

VIDEO_EXTS: set[str] = {".mp4", ".mkv", ".mov", ".webm", ".ts", ".flv", ".m4v"}
_MODE_ALIASES: dict[str, str] = {"pip": "greenscreen"}
_VALID_MODES: set[str] = {"greenscreen", "track", "split", "blur", "dual", "dynamic"}
_MAX_BODY_BYTES = 1024 * 1024
_CHUNK_BYTES = 64 * 1024
_HEALTH_CACHE_TTL_SEC = 30.0
_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")


def _is_allowed_post_origin(origin: str, host_header: str, bound_port: int) -> bool:
    """Allow only same-host loopback Origin headers on mutating POST routes."""
    parsed = urlsplit(origin.strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    orig_host = parsed.hostname.lower()
    if orig_host not in _LOOPBACK_HOSTS:
        return False
    if host_header:
        req = urlsplit(f"http://{host_header.strip()}")
        if req.port is not None and parsed.port != req.port:
            return False
        if req.hostname and req.hostname.lower() not in _LOOPBACK_HOSTS and orig_host != req.hostname.lower():
            return False
    elif parsed.port is not None and parsed.port != bound_port:
        return False
    return True

LAYOUT_MODES: tuple[dict[str, str], ...] = (
    {
        "id": "split",
        "alias": "split",
        "label": "Smart Split (Default)",
        "description": "split — Main mode: stationary corner facecam top + tracked gameplay bottom, auto-falling back to Cinema Blur when no facecam is detected",
    },
    {
        "id": "blur",
        "alias": "blur",
        "label": "Cinema Blur (First Fallback)",
        "description": "blur — Main mode & first fallback: full 16:9 frame centered sharp over darkened blurred backdrop (zero crop for wide/HUD moments)",
    },
    {
        "id": "greenscreen",
        "alias": "pip",
        "label": "Gameplay + Facecam PiP",
        "description": "pip — Rounded dual-bezel facecam PiP over 60Hz tracked gameplay (falls back to blur if no stationary facecam found)",
    },
    {
        "id": "track",
        "alias": "track",
        "label": "IRL / Facecam Focus",
        "description": "track — YOLOv11 + ByteTrack virtual camera for IRL VODs or when the person is the main entertainment",
    },
    {
        "id": "dynamic",
        "alias": "dynamic",
        "label": "Experimental Mid-Clip Cut",
        "description": "dynamic — Experimental: starts in PiP, cuts to fullscreen facecam on reaction/stunt spikes, cuts back to PiP (falls back to blur if no facecam found)",
    },
)

CAPTION_PRESETS: tuple[dict[str, str], ...] = (
    {"id": "wordpop", "label": "WordPop", "description": "Classic yellow karaoke word highlight"},
    {"id": "hormozi", "label": "Hormozi", "description": "High-contrast bold kinetic punch"},
    {"id": "mrbeast", "label": "MrBeast", "description": "Oversized heavy-stroke impact text"},
    {"id": "minimal", "label": "Minimal", "description": "Clean understated editorial subtitles"},
    {"id": "neon", "label": "Neon", "description": "Vibrant glowing accent captions"},
)
_VALID_CAPTION_PRESETS: set[str] = {p["id"] for p in CAPTION_PRESETS}
SAFE_ZONES: tuple[str, ...] = ("universal", "tiktok", "shorts", "reels", "none")
_VALID_SAFE_ZONES: set[str] = set(SAFE_ZONES)
SFX_PRESETS: tuple[str, ...] = ("subtle", "punchy", "none")
_VALID_SFX_PRESETS: set[str] = set(SFX_PRESETS)

_MIME_OVERRIDES: dict[str, str] = {
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mkv": "video/x-matroska",
    ".mov": "video/quicktime",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".zip": "application/zip",
    ".json": "application/json",
    ".edl": "text/plain; charset=utf-8",
    ".fcpxml": "application/xml; charset=utf-8",
    ".xml": "application/xml; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".ass": "text/plain; charset=utf-8",
    ".srt": "text/plain; charset=utf-8",
}


def _guess_mime(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in _MIME_OVERRIDES:
        return _MIME_OVERRIDES[ext]
    guessed, _ = mimetypes.guess_type(path.name)
    return guessed or "application/octet-stream"


def _normalize_mode(raw: str | None, default_mode: str) -> str | None:
    if raw is None or not str(raw).strip():
        return _MODE_ALIASES.get(default_mode, default_mode)
    clean = str(raw).strip().lower()
    mapped = _MODE_ALIASES.get(clean, clean)
    return mapped if mapped in _VALID_MODES else None


def _parse_box_field(raw: Any, field_name: str = "cam_box") -> tuple[str | None, str | None]:
    """Validate a box field as 'x,y,w,h' or [x, y, w, h]. Returns (normalized, error)."""
    if raw is None or raw == "":
        return "", None
    if isinstance(raw, (list, tuple)):
        parts_raw = list(raw)
    elif isinstance(raw, str):
        parts_raw = [p.strip() for p in raw.split(",")]
    else:
        return None, f"{field_name} must be 'x,y,w,h' or a 4-integer list"
    if len(parts_raw) != 4:
        return None, f"{field_name} must contain exactly 4 integers: x,y,w,h"
    try:
        x, y, w, h = (int(round(float(v))) for v in parts_raw)
    except (TypeError, ValueError):
        return None, f"{field_name} values must be integers: x,y,w,h"
    if x < 0 or y < 0 or w <= 0 or h <= 0:
        return None, f"{field_name} requires x>=0, y>=0, w>0, h>0"
    return f"{x},{y},{w},{h}", None


def _parse_cam_box(raw: Any) -> tuple[str | None, str | None]:
    """Validate cam_box as 'x,y,w,h' or [x, y, w, h]. Returns (normalized, error)."""
    return _parse_box_field(raw, "cam_box")


def _parse_bool_field(raw: Any, field_name: str) -> tuple[bool | None, str | None]:
    """Parse an optional boolean field from JSON body. Returns (value, error)."""
    if raw is None or raw == "":
        return None, None
    if isinstance(raw, bool):
        return raw, None
    if isinstance(raw, str) and raw.strip().lower() in ("true", "false", "1", "0"):
        return raw.strip().lower() in ("true", "1"), None
    if isinstance(raw, int) and raw in (0, 1):
        return bool(raw), None
    return None, f"{field_name} must be a boolean"


def _parse_hotwords(raw: Any) -> tuple[list[str] | None, str | None]:
    """Parse optional hotwords as comma-separated string or list of strings."""
    if raw is None or raw == "":
        return None, None
    if isinstance(raw, str):
        words = [w.strip() for w in raw.split(",") if w.strip()]
        return words or None, None
    if isinstance(raw, (list, tuple)):
        words = [str(w).strip() for w in raw if str(w).strip()]
        return words or None, None
    return None, "hotwords must be a comma-separated string or list of strings"


def _resolve_studio_source(raw_source: str, cfg: Config) -> str:
    if is_url(raw_source):
        return raw_source
    src_p = Path(raw_source).expanduser()
    if not src_p.is_absolute():
        in_dir = cfg.resolve_path(cfg.paths.input_dir)
        in_p = (in_dir / src_p).resolve()
        src_p = in_p if in_p.is_file() else src_p.resolve()
    else:
        src_p = src_p.resolve()
    return str(src_p)


def _resolve_allowed_studio_path(raw_path: str, cfg: Config) -> tuple[Path | None, int, str | None]:
    """Resolve a path and enforce containment within Studio output_dir, work_dir, or input_dir."""
    clean = (raw_path or "").strip()
    if not clean:
        return None, int(HTTPStatus.BAD_REQUEST), "Field 'path' is required"
    if "\x00" in clean:
        return None, int(HTTPStatus.FORBIDDEN), "Access denied"

    roots = (
        cfg.resolve_path(cfg.paths.output_dir).resolve(),
        cfg.resolve_path(cfg.paths.work_dir).resolve(),
        cfg.resolve_path(cfg.paths.input_dir).resolve(),
    )
    candidate = Path(clean).expanduser()
    try:
        if candidate.is_absolute():
            target = candidate.resolve()
        else:
            target = (roots[0] / candidate).resolve()
            if not target.is_file():
                for alt_root in roots[1:]:
                    alt = (alt_root / candidate).resolve()
                    if alt.is_relative_to(alt_root) and alt.is_file():
                        target = alt
                        break
    except OSError:
        return None, int(HTTPStatus.FORBIDDEN), "Access denied"

    if not any(target.is_relative_to(root) and target != root for root in roots):
        return None, int(HTTPStatus.FORBIDDEN), "Access denied: path outside allowed Studio directories"
    if not target.is_file():
        return None, int(HTTPStatus.NOT_FOUND), "File not found"
    return target, int(HTTPStatus.OK), None


def _parse_range_header(header: str, file_size: int) -> tuple[int, int] | None:
    """Parse a single HTTP Range header into inclusive (start, end) byte bounds, or None if invalid."""
    match = _RANGE_RE.match(header.strip())
    if not match or file_size <= 0:
        return None
    start_s, end_s = match.group(1), match.group(2)
    if not start_s and not end_s:
        return None
    if not start_s:
        suffix = int(end_s)
        if suffix <= 0:
            return None
        start = max(0, file_size - suffix)
        end = file_size - 1
    else:
        start = int(start_s)
        end = int(end_s) if end_s else file_size - 1
        if start >= file_size:
            return None
        end = min(end, file_size - 1)
    if start < 0 or start > end:
        return None
    return start, end


def _scan_recordings(config: Config) -> dict[str, Any]:
    input_dir = config.resolve_path(config.paths.input_dir)
    if not input_dir.is_dir():
        return {"ok": True, "directory": str(input_dir), "recordings": []}
    found: list[tuple[float, dict[str, Any]]] = []
    for entry in input_dir.iterdir():
        if not entry.is_file() or entry.suffix.lower() not in VIDEO_EXTS:
            continue
        try:
            st = entry.stat()
        except OSError:
            continue
        found.append(
            (
                st.st_mtime,
                {
                    "name": entry.name,
                    "path": str(entry.resolve()),
                    "size": int(st.st_size),
                    "mtime": float(st.st_mtime),
                },
            )
        )
    found.sort(key=lambda item: item[0], reverse=True)
    return {
        "ok": True,
        "directory": str(input_dir.resolve()),
        "recordings": [item[1] for item in found],
    }


def _extract_frame_jpeg(source_path: Path, timestamp: float) -> tuple[bytes | None, int, int, str | None]:
    meta = probe_video(source_path)
    seek_t = max(0.0, float(timestamp))
    if meta.duration > 0 and seek_t >= meta.duration:
        seek_t = max(0.0, round(meta.duration * 0.25, 3))

    def _run_ffmpeg(at_sec: float) -> subprocess.CompletedProcess[bytes]:
        cmd = [
            "ffmpeg",
            "-v",
            "error",
            "-ss",
            f"{at_sec:.3f}",
            "-i",
            str(source_path),
            "-frames:v",
            "1",
            "-f",
            "image2pipe",
            "-vcodec",
            "mjpeg",
            "-q:v",
            "3",
            "pipe:1",
        ]
        return subprocess.run(cmd, check=False, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20)

    res = _run_ffmpeg(seek_t)
    if (res.returncode != 0 or not res.stdout) and seek_t > 0.0:
        res = _run_ffmpeg(0.0)
    if res.returncode != 0 or not res.stdout:
        err = res.stderr.decode("utf-8", errors="replace").strip() or "Failed to extract frame"
        return None, meta.width, meta.height, err
    return res.stdout, meta.width, meta.height, None


def _enrich_job_clips(payload: dict[str, Any], out_dir: Path) -> dict[str, Any]:
    res = payload.get("result")
    if not isinstance(res, dict) or not isinstance(res.get("clips"), list):
        return payload
    for item in res["clips"]:
        if not isinstance(item, dict):
            continue
        clip_raw = item.get("clip")
        if not isinstance(clip_raw, str) or not clip_raw:
            continue
        clip_path = Path(clip_raw)
        stem = clip_path.stem
        parent = clip_path.parent
        sibling_map = (
            ("kit_path", parent / f"{stem}.kit.zip"),
            ("edl_path", parent / f"{stem}.edl"),
            ("fcpxml_path", parent / f"{stem}.fcpxml"),
            ("cover", parent / f"{stem}.cover.jpg"),
            ("srt", parent / f"{stem}.srt"),
        )
        for key, candidate in sibling_map:
            if not item.get(key):
                try:
                    resolved = candidate.resolve()
                    if resolved.is_relative_to(out_dir) and resolved.is_file():
                        item[key] = str(resolved)
                except OSError:
                    continue
    return payload


def _build_ui_queue(config: Config) -> JobQueue:
    holder: dict[str, JobQueue] = {}

    def _processor(payload: dict[str, Any]) -> dict[str, Any]:
        q = holder["queue"]
        job_id = str(payload["job_id"])
        raw_overrides = payload.get("overrides")
        clean_overrides = dict(raw_overrides) if isinstance(raw_overrides, dict) else {}
        ui_extra = clean_overrides.pop("_ui", None)
        ui_meta = ui_extra if isinstance(ui_extra, dict) else {}
        cfg = apply_overrides(config, clean_overrides or None)
        return run_pipeline(
            source=payload["source"],
            config=cfg,
            mode=payload.get("mode", config.reframe.default_mode),
            max_clips=payload.get("max_clips"),
            cam_box=str(ui_meta.get("cam_box") or ""),
            logo_box=str(ui_meta.get("logo_box") or "") or None,
            clip_len=ui_meta.get("clip_len"),
            hook=str(ui_meta.get("hook") or ""),
            require_absolute_local=True,
            export_kits=bool(payload.get("export_kits", False)),
            fresh=bool(payload.get("fresh", False)),
            progress_cb=lambda st, pct, eta: q.report_progress(job_id, st, pct, eta),
            cancel_check=lambda: q.is_cancelled(job_id),
            on_process_start=lambda proc: q.register_process(job_id, proc),
            on_process_end=lambda proc: q.unregister_process(job_id, proc),
            on_clip_done=lambda item: q._record_partial_clip(job_id, item),
            layout_cuts=str(ui_meta.get("layout_cuts") or "") or None,
        )

    q = JobQueue(config, processor=_processor)
    holder["queue"] = q
    return q


class StudioHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer exposing attached Config and JobQueue with clean shutdown."""

    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        handler_cls: type[BaseHTTPRequestHandler],
        *,
        config: Config,
        queue: JobQueue,
        owns_queue: bool,
    ) -> None:
        self.config = config
        self.queue = queue
        self._owns_queue = owns_queue
        self._shutdown_lock = threading.Lock()
        self._queue_closed = False
        self._health_cache_lock = threading.Lock()
        self._health_cache: tuple[float, dict[str, Any]] | None = None
        super().__init__(server_address, handler_cls)

    def get_cached_health(self, *, refresh: bool = False) -> dict[str, Any]:
        now = time.monotonic()
        if not refresh:
            with self._health_cache_lock:
                if self._health_cache is not None and (now - self._health_cache[0]) < _HEALTH_CACHE_TTL_SEC:
                    return self._health_cache[1]
        data = check_environment(self.config)
        with self._health_cache_lock:
            self._health_cache = (time.monotonic(), data)
        return data

    def server_close(self) -> None:
        super().server_close()
        if self._owns_queue:
            with self._shutdown_lock:
                if not self._queue_closed:
                    self._queue_closed = True
                    self.queue.shutdown(wait=False)


class _StudioRequestHandler(BaseHTTPRequestHandler):
    server: StudioHTTPServer
    protocol_version = "HTTP/1.1"
    timeout = 30

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        log_err(f"[studio] {self.address_string()} - {format % args}")

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, html: str) -> None:
        body = html.encode("utf-8")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> tuple[dict[str, Any] | None, str | None]:
        raw_len = self.headers.get("Content-Length")
        if raw_len is None:
            return None, "Missing Content-Length header"
        try:
            length = int(raw_len)
        except ValueError:
            return None, "Invalid Content-Length header"
        if length < 0 or length > _MAX_BODY_BYTES:
            return None, "Request body too large"
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            return None, f"Invalid JSON body: {exc}"
        if not isinstance(data, dict):
            return None, "JSON body must be an object"
        return data, None

    def _check_csrf(self) -> bool:
        """Enforce JSON Content-Type and reject cross-origin Origin headers on mutating POST routes."""
        ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if ctype != "application/json":
            self._send_json(
                HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
                {"error": "Content-Type must be application/json"},
            )
            return False
        origin = self.headers.get("Origin")
        if origin is not None and origin.strip():
            bound_port = int(self.server.server_address[1])
            host_hdr = self.headers.get("Host") or ""
            if not _is_allowed_post_origin(origin, host_hdr, bound_port):
                self._send_json(
                    HTTPStatus.FORBIDDEN,
                    {"error": f"Cross-origin POST rejected: {origin}"},
                )
                return False
        return True

    def do_HEAD(self) -> None:  # noqa: N802
        parsed = urlsplit(self.path)
        try:
            if parsed.path == "/api/file":
                self._handle_file(parse_qs(parsed.query), head_only=True)
                return
            self.send_response(HTTPStatus.NOT_FOUND)
            self.send_header("Content-Length", "0")
            self.end_headers()
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as exc:  # noqa: BLE001
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlsplit(self.path)
        path = parsed.path.rstrip("/") or "/"
        qs = parse_qs(parsed.query)

        try:
            if path == "/":
                self._send_html(_STUDIO_HTML)
                return
            if path == "/api/health":
                refresh = (qs.get("refresh") or [""])[0].strip().lower() in ("1", "true", "yes")
                self._send_json(HTTPStatus.OK, self.server.get_cached_health(refresh=refresh))
                return
            if path == "/api/presets":
                self._handle_presets()
                return
            if path == "/api/recordings":
                self._send_json(HTTPStatus.OK, _scan_recordings(self.server.config))
                return
            if path == "/api/frame":
                self._handle_frame(qs)
                return
            if path == "/api/file":
                self._handle_file(qs, head_only=False)
                return
            if path == "/api/jobs":
                limit_raw = (qs.get("limit") or ["20"])[0]
                user_id = (qs.get("user_id") or [None])[0]
                try:
                    limit = int(limit_raw)
                except ValueError:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "limit must be an integer"})
                    return
                self._send_json(HTTPStatus.OK, self.server.queue.list_jobs(user_id=user_id, limit=limit))
                return
            if path.startswith("/api/jobs/"):
                job_id = unquote(path[len("/api/jobs/") :]).strip()
                if not job_id or "/" in job_id:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
                    return
                res = self.server.queue.get_status(job_id)
                if not res.get("ok"):
                    self._send_json(HTTPStatus.NOT_FOUND, res)
                    return
                out_dir = self.server.config.resolve_path(self.server.config.paths.output_dir).resolve()
                self._send_json(HTTPStatus.OK, _enrich_job_clips(res, out_dir))
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown endpoint: {path}"})
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as exc:  # noqa: BLE001
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlsplit(self.path)
        path = parsed.path.rstrip("/") or "/"

        try:
            if not self._check_csrf():
                return
            if path == "/api/jobs":
                self._handle_create_job()
                return
            if path == "/api/rerender":
                self._handle_rerender()
                return
            if path == "/api/inspect-audio":
                self._handle_inspect_audio()
                return
            if path.startswith("/api/jobs/") and path.endswith("/cancel"):
                job_id = unquote(path[len("/api/jobs/") : -len("/cancel")]).strip()
                if not job_id or "/" in job_id:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid job_id"})
                    return
                res = self.server.queue.cancel_job(job_id)
                status = HTTPStatus.OK if res.get("ok") else HTTPStatus.NOT_FOUND
                self._send_json(status, res)
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown endpoint: {path}"})
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as exc:  # noqa: BLE001
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})

    def _handle_presets(self) -> None:
        cfg = self.server.config
        bg_presets = {
            name: {
                "id": name,
                "mood_dir": p.mood_dir,
                "base_volume": p.base_volume,
                "highpass_hz": p.highpass_hz,
                "lowpass_hz": p.lowpass_hz,
                "ambient_type": p.ambient_type,
                "ambient_volume": p.ambient_volume,
                "ducking_ratio": p.ducking_ratio,
                "notes": p.notes,
            }
            for name, p in cfg.bg_music.presets.items()
        }
        default_caption = getattr(cfg.captions, "preset", "wordpop") or "wordpop"
        default_safe_zone = str(getattr(cfg.captions, "safe_zone", "universal") or "universal").strip().lower()
        if default_safe_zone not in _VALID_SAFE_ZONES:
            default_safe_zone = "universal"
        default_punch_zoom = bool(getattr(cfg.reframe, "punch_zoom", True))
        default_workers = max(1, min(4, int(getattr(cfg.render, "render_workers", 1))))
        default_trim_silence = bool(getattr(cfg.render, "trim_silence", False))
        default_sfx_enabled = bool(getattr(cfg.render, "sfx_enabled", False))
        default_sfx_preset = str(getattr(cfg.render, "sfx_preset", "subtle") or "subtle").strip().lower()
        if default_sfx_preset not in _VALID_SFX_PRESETS:
            default_sfx_preset = "subtle"
        default_llm_proofread = bool(getattr(cfg.captions, "llm_proofread", False))
        default_export_srt = bool(getattr(cfg.captions, "export_srt", True))
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "default_mode": cfg.reframe.default_mode,
                "modes": [dict(m) for m in LAYOUT_MODES],
                "default_caption_preset": default_caption,
                "caption_presets": [dict(c) for c in CAPTION_PRESETS],
                "safe_zones": list(SAFE_ZONES),
                "default_safe_zone": default_safe_zone,
                "default_punch_zoom": default_punch_zoom,
                "default_max_clips": cfg.detection.max_clips,
                "default_min_virality_score": cfg.detection.min_virality_score,
                "default_highlight_top_k": cfg.detection.highlight_top_k,
                "default_workers": default_workers,
                "default_trim_silence": default_trim_silence,
                "default_sfx_enabled": default_sfx_enabled,
                "default_sfx_preset": default_sfx_preset,
                "sfx_presets": list(SFX_PRESETS),
                "default_llm_proofread": default_llm_proofread,
                "default_export_srt": default_export_srt,
                "bg_music": {
                    "enabled": cfg.bg_music.enabled,
                    "default_preset": cfg.bg_music.preset,
                    "presets": bg_presets,
                },
                "bg_presets": bg_presets,
            },
        )

    def _handle_frame(self, qs: dict[str, list[str]]) -> None:
        source_raw = (qs.get("source") or [""])[0].strip()
        if not source_raw or "\x00" in source_raw:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Missing or invalid 'source' query parameter"})
            return
        if is_url(source_raw):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Frame preview is only supported for local video files"})
            return

        t_raw = (qs.get("t") or ["5"])[0].strip()
        try:
            t_sec = float(t_raw)
        except ValueError:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Query parameter 't' must be a number"})
            return
        if not math.isfinite(t_sec) or t_sec < 0:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Query parameter 't' must be >= 0"})
            return

        src_candidate = Path(source_raw).expanduser()
        if not src_candidate.is_absolute():
            in_dir = self.server.config.resolve_path(self.server.config.paths.input_dir)
            in_candidate = (in_dir / src_candidate).resolve()
            src = in_candidate if in_candidate.is_file() else src_candidate.resolve()
        else:
            src = src_candidate.resolve()

        if src.suffix.lower() not in VIDEO_EXTS:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Unsupported video extension: {src.suffix or '(none)'}"})
            return
        if not src.is_file():
            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Source file not found: {source_raw}"})
            return

        try:
            jpg_bytes, width, height, err = _extract_frame_jpeg(src, t_sec)
        except Exception as exc:  # noqa: BLE001
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"Frame extraction failed: {exc}"})
            return

        if jpg_bytes is None:
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": err or "Frame extraction failed"})
            return

        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(jpg_bytes)))
        self.send_header("X-Video-Width", str(width))
        self.send_header("X-Video-Height", str(height))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(jpg_bytes)

    def _handle_create_job(self) -> None:
        body, err = self._read_json_body()
        if err is not None or body is None:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": err or "Invalid request"})
            return

        cfg = self.server.config
        raw_source = str(body.get("source") or "").strip()
        if not raw_source:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Field 'source' is required"})
            return

        resolved_source = _resolve_studio_source(raw_source, cfg)

        ok, val_err = validate_source(resolved_source, require_absolute_local=True)
        if not ok:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": val_err})
            return

        eff_mode = _normalize_mode(body.get("mode"), cfg.reframe.default_mode)
        if eff_mode is None:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": f"Invalid mode '{body.get('mode')}'. Must be one of {sorted(_VALID_MODES | set(_MODE_ALIASES))}"},
            )
            return

        max_clips: int | None = None
        if body.get("max_clips") not in (None, ""):
            try:
                max_clips = int(body["max_clips"])
            except (TypeError, ValueError):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "max_clips must be an integer"})
                return
            if max_clips < 0:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "max_clips must be >= 0 (0 = unlimited)"})
                return

        clip_len: float | None = None
        if body.get("clip_len") not in (None, ""):
            try:
                clip_len = float(body["clip_len"])
            except (TypeError, ValueError):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "clip_len must be a number"})
                return
            if not math.isfinite(clip_len) or clip_len <= 0:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "clip_len must be > 0"})
                return

        cam_box, box_err = _parse_box_field(body.get("cam_box"), "cam_box")
        if box_err is not None:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": box_err})
            return

        logo_box, logo_err = _parse_box_field(body.get("logo_box"), "logo_box")
        if logo_err is not None:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": logo_err})
            return

        hotwords, hw_err = _parse_hotwords(body.get("hotwords"))
        if hw_err is not None:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": hw_err})
            return

        workers: int | None = None
        raw_workers = body.get("workers")
        if raw_workers not in (None, ""):
            if isinstance(raw_workers, bool):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "workers must be an integer between 1 and 4"})
                return
            try:
                workers = int(raw_workers)
            except (TypeError, ValueError):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "workers must be an integer between 1 and 4"})
                return
            if workers < 1 or workers > 4:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "workers must be between 1 and 4"})
                return

        trim_silence, ts_err = _parse_bool_field(body.get("trim_silence"), "trim_silence")
        if ts_err is not None:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": ts_err})
            return

        sfx_enabled, sfx_en_err = _parse_bool_field(body.get("sfx_enabled"), "sfx_enabled")
        if sfx_en_err is not None:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": sfx_en_err})
            return

        sfx_preset = ""
        raw_sfx_preset = body.get("sfx_preset")
        if raw_sfx_preset not in (None, ""):
            if not isinstance(raw_sfx_preset, str):
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"error": f"Invalid sfx_preset '{raw_sfx_preset}'. Must be one of {list(SFX_PRESETS)}"},
                )
                return
            sfx_preset = raw_sfx_preset.strip().lower()
            if sfx_preset and sfx_preset not in _VALID_SFX_PRESETS:
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"error": f"Invalid sfx_preset '{sfx_preset}'. Must be one of {list(SFX_PRESETS)}"},
                )
                return

        llm_proofread, llm_err = _parse_bool_field(body.get("llm_proofread"), "llm_proofread")
        if llm_err is not None:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": llm_err})
            return

        layout_cuts = str(body.get("layout_cuts") or "").strip()

        caption_preset = str(body.get("caption_preset") or "").strip().lower()
        if caption_preset and caption_preset not in _VALID_CAPTION_PRESETS:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": f"Invalid caption_preset '{caption_preset}'. Must be one of {sorted(_VALID_CAPTION_PRESETS)}"},
            )
            return

        raw_safe_zone = body.get("safe_zone")
        safe_zone = ""
        if raw_safe_zone not in (None, ""):
            if not isinstance(raw_safe_zone, str):
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"error": f"Invalid safe_zone '{raw_safe_zone}'. Must be one of {list(SAFE_ZONES)}"},
                )
                return
            safe_zone = raw_safe_zone.strip().lower()
            if safe_zone and safe_zone not in _VALID_SAFE_ZONES:
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"error": f"Invalid safe_zone '{safe_zone}'. Must be one of {list(SAFE_ZONES)}"},
                )
                return

        punch_zoom, pz_err = _parse_bool_field(body.get("punch_zoom"), "punch_zoom")
        if pz_err is not None:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": pz_err})
            return

        raw_overrides = body.get("overrides")
        if raw_overrides is not None and not isinstance(raw_overrides, dict):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "overrides must be a JSON object"})
            return
        overrides: dict[str, Any] = dict(raw_overrides) if isinstance(raw_overrides, dict) else {}
        for sec_name, sec_val in overrides.items():
            if not isinstance(sec_val, dict):
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"error": f"overrides.{sec_name} must be a JSON object"},
                )
                return
        nested_dict_sections = (
            ("detection", "weights"),
            ("bg_music", "eq"),
            ("bg_music", "ambient_fallback"),
            ("bg_music", "ducking"),
            ("bg_music", "presets"),
        )
        for parent_k, child_k in nested_dict_sections:
            parent_d = overrides.get(parent_k)
            if isinstance(parent_d, dict) and child_k in parent_d and parent_d[child_k] is not None:
                if not isinstance(parent_d[child_k], dict):
                    self._send_json(
                        HTTPStatus.BAD_REQUEST,
                        {"error": f"overrides.{parent_k}.{child_k} must be a JSON object"},
                    )
                    return

        if overrides:
            try:
                apply_overrides(cfg, overrides)
            except (TypeError, ValueError) as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Invalid overrides: {exc}"})
                return

        if clip_len is not None:
            det_ov = dict(overrides.get("detection") or {})
            det_ov["clip_len_sec"] = clip_len
            overrides["detection"] = det_ov

        if hotwords is not None:
            asr_ov = dict(overrides.get("asr") or {})
            asr_ov["hotwords"] = hotwords
            overrides["asr"] = asr_ov

        if caption_preset or safe_zone or llm_proofread is not None:
            cap_ov = dict(overrides.get("captions") or {})
            if caption_preset:
                cap_ov["preset"] = caption_preset
            if safe_zone:
                cap_ov["safe_zone"] = safe_zone
            if llm_proofread is not None:
                cap_ov["llm_proofread"] = llm_proofread
            overrides["captions"] = cap_ov

        if punch_zoom is not None:
            ref_ov = dict(overrides.get("reframe") or {})
            ref_ov["punch_zoom"] = bool(punch_zoom)
            overrides["reframe"] = ref_ov

        if workers is not None or trim_silence is not None or sfx_enabled is not None or sfx_preset:
            ren_ov = dict(overrides.get("render") or {})
            if workers is not None:
                ren_ov["render_workers"] = workers
            if trim_silence is not None:
                ren_ov["trim_silence"] = trim_silence
            if sfx_preset:
                ren_ov["sfx_preset"] = sfx_preset
                if sfx_preset == "none" and sfx_enabled is None:
                    ren_ov["sfx_enabled"] = False
            if sfx_enabled is not None:
                ren_ov["sfx_enabled"] = sfx_enabled
            overrides["render"] = ren_ov

        bg_music_flag = body.get("bg_music")
        bg_preset = body.get("bg_preset")
        if bg_music_flag is not None or bg_preset is not None:
            bg_ov = dict(overrides.get("bg_music") or {})
            if bg_music_flag is False or (isinstance(bg_preset, str) and bg_preset.strip().lower() in ("none", "off")):
                bg_ov["enabled"] = False
            else:
                if bg_music_flag is True:
                    bg_ov["enabled"] = True
                if isinstance(bg_preset, str) and bg_preset.strip():
                    bg_ov["preset"] = bg_preset.strip()
                    if bg_music_flag is None:
                        bg_ov["enabled"] = True
            overrides["bg_music"] = bg_ov

        hook = str(body.get("hook") or "").strip()
        ui_meta: dict[str, Any] = {}
        if cam_box:
            ui_meta["cam_box"] = cam_box
        if logo_box:
            ui_meta["logo_box"] = logo_box
        if layout_cuts and eff_mode == "dynamic":
            ui_meta["layout_cuts"] = layout_cuts
        if hook:
            ui_meta["hook"] = hook
        if clip_len is not None:
            ui_meta["clip_len"] = clip_len
        if ui_meta:
            overrides["_ui"] = ui_meta

        user_id = str(body.get("user_id") or "studio")

        res = self.server.queue.enqueue(
            source=resolved_source,
            user_id=user_id,
            mode=eff_mode,
            max_clips=max_clips,
            overrides=overrides or None,
            require_absolute_local=True,
            export_kits=bool(body.get("export_kits", False)),
            fresh=bool(body.get("fresh", False)),
        )
        if not res.get("ok"):
            self._send_json(HTTPStatus.BAD_REQUEST, res)
            return
        self._send_json(HTTPStatus.ACCEPTED, res)

    def _handle_rerender(self) -> None:
        body, err = self._read_json_body()
        if err is not None or body is None:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": err or "Invalid request"})
            return

        cfg = self.server.config
        raw_source = str(body.get("source") or "").strip()
        if not raw_source:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Field 'source' is required"})
            return

        resolved_source = _resolve_studio_source(raw_source, cfg)
        ok, val_err = validate_source(resolved_source, require_absolute_local=True)
        if not ok:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": val_err})
            return

        try:
            start_sec = float(body["start"])
            end_sec = float(body["end"])
        except (KeyError, TypeError, ValueError):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Fields 'start' and 'end' must be numbers"})
            return
        if not math.isfinite(start_sec) or not math.isfinite(end_sec):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Fields 'start' and 'end' must be finite numbers"})
            return
        if start_sec < 0.0:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Field 'start' must be >= 0"})
            return
        if end_sec <= start_sec:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Field 'end' ({end_sec}) must be greater than 'start' ({start_sec})"})
            return

        eff_mode = _normalize_mode(body.get("mode"), cfg.reframe.default_mode)
        if eff_mode is None:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": f"Invalid mode '{body.get('mode')}'. Must be one of {sorted(_VALID_MODES | set(_MODE_ALIASES))}"},
            )
            return

        cam_box, cam_err = _parse_box_field(body.get("cam_box"), "cam_box")
        if cam_err is not None:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": cam_err})
            return

        logo_box, logo_err = _parse_box_field(body.get("logo_box"), "logo_box")
        if logo_err is not None:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": logo_err})
            return

        caption_style = str(body.get("caption_style") or body.get("caption_preset") or "").strip().lower()
        if caption_style and caption_style not in _VALID_CAPTION_PRESETS:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": f"Invalid caption_style '{caption_style}'. Must be one of {sorted(_VALID_CAPTION_PRESETS)}"},
            )
            return

        safe_zone = ""
        raw_safe_zone = body.get("safe_zone")
        if raw_safe_zone not in (None, ""):
            if not isinstance(raw_safe_zone, str):
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"error": f"Invalid safe_zone '{raw_safe_zone}'. Must be one of {list(SAFE_ZONES)}"},
                )
                return
            safe_zone = raw_safe_zone.strip().lower()
            if safe_zone and safe_zone not in _VALID_SAFE_ZONES:
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"error": f"Invalid safe_zone '{safe_zone}'. Must be one of {list(SAFE_ZONES)}"},
                )
                return

        punch_zoom, pz_err = _parse_bool_field(body.get("punch_zoom"), "punch_zoom")
        if pz_err is not None:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": pz_err})
            return

        trim_silence, ts_err = _parse_bool_field(body.get("trim_silence"), "trim_silence")
        if ts_err is not None:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": ts_err})
            return

        sfx_enabled, sfx_en_err = _parse_bool_field(body.get("sfx_enabled"), "sfx_enabled")
        if sfx_en_err is not None:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": sfx_en_err})
            return

        sfx_preset = ""
        raw_sfx_preset = body.get("sfx_preset")
        if raw_sfx_preset not in (None, ""):
            if not isinstance(raw_sfx_preset, str):
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"error": f"Invalid sfx_preset '{raw_sfx_preset}'. Must be one of {list(SFX_PRESETS)}"},
                )
                return
            sfx_preset = raw_sfx_preset.strip().lower()
            if sfx_preset and sfx_preset not in _VALID_SFX_PRESETS:
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"error": f"Invalid sfx_preset '{sfx_preset}'. Must be one of {list(SFX_PRESETS)}"},
                )
                return

        llm_proofread, llm_err = _parse_bool_field(body.get("llm_proofread"), "llm_proofread")
        if llm_err is not None:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": llm_err})
            return

        bg_music_flag, bg_err = _parse_bool_field(body.get("bg_music"), "bg_music")
        if bg_err is not None:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": bg_err})
            return

        export_kits_flag, ek_err = _parse_bool_field(body.get("export_kits"), "export_kits")
        if ek_err is not None:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": ek_err})
            return

        overrides: dict[str, Any] = {}
        if caption_style or safe_zone or llm_proofread is not None:
            cap_ov: dict[str, Any] = {}
            if caption_style:
                cap_ov["preset"] = caption_style
            if safe_zone:
                cap_ov["safe_zone"] = safe_zone
            if llm_proofread is not None:
                cap_ov["llm_proofread"] = llm_proofread
            overrides["captions"] = cap_ov

        if punch_zoom is not None:
            overrides["reframe"] = {"punch_zoom": bool(punch_zoom)}

        if trim_silence is not None or sfx_enabled is not None or sfx_preset:
            ren_ov: dict[str, Any] = {}
            if trim_silence is not None:
                ren_ov["trim_silence"] = trim_silence
            if sfx_preset:
                ren_ov["sfx_preset"] = sfx_preset
                if sfx_preset == "none" and sfx_enabled is None:
                    ren_ov["sfx_enabled"] = False
            if sfx_enabled is not None:
                ren_ov["sfx_enabled"] = sfx_enabled
            overrides["render"] = ren_ov

        bg_preset = body.get("bg_preset")
        bg_music_arg: bool | None = bg_music_flag
        if bg_music_flag is not None or bg_preset is not None:
            bg_ov: dict[str, Any] = {}
            if bg_music_flag is False or (isinstance(bg_preset, str) and bg_preset.strip().lower() in ("none", "off")):
                bg_ov["enabled"] = False
                bg_music_arg = False
            else:
                if bg_music_flag is True:
                    bg_ov["enabled"] = True
                if isinstance(bg_preset, str) and bg_preset.strip():
                    bg_ov["preset"] = bg_preset.strip()
                    if bg_music_flag is None:
                        bg_ov["enabled"] = True
            overrides["bg_music"] = bg_ov

        hook = str(body.get("hook") or "").strip()
        raw_cuts = str(body.get("layout_cuts") or "").strip()
        eff_layout_cuts = raw_cuts if (raw_cuts and eff_mode == "dynamic") else None

        res = render_segment(
            source=resolved_source,
            start=start_sec,
            end=end_sec,
            config=cfg,
            mode=eff_mode,
            hook=hook,
            bg_music=bg_music_arg,
            cam_box=cam_box or None,
            logo_box=logo_box or None,
            layout_cuts=eff_layout_cuts,
            overrides=overrides or None,
            export_kits=bool(export_kits_flag) if export_kits_flag is not None else False,
        )
        if not isinstance(res, dict) or res.get("error"):
            err_msg = res.get("error") if isinstance(res, dict) else "Re-render failed"
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(err_msg or "Re-render failed")})
            return

        out_dir = cfg.resolve_path(cfg.paths.output_dir).resolve()
        _enrich_job_clips({"result": {"clips": [res]}}, out_dir)
        self._send_json(HTTPStatus.OK, {"ok": True, "clip": res})

    def _handle_inspect_audio(self) -> None:
        body, err = self._read_json_body()
        if err is not None or body is None:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": err or "Invalid request"})
            return

        raw_path = body.get("path")
        if not isinstance(raw_path, str):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Field 'path' must be a string"})
            return

        target_path, status_code, path_err = _resolve_allowed_studio_path(raw_path, self.server.config)
        if path_err is not None or target_path is None:
            self._send_json(status_code, {"error": path_err or "Invalid path"})
            return

        transcribe, tr_err = _parse_bool_field(body.get("transcribe"), "transcribe")
        if tr_err is not None:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": tr_err})
            return

        try:
            res = inspect_audio(target_path, transcribe=bool(transcribe) if transcribe is not None else False)
        except FileNotFoundError as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
            return
        except ValueError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        self._send_json(HTTPStatus.OK, res)

    def _handle_file(self, qs: dict[str, list[str]], *, head_only: bool) -> None:
        raw_path = (qs.get("path") or [""])[0].strip()
        if not raw_path:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Missing 'path' query parameter"})
            return
        if "\x00" in raw_path:
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "Access denied"})
            return

        out_dir = self.server.config.resolve_path(self.server.config.paths.output_dir).resolve()
        candidate = Path(raw_path)
        try:
            target = candidate.resolve() if candidate.is_absolute() else (out_dir / candidate).resolve()
        except OSError:
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "Access denied"})
            return

        if not target.is_relative_to(out_dir) or target == out_dir:
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "Access denied: path outside output directory"})
            return
        if not target.is_file():
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "File not found"})
            return

        file_size = target.stat().st_size
        mime = _guess_mime(target)
        range_hdr = self.headers.get("Range")

        if range_hdr:
            bounds = _parse_range_header(range_hdr, file_size)
            if bounds is None:
                self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                self.send_header("Content-Range", f"bytes */{file_size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            start, end = bounds
            content_len = end - start + 1
            self.send_response(HTTPStatus.PARTIAL_CONTENT)
            self.send_header("Content-Type", mime)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
            self.send_header("Content-Length", str(content_len))
            self.end_headers()
        else:
            start = 0
            end = file_size - 1
            content_len = file_size
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", mime)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(content_len))
            self.end_headers()

        if head_only or content_len <= 0:
            return

        remaining = content_len
        with target.open("rb") as fh:
            fh.seek(start)
            while remaining > 0:
                chunk = fh.read(min(_CHUNK_BYTES, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)


def create_ui_server(
    config: Config,
    host: str = "127.0.0.1",
    port: int = 8765,
    queue: JobQueue | None = None,
) -> StudioHTTPServer:
    """Create a configured local Studio ThreadingHTTPServer bound strictly to (host, port)."""
    owns_queue = queue is None
    job_queue = queue if queue is not None else _build_ui_queue(config)
    return StudioHTTPServer(
        (host, int(port)),
        _StudioRequestHandler,
        config=config,
        queue=job_queue,
        owns_queue=owns_queue,
    )


def shutdown_ui_server(server: ThreadingHTTPServer) -> None:
    """Cleanly stop a running UI server thread and close its socket and owned JobQueue."""
    try:
        server.shutdown()
    except Exception:  # noqa: BLE001
        pass
    server.server_close()


def serve_ui(
    config: Config,
    host: str = "127.0.0.1",
    port: int = 8765,
    open_browser: bool = False,
) -> None:
    """Start the local Studio Web UI server and block until interrupted."""
    server = create_ui_server(config, host=host, port=port)
    bound_host, bound_port = server.server_address[:2]
    url = f"http://{bound_host}:{bound_port}"
    log_err(f"[studio] QuiK-Clip Studio running at {url}")
    if open_browser:
        browser_timer = threading.Timer(0.25, lambda: webbrowser.open(url))
        browser_timer.daemon = True
        browser_timer.start()
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        log_err("[studio] shutting down")
    finally:
        server.server_close()


_STUDIO_HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>QuiK-Clip Studio — Local NLE Workbench</title>
<style>
  :root {
    --bg: #0b0d12;
    --panel: #131722;
    --panel-2: #181e2c;
    --border: #232b3e;
    --border-hi: #34405c;
    --text: #eef2f8;
    --muted: #8a95aa;
    --red: #ef4444;
    --red-hi: #f87171;
    --amber: #f59e0b;
    --green: #10b981;
    --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    --sans: Inter, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  }
  * { box-sizing: border-box; }
  html, body { margin: 0; padding: 0; background: var(--bg); color: var(--text); font-family: var(--sans); font-size: 14px; line-height: 1.45; }
  body { min-height: 100vh; display: flex; flex-direction: column; }

  /* Header */
  .topbar {
    display: flex; align-items: center; justify-content: space-between; gap: 16px;
    padding: 12px 20px; background: var(--panel); border-bottom: 1px solid var(--border);
    position: sticky; top: 0; z-index: 20;
  }
  .brand { display: flex; align-items: center; gap: 10px; font-weight: 700; letter-spacing: 0.04em; font-size: 14px; }
  .rec-dot { width: 9px; height: 9px; border-radius: 50%; background: var(--red); box-shadow: 0 0 10px rgba(239,68,68,.75); }
  .brand small { color: var(--amber); font-family: var(--mono); font-size: 11px; font-weight: 600; padding: 2px 6px; border: 1px solid rgba(245,158,11,.35); border-radius: 4px; }
  .health-pill {
    display: inline-flex; align-items: center; gap: 8px; padding: 5px 10px; border-radius: 999px;
    background: var(--panel-2); border: 1px solid var(--border); font-family: var(--mono); font-size: 11px; color: var(--muted);
  }
  .health-pill .dot { width: 7px; height: 7px; border-radius: 50%; background: var(--amber); }
  .health-pill.ok .dot { background: var(--green); }
  .health-pill.err .dot { background: var(--red); }

  /* Layout */
  .workspace {
    display: grid; grid-template-columns: minmax(360px, 440px) minmax(0, 1fr);
    gap: 16px; padding: 16px 20px 28px; flex: 1; max-width: 1600px; width: 100%; margin: 0 auto;
  }
  @media (max-width: 980px) { .workspace { grid-template-columns: 1fr; } }

  .col { display: flex; flex-direction: column; gap: 14px; min-width: 0; }
  .panel {
    background: var(--panel); border: 1px solid var(--border); border-radius: 10px; overflow: hidden;
  }
  .panel-hd {
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    padding: 10px 14px; border-bottom: 1px solid var(--border); background: rgba(255,255,255,.015);
  }
  .panel-hd h2 {
    margin: 0; font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.09em; color: var(--muted);
  }
  .panel-bd { padding: 14px; display: flex; flex-direction: column; gap: 12px; }

  /* Controls */
  label.fld { display: flex; flex-direction: column; gap: 5px; font-size: 12px; color: var(--muted); }
  input[type="text"], input[type="number"], select {
    width: 100%; background: var(--bg); color: var(--text); border: 1px solid var(--border);
    border-radius: 7px; padding: 8px 10px; font-size: 13px; font-family: inherit; outline: none;
    transition: border-color .15s ease;
  }
  input:focus, select:focus { border-color: var(--amber); }
  .mono { font-family: var(--mono); font-variant-numeric: tabular-nums; }
  .row { display: flex; align-items: center; gap: 8px; }
  .grid-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }

  .seg { display: grid; grid-template-columns: 1fr 1fr; background: var(--bg); border: 1px solid var(--border); border-radius: 7px; padding: 3px; gap: 3px; }
  .seg button {
    border: 0; background: transparent; color: var(--muted); padding: 7px 10px; border-radius: 5px;
    font-size: 12px; font-weight: 600; cursor: pointer;
  }
  .seg button.active { background: var(--panel-2); color: var(--text); box-shadow: inset 0 0 0 1px var(--border-hi); }

  .btn {
    border: 1px solid var(--border-hi); background: var(--panel-2); color: var(--text);
    border-radius: 7px; padding: 8px 12px; font-size: 12px; font-weight: 600; cursor: pointer;
    display: inline-flex; align-items: center; justify-content: center; gap: 6px; white-space: nowrap;
    transition: background .15s, border-color .15s, transform .05s;
  }
  .btn:hover { background: #20283a; border-color: #46557a; }
  .btn:active { transform: translateY(1px); }
  .btn:disabled { opacity: 0.45; cursor: not-allowed; }
  .btn-primary {
    background: var(--red); border-color: var(--red); color: #fff; font-size: 13px; padding: 11px 16px; width: 100%;
    box-shadow: 0 6px 20px rgba(239,68,68,.24);
  }
  .btn-primary:hover { background: #dc2626; border-color: #dc2626; }
  .btn-amber { border-color: rgba(245,158,11,.5); color: var(--amber); }
  .btn-amber:hover { background: rgba(245,158,11,.12); border-color: var(--amber); }
  .btn-danger { border-color: rgba(239,68,68,.5); color: var(--red-hi); }
  .btn-danger:hover { background: rgba(239,68,68,.12); border-color: var(--red); }

  /* Mode pills */
  .pills { display: flex; flex-wrap: wrap; gap: 7px; }
  .pill {
    border: 1px solid var(--border); background: var(--bg); color: var(--muted);
    padding: 7px 11px; border-radius: 7px; font-size: 12px; font-weight: 600; cursor: pointer;
    display: inline-flex; align-items: center; gap: 6px; transition: all .15s;
  }
  .pill:hover { border-color: var(--border-hi); color: var(--text); }
  .pill.active {
    background: rgba(245,158,11,.13); border-color: var(--amber); color: var(--text);
  }
  .pill code { font-family: var(--mono); font-size: 10px; color: var(--amber); opacity: .85; }
  .hint { font-size: 11px; color: var(--muted); }

  .check-row {
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    padding: 8px 10px; background: var(--bg); border: 1px solid var(--border); border-radius: 7px;
  }
  .check-row span { font-size: 12px; color: var(--text); font-weight: 500; }
  .check-row input[type="checkbox"] { width: 16px; height: 16px; accent-color: var(--amber); cursor: pointer; }

  /* Frame Canvas Stage */
  .stage-wrap {
    position: relative; width: 100%; aspect-ratio: 16 / 9; background: #07090d;
    border: 1px solid var(--border); border-radius: 8px; overflow: hidden;
    display: flex; align-items: center; justify-content: center; user-select: none;
  }
  #frameCanvas { width: 100%; height: 100%; display: block; cursor: crosshair; touch-action: none; }
  .stage-empty {
    position: absolute; inset: 0; display: flex; flex-direction: column; align-items: center; justify-content: center;
    gap: 6px; color: var(--muted); font-size: 12px; pointer-events: none; text-align: center; padding: 20px;
  }
  .box-badge {
    font-family: var(--mono); font-size: 11px; padding: 3px 8px; border-radius: 5px;
    background: var(--bg); border: 1px solid var(--border); color: var(--amber);
  }

  /* Progress & Jobs */
  .prog-track { width: 100%; height: 8px; background: var(--bg); border-radius: 999px; overflow: hidden; border: 1px solid var(--border); }
  .prog-fill { height: 100%; width: 0%; background: linear-gradient(90deg, var(--red), var(--amber)); transition: width .25s ease; }
  .status-tag {
    display: inline-block; font-family: var(--mono); font-size: 11px; text-transform: uppercase;
    padding: 2px 7px; border-radius: 4px; background: var(--panel-2); border: 1px solid var(--border); color: var(--amber);
  }
  .status-tag.completed { color: var(--green); border-color: rgba(16,185,129,.4); }
  .status-tag.failed, .status-tag.cancelled, .status-tag.interrupted { color: var(--red-hi); border-color: rgba(239,68,68,.4); }

  .jobs-list { display: flex; flex-direction: column; gap: 6px; max-height: 200px; overflow-y: auto; }
  .job-row {
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    padding: 8px 10px; border-radius: 7px; background: var(--bg); border: 1px solid var(--border);
    cursor: pointer; text-align: left; width: 100%; color: var(--text); font-size: 12px;
  }
  .job-row:hover { border-color: var(--border-hi); }
  .job-row.selected { border-color: var(--amber); background: rgba(245,158,11,.07); }
  .job-src { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; flex: 1; }

  /* Output Clips & 9:16 Player */
  .output-grid { display: grid; grid-template-columns: 272px minmax(0, 1fr); gap: 14px; align-items: start; }
  @media (max-width: 720px) { .output-grid { grid-template-columns: 1fr; } }
  .player-col { display: flex; flex-direction: column; gap: 8px; min-width: 0; }
  .sz-bar {
    display: grid; grid-template-columns: repeat(5, minmax(0, 1fr));
    background: var(--bg); border: 1px solid var(--border); border-radius: 7px; padding: 2px; gap: 2px;
  }
  .sz-bar button {
    border: 0; background: transparent; color: var(--muted); padding: 5px 2px; border-radius: 5px;
    font-size: 10px; font-weight: 600; cursor: pointer; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
    transition: background .15s, color .15s;
  }
  .sz-bar button:hover { color: var(--text); }
  .sz-bar button.active { background: rgba(245,158,11,.16); color: var(--amber); box-shadow: inset 0 0 0 1px rgba(245,158,11,.45); }
  .phone-frame {
    position: relative; width: 100%; aspect-ratio: 9 / 16; background: #05070a; border: 1px solid var(--border-hi);
    border-radius: 12px; overflow: hidden; display: flex; align-items: center; justify-content: center;
  }
  .phone-frame video { width: 100%; height: 100%; object-fit: contain; background: #000; }
  .sz-overlay {
    position: absolute; inset: 0; pointer-events: none; z-index: 4;
    --sz-top: 15%; --sz-bottom: 35%; --sz-right: 18%;
  }
  .sz-mask {
    position: absolute; background: rgba(239, 68, 68, 0.24);
    display: flex; align-items: center; justify-content: center; text-align: center;
    font-family: var(--mono); font-size: 9px; font-weight: 700; letter-spacing: 0.08em;
    color: rgba(254, 202, 202, 0.94); text-shadow: 0 1px 3px rgba(0, 0, 0, 0.85);
  }
  .sz-top { top: 0; left: 0; right: 0; height: var(--sz-top); border-bottom: 1px dashed rgba(248, 113, 113, 0.85); }
  .sz-bottom { bottom: 0; left: 0; right: 0; height: var(--sz-bottom); border-top: 1px dashed rgba(248, 113, 113, 0.85); padding: 0 8px; }
  .sz-right {
    top: var(--sz-top); bottom: var(--sz-bottom); right: 0; width: var(--sz-right);
    border-left: 1px dashed rgba(248, 113, 113, 0.85); overflow: hidden;
  }
  .sz-right span { writing-mode: vertical-rl; text-orientation: mixed; letter-spacing: 0.1em; }
  .sz-safe-box {
    position: absolute; top: var(--sz-top); bottom: var(--sz-bottom); left: 0; right: var(--sz-right);
    border: 1px solid rgba(16, 185, 129, 0.65); box-shadow: inset 0 0 0 1px rgba(16, 185, 129, 0.18);
  }
  .clips-list { display: flex; flex-direction: column; gap: 10px; }
  .clip-card {
    padding: 10px 12px; border-radius: 8px; background: var(--bg); border: 1px solid var(--border);
    display: flex; flex-direction: column; gap: 8px;
  }
  .clip-card.highlighted {
    border-color: rgba(245,158,11,.65);
    background: linear-gradient(180deg, rgba(245,158,11,.10) 0%, var(--bg) 62%);
    box-shadow: 0 0 0 1px rgba(245,158,11,.18), 0 6px 18px rgba(245,158,11,.08);
  }
  .clip-card.active { border-color: var(--amber); }
  .clip-card.highlighted.active {
    border-color: var(--amber);
    box-shadow: 0 0 0 1px rgba(245,158,11,.45), 0 6px 20px rgba(245,158,11,.14);
  }
  .clip-title { font-weight: 600; font-size: 13px; color: var(--text); display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
  .top-badge {
    display: inline-flex; align-items: center; gap: 4px; padding: 2px 7px; border-radius: 5px;
    font-family: var(--mono); font-size: 10px; font-weight: 800; letter-spacing: 0.05em;
    background: linear-gradient(135deg, rgba(245,158,11,.28), rgba(251,191,36,.18));
    border: 1px solid rgba(251,191,36,.75); color: #fde68a;
  }
  .rank-pill {
    display: inline-flex; align-items: center; padding: 1px 6px; border-radius: 4px;
    font-family: var(--mono); font-size: 11px; font-weight: 700;
    background: var(--panel-2); border: 1px solid var(--border-hi); color: var(--muted);
  }
  .clip-card.highlighted .rank-pill {
    color: #fcd34d; border-color: rgba(245,158,11,.5); background: rgba(245,158,11,.14);
  }
  .score-row { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; }
  .vir-badge {
    display: inline-flex; align-items: center; gap: 4px; padding: 2px 7px; border-radius: 5px;
    font-size: 11px; font-weight: 700; letter-spacing: 0.03em;
    background: rgba(16,185,129,.14); border: 1px solid rgba(16,185,129,.45); color: #6ee7b7;
  }
  .vir-badge.mid { background: rgba(245,158,11,.14); border-color: rgba(245,158,11,.45); color: #fcd34d; }
  .vir-badge.low { background: var(--panel-2); border-color: var(--border-hi); color: var(--muted); }
  .score-chip {
    display: inline-flex; align-items: center; gap: 4px; padding: 2px 6px; border-radius: 4px;
    font-size: 10px; color: var(--muted); background: var(--panel-2); border: 1px solid var(--border);
  }
  .score-chip b { color: var(--text); font-weight: 600; }
  .score-chip.bookmark {
    background: rgba(239,68,68,.16); border-color: rgba(239,68,68,.55); color: #fca5a5;
    font-weight: 700; letter-spacing: 0.05em;
  }
  .dl-row { display: flex; flex-wrap: wrap; gap: 6px; }
  .dl-link {
    font-family: var(--mono); font-size: 11px; text-decoration: none; color: var(--text);
    background: var(--panel-2); border: 1px solid var(--border-hi); padding: 4px 8px; border-radius: 5px;
  }
  .dl-link:hover { border-color: var(--amber); color: var(--amber); }
  .err-banner {
    display: none; padding: 8px 10px; border-radius: 7px; font-size: 12px;
    background: rgba(239,68,68,.12); border: 1px solid rgba(239,68,68,.45); color: #fecaca;
  }
  .err-banner.show { display: block; }
  details.adv-box {
    background: var(--bg); border: 1px solid var(--border); border-radius: 8px; overflow: hidden;
  }
  details.adv-box summary {
    padding: 9px 11px; font-size: 12px; font-weight: 700; color: var(--amber); cursor: pointer;
    list-style: none; display: flex; align-items: center; justify-content: space-between;
    user-select: none; background: rgba(245,158,11,.05);
  }
  details.adv-box summary::-webkit-details-marker { display: none; }
  details.adv-box summary::after { content: "▸"; font-size: 11px; color: var(--muted); transition: transform .15s; }
  details.adv-box[open] summary::after { transform: rotate(90deg); }
  .adv-body { padding: 10px 11px; display: flex; flex-direction: column; gap: 9px; border-top: 1px solid var(--border); }
  .qa-badge {
    display: flex; flex-wrap: wrap; align-items: center; gap: 6px; padding: 6px 8px; border-radius: 6px;
    font-family: var(--mono); font-size: 11px; background: rgba(16,185,129,.09);
    border: 1px solid rgba(16,185,129,.35); color: #a7f3d0;
  }
  .qa-badge.warn { background: rgba(245,158,11,.10); border-color: rgba(245,158,11,.45); color: #fde68a; }
  .qa-badge.err { background: rgba(239,68,68,.12); border-color: rgba(239,68,68,.45); color: #fecaca; }
  .tweak-form {
    padding: 10px; border-radius: 7px; background: var(--panel); border: 1px solid var(--border-hi);
    display: flex; flex-direction: column; gap: 8px;
  }
  .tweak-form .grid-2 { gap: 8px; }
  .tweak-form input[type="text"], .tweak-form input[type="number"], .tweak-form select { padding: 6px 8px; font-size: 12px; }
  .hidden { display: none !important; }
</style>
</head>
<body>
  <header class="topbar">
    <div class="brand">
      <span class="rec-dot"></span>
      <span>DROPZONE // QUIK-CLIP STUDIO</span>
      <small>LOCAL NLE</small>
    </div>
    <div id="healthPill" class="health-pill">
      <span class="dot"></span>
      <span id="healthText">Checking GPU &amp; FFmpeg...</span>
    </div>
  </header>

  <main class="workspace">
    <!-- Left Inspector -->
    <section class="col">
      <div class="panel">
        <div class="panel-hd">
          <h2>1. Source Media</h2>
          <button id="refreshRecBtn" class="btn" type="button">Refresh</button>
        </div>
        <div class="panel-bd">
          <div class="seg" role="tablist">
            <button id="tabLocal" class="active" type="button">Local Video</button>
            <button id="tabUrl" type="button">URL (YT / Twitch / Kick)</button>
          </div>
          <div id="localSourcePane" class="col" style="gap:8px;">
            <label class="fld">
              <span>Recordings in input folder</span>
              <select id="recordingSelect"><option value="">Loading recordings...</option></select>
            </label>
            <label class="fld">
              <span>Or absolute local file path</span>
              <input id="localPathInput" class="mono" type="text" placeholder="/path/to/replay.mp4" />
            </label>
          </div>
          <div id="urlSourcePane" class="hidden">
            <label class="fld">
              <span>VOD / Clip URL</span>
              <input id="urlInput" type="text" placeholder="https://www.youtube.com/watch?v=..." />
            </label>
          </div>
        </div>
      </div>

      <div class="panel">
        <div class="panel-hd"><h2>2. Layout Style (9:16)</h2></div>
        <div class="panel-bd">
          <div id="modePills" class="pills"></div>
          <div id="modeDesc" class="hint"></div>
          <div class="check-row">
            <span>Punch-In Zooms (Audio Peaks)</span>
            <input id="punchZoomToggle" type="checkbox" checked />
          </div>
        </div>
      </div>

      <div class="panel">
        <div class="panel-hd"><h2>3. Captions &amp; Audio</h2></div>
        <div class="panel-bd">
          <label class="fld">
            <span>Caption Style</span>
            <select id="captionSelect"></select>
          </label>
          <label class="fld">
            <span>Safe Zone</span>
            <select id="safeZoneSelect">
              <option value="universal" selected>Universal (All Platforms)</option>
              <option value="tiktok">TikTok</option>
              <option value="shorts">YouTube Shorts</option>
              <option value="reels">Instagram Reels</option>
              <option value="none">None</option>
            </select>
          </label>
          <div class="check-row">
            <span>Background Music (DMCA-safe ducked)</span>
            <input id="bgMusicToggle" type="checkbox" checked />
          </div>
          <label class="fld">
            <span>BG Music Preset</span>
            <select id="bgPresetSelect"></select>
          </label>
        </div>
      </div>

      <div class="panel">
        <div class="panel-hd"><h2>4. Clip Parameters</h2></div>
        <div class="panel-bd">
          <div class="grid-2">
            <label class="fld">
              <span>Clip Length (sec)</span>
              <input id="clipLenInput" class="mono" type="number" min="5" max="180" step="1" value="30" />
            </label>
            <label class="fld">
              <span>Max Clips (0 = Unlimited)</span>
              <input id="maxClipsInput" class="mono" type="number" min="0" max="100" step="1" value="0" placeholder="0 = unlimited" />
            </label>
          </div>
          <label class="fld">
            <span>Hook Banner Text (optional)</span>
            <input id="hookInput" type="text" placeholder="Leave blank to auto-derive from speech" />
          </label>
          <div class="check-row">
            <span>Export Publish Kit (.cover.jpg, .edl, .kit.zip)</span>
            <input id="exportKitsToggle" type="checkbox" checked />
          </div>
          <details id="advancedV32" class="adv-box">
            <summary>Advanced (v3.2)</summary>
            <div class="adv-body">
              <label class="fld">
                <span>Hotwords (comma-separated ASR boost)</span>
                <input id="hotwordsInput" type="text" placeholder="e.g. Valorant, Ace, Clutch, Dropzone" />
              </label>
              <label class="fld">
                <span>Logo Box (x,y,w,h watermark protect)</span>
                <input id="logoBoxInput" class="mono" type="text" placeholder="e.g. 24,24,180,60 (optional)" />
              </label>
              <label class="fld">
                <span>Layout Cuts (--mode dynamic)</span>
                <input id="layoutCutsInput" class="mono" type="text" placeholder="e.g. 0:pip,11.5:fullscreen,16.5:pip" />
              </label>
              <label class="fld">
                <span>Workers (1–4 parallel clips)</span>
                <input id="workersInput" class="mono" type="number" min="1" max="4" step="1" value="1" />
              </label>
              <div class="check-row">
                <span>Trim Silence (jump-cut dead air)</span>
                <input id="trimSilenceToggle" type="checkbox" />
              </div>
              <div class="check-row">
                <span>SFX Stingers (hook/punch transitions)</span>
                <input id="sfxEnabledToggle" type="checkbox" />
              </div>
              <label class="fld">
                <span>SFX Preset</span>
                <select id="sfxPresetSelect">
                  <option value="subtle" selected>subtle</option>
                  <option value="punchy">punchy</option>
                  <option value="none">none</option>
                </select>
              </label>
              <div class="check-row">
                <span>LLM Proofread (fix ASR caption typos)</span>
                <input id="llmProofreadToggle" type="checkbox" />
              </div>
            </div>
          </details>
          <div id="formError" class="err-banner"></div>
          <button id="renderBtn" class="btn btn-primary" type="button">Render Clips</button>
        </div>
      </div>
    </section>

    <!-- Right Monitor & Render Output -->
    <section class="col">
      <div class="panel">
        <div class="panel-hd">
          <h2>Source Monitor &amp; Facecam Box</h2>
          <div class="row">
            <span id="camBoxBadge" class="box-badge">cam_box: AUTO</span>
            <button id="clearBoxBtn" class="btn" type="button">Clear Box (Auto)</button>
          </div>
        </div>
        <div class="panel-bd">
          <div class="row" style="flex-wrap:wrap;">
            <label class="row" style="font-size:12px;color:var(--muted);">
              <span>Frame @</span>
              <input id="frameTimeInput" class="mono" type="number" min="0" step="1" value="5" style="width:82px;" />
              <span>s</span>
            </label>
            <button id="loadFrameBtn" class="btn btn-amber" type="button">Load Frame</button>
            <span id="frameDims" class="hint mono" style="margin-left:auto;">Drag rectangle on frame to lock facecam coordinates</span>
          </div>
          <div class="stage-wrap">
            <canvas id="frameCanvas" width="960" height="540"></canvas>
            <div id="stageEmpty" class="stage-empty">
              <strong>No preview frame loaded</strong>
              <span>Select a local recording and click <b>Load Frame</b>, then drag over your facecam to set exact pixel bounds.</span>
            </div>
          </div>
        </div>
      </div>

      <div class="panel">
        <div class="panel-hd">
          <h2>Render Queue &amp; Live Progress</h2>
          <button id="cancelJobBtn" class="btn btn-danger hidden" type="button">Cancel Job</button>
        </div>
        <div class="panel-bd">
          <div id="activeJobBox" class="col" style="gap:8px;">
            <div class="row" style="justify-content:space-between;">
              <div class="row">
                <span id="activeStatusTag" class="status-tag">IDLE</span>
                <span id="activeStageText" class="hint mono">No job selected</span>
              </div>
              <span id="activePctText" class="mono" style="font-size:12px;color:var(--text);">0%</span>
            </div>
            <div class="prog-track"><div id="progFill" class="prog-fill"></div></div>
            <div id="activeJobError" class="err-banner"></div>
          </div>
          <div style="border-top:1px solid var(--border);padding-top:10px;">
            <div class="row" style="justify-content:space-between;margin-bottom:6px;">
              <span class="hint" style="text-transform:uppercase;letter-spacing:.07em;font-weight:700;">Recent Jobs</span>
              <button id="refreshJobsBtn" class="btn" type="button" style="padding:4px 8px;font-size:11px;">Refresh</button>
            </div>
            <div id="jobsList" class="jobs-list"><div class="hint">No jobs yet.</div></div>
          </div>
        </div>
      </div>

      <div class="panel">
        <div class="panel-hd">
          <h2>9:16 Output Clips</h2>
          <span id="clipCountBadge" class="hint mono">0 clips</span>
        </div>
        <div class="panel-bd">
          <div id="outputEmpty" class="hint">Rendered clips will appear here with inline 9:16 preview and downloads.</div>
          <div id="outputDeck" class="output-grid hidden">
            <div class="player-col">
              <div class="sz-bar" id="safeZoneOverlayToggle" role="group" aria-label="Safe-Zone Preview Overlay">
                <button type="button" class="active" data-sz="off">Off</button>
                <button type="button" data-sz="universal">Universal</button>
                <button type="button" data-sz="tiktok">TikTok</button>
                <button type="button" data-sz="shorts">Shorts</button>
                <button type="button" data-sz="reels">Reels</button>
              </div>
              <div class="phone-frame">
                <video id="clipPlayer" controls playsinline preload="metadata"></video>
                <div id="safeZoneOverlay" class="sz-overlay hidden" aria-hidden="true">
                  <div class="sz-mask sz-top"><span>TOP UI</span></div>
                  <div class="sz-mask sz-right"><span>ACTIONS</span></div>
                  <div class="sz-mask sz-bottom"><span>CAPTION / HANDLE UI</span></div>
                  <div class="sz-safe-box"></div>
                </div>
              </div>
            </div>
            <div id="clipsList" class="clips-list"></div>
          </div>
        </div>
      </div>
    </section>
  </main>

<script>
(() => {
  const $ = (id) => document.getElementById(id);
  const TERMINAL = new Set(["completed", "failed", "cancelled", "partial", "interrupted"]);

  const SAFE_ZONE_LABELS = {
    universal: "Universal (All Platforms)",
    tiktok: "TikTok",
    shorts: "YouTube Shorts",
    reels: "Instagram Reels",
    none: "None",
  };
  const SAFE_ZONE_MASKS = {
    universal: { top: "15%", bottom: "35%", right: "18%" },
    tiktok:    { top: "12.5%", bottom: "30%", right: "13%" },
    shorts:    { top: "15%", bottom: "35%", right: "18%" },
    reels:     { top: "14%", bottom: "35%", right: "6%" },
  };

  const state = {
    sourceType: "local",
    mode: "split",
    modes: [],
    captionPresets: [],
    sfxPresets: ["subtle", "punchy", "none"],
    camBox: null,       // {x, y, w, h} in exact source pixels
    frameImg: null,
    srcW: 0,
    srcH: 0,
    dragging: false,
    dragStart: null,
    dragCur: null,
    activeJobId: null,
    activeJobSource: "",
    activeClips: [],
    qaByClip: {},
    openTweakIdx: null,
    pollTimer: null,
    selectedClipPath: null,
    overlaySafeZone: "off",
  };

  function esc(s) {
    return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;" }[c]));
  }
  function fmtBytes(b) {
    if (!Number.isFinite(b) || b <= 0) return "0 B";
    const u = ["B", "KB", "MB", "GB"];
    let i = 0, v = b;
    while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
    return `${v.toFixed(i ? 1 : 0)} ${u[i]}`;
  }
  function fileUrl(path) { return `/api/file?path=${encodeURIComponent(path)}`; }
  function showFormError(msg) {
    const el = $("formError");
    if (!msg) { el.textContent = ""; el.classList.remove("show"); return; }
    el.textContent = msg;
    el.classList.add("show");
  }

  function currentSource() {
    if (state.sourceType === "url") return $("urlInput").value.trim();
    return $("localPathInput").value.trim() || $("recordingSelect").value.trim();
  }

  // Source tabs
  function setSourceType(kind) {
    state.sourceType = kind;
    $("tabLocal").classList.toggle("active", kind === "local");
    $("tabUrl").classList.toggle("active", kind === "url");
    $("localSourcePane").classList.toggle("hidden", kind !== "local");
    $("urlSourcePane").classList.toggle("hidden", kind !== "url");
  }
  $("tabLocal").onclick = () => setSourceType("local");
  $("tabUrl").onclick = () => setSourceType("url");
  $("recordingSelect").onchange = () => {
    if ($("recordingSelect").value) $("localPathInput").value = $("recordingSelect").value;
  };

  // Health & Presets & Recordings
  async function loadHealth() {
    const pill = $("healthPill");
    try {
      const r = await fetch("/api/health");
      const d = await r.json();
      if (d.ok) {
        pill.className = "health-pill ok";
        $("healthText").textContent = d.gpu ? `GPU: ${d.gpu}` : "FFmpeg Ready (CPU)";
      } else {
        pill.className = "health-pill err";
        $("healthText").textContent = d.error || "Check FFmpeg / CUDA";
      }
    } catch {
      pill.className = "health-pill err";
      $("healthText").textContent = "Server unreachable";
    }
  }

  function renderModePills() {
    const wrap = $("modePills");
    wrap.innerHTML = "";
    for (const m of state.modes) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "pill" + (state.mode === m.id ? " active" : "");
      btn.innerHTML = `<span>${esc(m.label)}</span><code>${esc(m.alias || m.id)}</code>`;
      btn.onclick = () => { state.mode = m.id; renderModePills(); };
      wrap.appendChild(btn);
    }
    const active = state.modes.find((m) => m.id === state.mode);
    $("modeDesc").textContent = active ? active.description : "";
  }

  async function loadPresets() {
    const r = await fetch("/api/presets");
    const d = await r.json();
    state.modes = d.modes || [];
    state.mode = d.default_mode || "split";
    renderModePills();

    const capSel = $("captionSelect");
    capSel.innerHTML = "";
    state.captionPresets = Array.isArray(d.caption_presets) ? d.caption_presets : [];
    for (const c of state.captionPresets) {
      const opt = document.createElement("option");
      opt.value = c.id;
      opt.textContent = `${c.label} — ${c.description}`;
      if (c.id === (d.default_caption_preset || "wordpop")) opt.selected = true;
      capSel.appendChild(opt);
    }

    const szSel = $("safeZoneSelect");
    const safeZones = Array.isArray(d.safe_zones) && d.safe_zones.length
      ? d.safe_zones
      : ["universal", "tiktok", "shorts", "reels", "none"];
    const defSz = d.default_safe_zone || "universal";
    szSel.innerHTML = "";
    for (const sz of safeZones) {
      const opt = document.createElement("option");
      opt.value = sz;
      opt.textContent = SAFE_ZONE_LABELS[sz] || sz;
      if (sz === defSz) opt.selected = true;
      szSel.appendChild(opt);
    }
    if (typeof d.default_punch_zoom === "boolean") {
      $("punchZoomToggle").checked = d.default_punch_zoom;
    }
    if (typeof d.default_max_clips === "number") {
      $("maxClipsInput").value = String(Math.max(0, d.default_max_clips));
    }
    if (typeof d.default_workers === "number") {
      $("workersInput").value = String(Math.max(1, Math.min(4, d.default_workers)));
    }
    if (typeof d.default_trim_silence === "boolean") {
      $("trimSilenceToggle").checked = d.default_trim_silence;
    }
    if (typeof d.default_sfx_enabled === "boolean") {
      $("sfxEnabledToggle").checked = d.default_sfx_enabled;
    }
    const sfxSel = $("sfxPresetSelect");
    state.sfxPresets = Array.isArray(d.sfx_presets) && d.sfx_presets.length
      ? d.sfx_presets
      : ["subtle", "punchy", "none"];
    const defSfx = d.default_sfx_preset || "subtle";
    sfxSel.innerHTML = "";
    for (const sp of state.sfxPresets) {
      const opt = document.createElement("option");
      opt.value = sp;
      opt.textContent = sp;
      if (sp === defSfx) opt.selected = true;
      sfxSel.appendChild(opt);
    }
    syncSfxSelect();
    if (typeof d.default_llm_proofread === "boolean") {
      $("llmProofreadToggle").checked = d.default_llm_proofread;
    }

    const bgSel = $("bgPresetSelect");
    bgSel.innerHTML = "";
    const bgInfo = d.bg_music || {};
    $("bgMusicToggle").checked = bgInfo.enabled !== false;
    const presets = bgInfo.presets || d.bg_presets || {};
    for (const [key, val] of Object.entries(presets)) {
      const opt = document.createElement("option");
      opt.value = key;
      opt.textContent = val.notes ? `${key} — ${val.notes}` : key;
      if (key === bgInfo.default_preset) opt.selected = true;
      bgSel.appendChild(opt);
    }
    syncBgSelect();
  }

  function syncBgSelect() {
    $("bgPresetSelect").disabled = !$("bgMusicToggle").checked;
  }
  function syncSfxSelect() {
    $("sfxPresetSelect").disabled = !$("sfxEnabledToggle").checked;
  }
  $("bgMusicToggle").onchange = syncBgSelect;
  $("sfxEnabledToggle").onchange = syncSfxSelect;

  async function loadRecordings() {
    const sel = $("recordingSelect");
    try {
      const r = await fetch("/api/recordings");
      const d = await r.json();
      const recs = d.recordings || [];
      sel.innerHTML = "";
      if (!recs.length) {
        sel.innerHTML = `<option value="">No videos in ${esc(d.directory || "input/")}</option>`;
        return;
      }
      for (const rec of recs) {
        const opt = document.createElement("option");
        opt.value = rec.path;
        opt.textContent = `${rec.name} (${fmtBytes(rec.size)})`;
        sel.appendChild(opt);
      }
      if (!$("localPathInput").value) $("localPathInput").value = recs[0].path;
    } catch {
      sel.innerHTML = `<option value="">Failed to load recordings</option>`;
    }
  }
  $("refreshRecBtn").onclick = loadRecordings;

  // Interactive Frame Preview + Facecam Box
  const canvas = $("frameCanvas");
  const ctx = canvas.getContext("2d");

  function updateCamBoxBadge() {
    const b = state.camBox;
    $("camBoxBadge").textContent = b ? `cam_box: ${b.x},${b.y},${b.w},${b.h}` : "cam_box: AUTO";
  }

  function drawStage(previewRect) {
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    if (!state.frameImg) return;
    ctx.drawImage(state.frameImg, 0, 0, canvas.width, canvas.height);

    let r = previewRect;
    if (!r && state.camBox && state.srcW > 0 && state.srcH > 0) {
      const sx = canvas.width / state.srcW;
      const sy = canvas.height / state.srcH;
      r = {
        x: state.camBox.x * sx,
        y: state.camBox.y * sy,
        w: state.camBox.w * sx,
        h: state.camBox.h * sy,
      };
    }
    if (!r || r.w < 2 || r.h < 2) return;

    // Scrim outside facecam selection
    ctx.save();
    ctx.fillStyle = "rgba(5, 7, 12, 0.45)";
    ctx.beginPath();
    ctx.rect(0, 0, canvas.width, canvas.height);
    ctx.rect(r.x, r.y, r.w, r.h);
    ctx.fill("evenodd");

    ctx.strokeStyle = "#f59e0b";
    ctx.lineWidth = 2.5;
    ctx.strokeRect(r.x, r.y, r.w, r.h);

    // Corner ticks
    const tick = Math.min(14, r.w / 3, r.h / 3);
    ctx.strokeStyle = "#ef4444";
    ctx.lineWidth = 3;
    const corners = [
      [r.x, r.y, 1, 1], [r.x + r.w, r.y, -1, 1],
      [r.x, r.y + r.h, 1, -1], [r.x + r.w, r.y + r.h, -1, -1],
    ];
    for (const [cx, cy, dx, dy] of corners) {
      ctx.beginPath();
      ctx.moveTo(cx + dx * tick, cy);
      ctx.lineTo(cx, cy);
      ctx.lineTo(cx, cy + dy * tick);
      ctx.stroke();
    }

    // Live source-pixel label
    const sx = state.srcW / canvas.width;
    const sy = state.srcH / canvas.height;
    const label = `${Math.round(r.x * sx)},${Math.round(r.y * sy)}  ${Math.round(r.w * sx)}x${Math.round(r.h * sy)}`;
    ctx.font = "600 12px ui-monospace, SFMono-Regular, Menlo, monospace";
    const tw = ctx.measureText(label).width + 12;
    const ly = r.y > 24 ? r.y - 22 : r.y + 4;
    ctx.fillStyle = "rgba(11, 13, 18, 0.88)";
    ctx.fillRect(r.x, ly, tw, 18);
    ctx.fillStyle = "#f59e0b";
    ctx.fillText(label, r.x + 6, ly + 13);
    ctx.restore();
  }

  function canvasPoint(evt) {
    const rect = canvas.getBoundingClientRect();
    const x = Math.max(0, Math.min(canvas.width, (evt.clientX - rect.left) * (canvas.width / rect.width)));
    const y = Math.max(0, Math.min(canvas.height, (evt.clientY - rect.top) * (canvas.height / rect.height)));
    return { x, y };
  }

  function normRect(a, b) {
    return {
      x: Math.min(a.x, b.x),
      y: Math.min(a.y, b.y),
      w: Math.abs(b.x - a.x),
      h: Math.abs(b.y - a.y),
    };
  }

  canvas.addEventListener("pointerdown", (e) => {
    if (!state.frameImg) return;
    canvas.setPointerCapture(e.pointerId);
    state.dragging = true;
    state.dragStart = canvasPoint(e);
    state.dragCur = state.dragStart;
  });
  canvas.addEventListener("pointermove", (e) => {
    if (!state.dragging) return;
    state.dragCur = canvasPoint(e);
    drawStage(normRect(state.dragStart, state.dragCur));
  });
  canvas.addEventListener("pointerup", (e) => {
    if (!state.dragging) return;
    state.dragging = false;
    state.dragCur = canvasPoint(e);
    const r = normRect(state.dragStart, state.dragCur);
    if (r.w >= 6 && r.h >= 6 && state.srcW > 0 && state.srcH > 0) {
      const sx = state.srcW / canvas.width;
      const sy = state.srcH / canvas.height;
      const x = Math.max(0, Math.min(state.srcW - 2, Math.round(r.x * sx)));
      const y = Math.max(0, Math.min(state.srcH - 2, Math.round(r.y * sy)));
      const w = Math.max(2, Math.min(state.srcW - x, Math.round(r.w * sx)));
      const h = Math.max(2, Math.min(state.srcH - y, Math.round(r.h * sy)));
      state.camBox = { x, y, w, h };
      updateCamBoxBadge();
    }
    drawStage();
  });

  $("clearBoxBtn").onclick = () => {
    state.camBox = null;
    updateCamBoxBadge();
    drawStage();
  };

  $("loadFrameBtn").onclick = async () => {
    showFormError("");
    const src = currentSource();
    if (!src) { showFormError("Select a local video first to load a preview frame."); return; }
    if (src.includes("://")) { showFormError("Frame preview works with local video files."); return; }
    const t = Math.max(0, Number($("frameTimeInput").value) || 0);
    $("loadFrameBtn").disabled = true;
    try {
      const resp = await fetch(`/api/frame?source=${encodeURIComponent(src)}&t=${encodeURIComponent(t)}`);
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({ error: `HTTP ${resp.status}` }));
        showFormError(err.error || "Failed to load frame");
        return;
      }
      const hdrW = parseInt(resp.headers.get("X-Video-Width") || "0", 10);
      const hdrH = parseInt(resp.headers.get("X-Video-Height") || "0", 10);
      const blob = await resp.blob();
      const objUrl = URL.createObjectURL(blob);
      const img = new Image();
      img.onload = () => {
        URL.revokeObjectURL(objUrl);
        state.frameImg = img;
        state.srcW = hdrW || img.naturalWidth;
        state.srcH = hdrH || img.naturalHeight;
        canvas.width = 960;
        canvas.height = Math.round(960 * (state.srcH / Math.max(1, state.srcW)));
        $("stageEmpty").classList.add("hidden");
        $("frameDims").textContent = `Source: ${state.srcW}x${state.srcH}px — drag over facecam`;
        drawStage();
      };
      img.src = objUrl;
    } catch (e) {
      showFormError(`Frame request failed: ${e.message}`);
    } finally {
      $("loadFrameBtn").disabled = false;
    }
  };

  // Jobs & Rendering
  async function loadJobs() {
    try {
      const r = await fetch("/api/jobs?limit=15");
      const d = await r.json();
      const jobs = d.jobs || [];
      const wrap = $("jobsList");
      if (!jobs.length) {
        wrap.innerHTML = `<div class="hint">No jobs yet.</div>`;
        return;
      }
      wrap.innerHTML = "";
      for (const j of jobs) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "job-row" + (j.job_id === state.activeJobId ? " selected" : "");
        const srcName = String(j.source || "").split(/[\\/]/).pop() || j.source;
        const pct = Math.round((Number(j.progress) || 0) * 100);
        btn.innerHTML = `
          <span class="status-tag ${esc(j.status)}">${esc(j.status)}</span>
          <span class="job-src mono" title="${esc(j.source)}">${esc(srcName)}</span>
          <span class="mono hint">${pct}%</span>
        `;
        btn.onclick = () => selectJob(j.job_id);
        wrap.appendChild(btn);
      }
    } catch { /* ignore */ }
  }
  $("refreshJobsBtn").onclick = loadJobs;

  function setOverlaySafeZone(mode) {
    const key = SAFE_ZONE_MASKS[mode] ? mode : "off";
    state.overlaySafeZone = key;
    const bar = $("safeZoneOverlayToggle");
    for (const btn of bar.querySelectorAll("button[data-sz]")) {
      btn.classList.toggle("active", btn.dataset.sz === key);
    }
    const ov = $("safeZoneOverlay");
    if (key === "off") {
      ov.classList.add("hidden");
      return;
    }
    const spec = SAFE_ZONE_MASKS[key];
    ov.style.setProperty("--sz-top", spec.top);
    ov.style.setProperty("--sz-bottom", spec.bottom);
    ov.style.setProperty("--sz-right", spec.right);
    ov.classList.remove("hidden");
  }
  $("safeZoneOverlayToggle").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-sz]");
    if (btn) setOverlaySafeZone(btn.dataset.sz);
  });

  function renderScoreBreakdown(sb, fallbackVirality) {
    const hasSb = sb && typeof sb === "object";
    const rawVir = hasSb && sb.virality != null ? sb.virality : fallbackVirality;
    if (!hasSb && rawVir == null) return "";
    const vir = Math.round(Number(rawVir ?? 0));
    const badgeTone = vir >= 80 ? "" : (vir >= 55 ? "mid" : "low");
    const chips = [`<span class="vir-badge ${badgeTone} mono" title="Virality Score">${vir}/100</span>`];
    if (hasSb && sb.energy != null) chips.push(`<span class="score-chip mono">Energy <b>${Math.round(Number(sb.energy))}</b></span>`);
    if (hasSb && sb.hook != null) chips.push(`<span class="score-chip mono">Hook <b>${Math.round(Number(sb.hook))}</b></span>`);
    if (hasSb && sb.chat != null) chips.push(`<span class="score-chip mono">Chat <b>${Math.round(Number(sb.chat))}</b></span>`);
    if (hasSb && Number(sb.voice_bookmark || 0) > 0) {
      chips.push(`<span class="score-chip bookmark mono">VOICE BOOKMARK</span>`);
    }
    return `<div class="score-row">${chips.join("")}</div>`;
  }

  function renderQaBadgeHtml(qa) {
    if (!qa) return "";
    if (qa.error) {
      return `<div class="qa-badge err">Audio QA error: ${esc(qa.error)}</div>`;
    }
    const loud = qa.loudness || {};
    const vad = qa.vad || {};
    const asr = qa.asr || {};
    const parts = [];
    if (loud.lufs != null) parts.push(`${Number(loud.lufs).toFixed(1)} LUFS`);
    if (loud.true_peak_db != null) parts.push(`Peak ${Number(loud.true_peak_db).toFixed(1)} dB`);
    else if (loud.peak_level_db != null) parts.push(`Peak ${Number(loud.peak_level_db).toFixed(1)} dB`);
    if (vad.silence_pct != null) parts.push(`${Math.round(Number(vad.silence_pct))}% silence`);
    const warns = Array.isArray(qa.warnings) ? qa.warnings : [];
    const lowWords = Array.isArray(asr.low_confidence_words) ? asr.low_confidence_words : [];
    const hasClip = warns.some((w) => String(w).toLowerCase().includes("clipping")) || Number(loud.clipped_samples || 0) > 0;
    const isWarn = warns.length > 0 || hasClip || lowWords.length > 0;
    const warnNotes = [];
    if (hasClip) warnNotes.push("CLIPPING");
    if (lowWords.length > 0) warnNotes.push(`${lowWords.length} low-conf word${lowWords.length === 1 ? "" : "s"}`);
    if (!warnNotes.length && warns.length > 0) warnNotes.push(`${warns.length} warning${warns.length === 1 ? "" : "s"}`);
    const summary = parts.length ? parts.join(" · ") : "Audio OK";
    const warnHtml = warnNotes.length ? ` · <b>⚠ ${esc(warnNotes.join(", "))}</b>` : "";
    return `<div class="qa-badge${isWarn ? " warn" : ""}" title="${esc(warns.join(" | "))}">${esc(summary)}${warnHtml}</div>`;
  }

  function renderClips(clips) {
    const list = (Array.isArray(clips) ? [...clips] : []).sort((a, b) => {
      const ra = Number(a.virality_rank || 0);
      const rb = Number(b.virality_rank || 0);
      if (ra > 0 && rb > 0 && ra !== rb) return ra - rb;
      if (Boolean(a.highlighted) !== Boolean(b.highlighted)) return a.highlighted ? -1 : 1;
      const va = Number(a.virality ?? (a.score_breakdown && a.score_breakdown.virality) ?? 0);
      const vb = Number(b.virality ?? (b.score_breakdown && b.score_breakdown.virality) ?? 0);
      return vb - va;
    });
    state.activeClips = list;
    const hiCount = list.filter((c) => Boolean(c.highlighted)).length;
    const countLabel = `${list.length} clip${list.length === 1 ? "" : "s"}`;
    $("clipCountBadge").textContent = hiCount > 0 ? `${countLabel} · ★ ${hiCount} top` : countLabel;
    if (!list.length) {
      $("outputEmpty").classList.remove("hidden");
      $("outputDeck").classList.add("hidden");
      return;
    }
    $("outputEmpty").classList.add("hidden");
    $("outputDeck").classList.remove("hidden");

    const wrap = $("clipsList");
    wrap.innerHTML = "";
    const firstClip = list[0].clip;
    if (!state.selectedClipPath || !list.some((c) => c.clip === state.selectedClipPath)) {
      state.selectedClipPath = firstClip;
      if (firstClip) $("clipPlayer").src = fileUrl(firstClip);
    }

    const modeOpts = state.modes.length
      ? state.modes.map((m) => ({ id: m.id, label: m.label }))
      : [{ id: "split", label: "Smart Split (Default)" }, { id: "blur", label: "Cinema Blur (First Fallback)" }, { id: "greenscreen", label: "Gameplay + Facecam PiP" }, { id: "track", label: "IRL / Facecam Focus" }, { id: "dynamic", label: "Experimental Mid-Clip Cut" }];
    const capOpts = state.captionPresets.length
      ? state.captionPresets.map((p) => ({ id: p.id, label: p.label }))
      : [{ id: "wordpop", label: "WordPop" }, { id: "hormozi", label: "Hormozi" }, { id: "mrbeast", label: "MrBeast" }, { id: "minimal", label: "Minimal" }, { id: "neon", label: "Neon" }];

    list.forEach((c, idx) => {
      const card = document.createElement("div");
      const isHi = Boolean(c.highlighted);
      card.className = "clip-card" + (isHi ? " highlighted" : "") + (c.clip === state.selectedClipPath ? " active" : "");
      const links = [];
      if (c.clip) links.push(["MP4", c.clip]);
      if (c.srt) links.push(["SRT", c.srt]);
      if (c.kit_path) links.push(["KIT.ZIP", c.kit_path]);
      if (c.edl_path || c.edl) links.push(["EDL", c.edl_path || c.edl]);
      if (c.fcpxml_path || c.fcpxml) links.push(["FCPXML", c.fcpxml_path || c.fcpxml]);
      if (c.cover) links.push(["COVER", c.cover]);

      const startNum = Number(c.start ?? 0);
      const endNum = Number(c.end ?? 0);
      const start = startNum.toFixed(1);
      const end = endNum.toFixed(1);
      const rankNum = Number(c.virality_rank || (idx + 1));
      const badgeLabel = isHi ? esc(c.badge || "TOP 5") : "";
      const topBadgeHtml = badgeLabel ? `<span class="top-badge">★ ${badgeLabel}</span>` : "";
      const scoreHtml = renderScoreBreakdown(c.score_breakdown, c.virality);
      const qaHtml = c.clip && state.qaByClip[c.clip] ? renderQaBadgeHtml(state.qaByClip[c.clip]) : "";
      const isTweakOpen = state.openTweakIdx === idx;
      const curMode = c.mode || state.mode || "split";
      const curCap = $("captionSelect").value || "wordpop";
      const curSfx = $("sfxEnabledToggle").checked ? ($("sfxPresetSelect").value || "subtle") : "none";

      card.innerHTML = `
        <div class="row" style="justify-content:space-between;">
          <div class="clip-title"><span class="rank-pill">#${rankNum}</span>${topBadgeHtml}<span>${esc(c.hook || "Rendered Clip")}</span></div>
          <span class="hint mono">${start}s – ${end}s · ${esc(c.mode || "")}</span>
        </div>
        ${scoreHtml}
        <div class="qa-slot">${qaHtml}</div>
        <div class="dl-row">
          <button class="btn" type="button" data-play="${esc(c.clip || "")}">Preview</button>
          <button class="btn" type="button" data-qa="${esc(c.clip || "")}">Audio QA</button>
          <button class="btn btn-amber" type="button" data-tweak="${idx}">${isTweakOpen ? "Close Tweak" : "Tweak"}</button>
          ${links.map(([lbl, p]) => `<a class="dl-link" href="${fileUrl(p)}" download>${esc(lbl)}</a>`).join("")}
        </div>
        <div class="tweak-form${isTweakOpen ? "" : " hidden"}">
          <div class="grid-2">
            <label class="fld"><span>Start (s)</span><input data-tf="start" class="mono" type="number" min="0" step="0.5" value="${start}" /></label>
            <label class="fld"><span>End (s)</span><input data-tf="end" class="mono" type="number" min="0.5" step="0.5" value="${end}" /></label>
          </div>
          <label class="fld"><span>Hook</span><input data-tf="hook" type="text" value="${esc(c.hook || "")}" placeholder="Auto-derive if blank" /></label>
          <div class="grid-2">
            <label class="fld"><span>Mode</span><select data-tf="mode">${modeOpts.map((m) => `<option value="${esc(m.id)}"${m.id === curMode ? " selected" : ""}>${esc(m.label)}</option>`).join("")}</select></label>
            <label class="fld"><span>Captions</span><select data-tf="caption_style">${capOpts.map((p) => `<option value="${esc(p.id)}"${p.id === curCap ? " selected" : ""}>${esc(p.label)}</option>`).join("")}</select></label>
          </div>
          <div class="grid-2">
            <label class="check-row"><span>Trim Silence</span><input data-tf="trim_silence" type="checkbox"${$("trimSilenceToggle").checked ? " checked" : ""} /></label>
            <label class="fld"><span>SFX</span><select data-tf="sfx_preset"><option value="none"${curSfx === "none" ? " selected" : ""}>none</option><option value="subtle"${curSfx === "subtle" ? " selected" : ""}>subtle</option><option value="punchy"${curSfx === "punchy" ? " selected" : ""}>punchy</option></select></label>
          </div>
          <div class="err-banner" data-tf-err></div>
          <button class="btn btn-primary" type="button" data-rerender="${idx}">Re-render Clip</button>
        </div>
      `;

      const playBtn = card.querySelector("[data-play]");
      if (playBtn && c.clip) {
        playBtn.onclick = () => {
          state.selectedClipPath = c.clip;
          $("clipPlayer").src = fileUrl(c.clip);
          $("clipPlayer").play().catch(() => {});
          renderClips(state.activeClips);
        };
      }

      const qaBtn = card.querySelector("[data-qa]");
      const qaSlot = card.querySelector(".qa-slot");
      if (qaBtn && c.clip) {
        qaBtn.onclick = async () => {
          qaBtn.disabled = true;
          qaBtn.textContent = "Checking...";
          try {
            const resp = await fetch("/api/inspect-audio", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ path: c.clip, transcribe: false }),
            });
            const data = await resp.json();
            if (!resp.ok || data.error) {
              state.qaByClip[c.clip] = { error: data.error || `HTTP ${resp.status}` };
            } else {
              state.qaByClip[c.clip] = data;
            }
            qaSlot.innerHTML = renderQaBadgeHtml(state.qaByClip[c.clip]);
          } catch (e) {
            state.qaByClip[c.clip] = { error: e.message };
            qaSlot.innerHTML = renderQaBadgeHtml(state.qaByClip[c.clip]);
          } finally {
            qaBtn.disabled = false;
            qaBtn.textContent = "Audio QA";
          }
        };
      }

      const tweakBtn = card.querySelector("[data-tweak]");
      if (tweakBtn) {
        tweakBtn.onclick = () => {
          state.openTweakIdx = state.openTweakIdx === idx ? null : idx;
          renderClips(state.activeClips);
        };
      }

      const rerenderBtn = card.querySelector("[data-rerender]");
      if (rerenderBtn) {
        rerenderBtn.onclick = async () => {
          const tfErr = card.querySelector("[data-tf-err]");
          const setTfErr = (msg) => {
            tfErr.textContent = msg || "";
            tfErr.classList.toggle("show", Boolean(msg));
          };
          setTfErr("");
          const src = state.activeJobSource || currentSource();
          if (!src) { setTfErr("Missing source video for re-render."); return; }
          const stVal = Number(card.querySelector('[data-tf="start"]').value);
          const enVal = Number(card.querySelector('[data-tf="end"]').value);
          if (!Number.isFinite(stVal) || !Number.isFinite(enVal) || enVal <= stVal) {
            setTfErr("End time must be greater than Start time.");
            return;
          }
          const sfxVal = card.querySelector('[data-tf="sfx_preset"]').value;
          const reqBody = {
            source: src,
            start: stVal,
            end: enVal,
            hook: card.querySelector('[data-tf="hook"]').value.trim(),
            mode: card.querySelector('[data-tf="mode"]').value,
            caption_style: card.querySelector('[data-tf="caption_style"]').value,
            safe_zone: $("safeZoneSelect").value,
            punch_zoom: $("punchZoomToggle").checked,
            bg_music: $("bgMusicToggle").checked,
            bg_preset: $("bgMusicToggle").checked ? $("bgPresetSelect").value : "none",
            trim_silence: card.querySelector('[data-tf="trim_silence"]').checked,
            sfx_enabled: sfxVal !== "none",
            sfx_preset: sfxVal,
            llm_proofread: $("llmProofreadToggle").checked,
            export_kits: $("exportKitsToggle").checked,
          };
          if (state.camBox) {
            reqBody.cam_box = `${state.camBox.x},${state.camBox.y},${state.camBox.w},${state.camBox.h}`;
          }
          const logoVal = $("logoBoxInput").value.trim();
          if (logoVal) reqBody.logo_box = logoVal;
          const cutsVal = $("layoutCutsInput").value.trim();
          if (cutsVal && reqBody.mode === "dynamic") reqBody.layout_cuts = cutsVal;

          rerenderBtn.disabled = true;
          rerenderBtn.textContent = "Re-rendering...";
          try {
            const resp = await fetch("/api/rerender", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify(reqBody),
            });
            const data = await resp.json();
            if (!resp.ok || !data.ok || !data.clip) {
              setTfErr(data.error || `Re-render failed (HTTP ${resp.status})`);
              return;
            }
            const updated = { ...c, ...data.clip };
            delete state.qaByClip[c.clip];
            if (updated.clip) delete state.qaByClip[updated.clip];
            state.activeClips[idx] = updated;
            state.openTweakIdx = null;
            if (updated.clip) {
              state.selectedClipPath = updated.clip;
              $("clipPlayer").src = `${fileUrl(updated.clip)}&_t=${Date.now()}`;
              $("clipPlayer").play().catch(() => {});
            }
            renderClips(state.activeClips);
          } catch (e) {
            setTfErr(`Re-render failed: ${e.message}`);
          } finally {
            rerenderBtn.disabled = false;
            rerenderBtn.textContent = "Re-render Clip";
          }
        };
      }

      wrap.appendChild(card);
    });
  }

  function renderJobDetail(job) {
    state.activeJobSource = job.source || state.activeJobSource || "";
    const st = job.status || "queued";
    const pct = Math.round((Number(job.progress) || 0) * 100);
    const tag = $("activeStatusTag");
    tag.textContent = st;
    tag.className = `status-tag ${st}`;
    const eta = job.eta_sec != null && !TERMINAL.has(st) ? ` · ETA ${Math.round(job.eta_sec)}s` : "";
    $("activeStageText").textContent = `${job.job_id} · ${job.stage || st}${eta}`;
    $("activePctText").textContent = `${pct}%`;
    $("progFill").style.width = `${pct}%`;
    $("cancelJobBtn").classList.toggle("hidden", TERMINAL.has(st));

    const errEl = $("activeJobError");
    if (job.error) {
      errEl.textContent = job.error;
      errEl.classList.add("show");
    } else {
      errEl.textContent = "";
      errEl.classList.remove("show");
    }
    renderClips(job.result && job.result.clips ? job.result.clips : []);
  }

  async function pollActiveJob() {
    if (!state.activeJobId) return;
    try {
      const r = await fetch(`/api/jobs/${encodeURIComponent(state.activeJobId)}`);
      if (!r.ok) return;
      const job = await r.json();
      renderJobDetail(job);
      if (TERMINAL.has(job.status)) {
        clearInterval(state.pollTimer);
        state.pollTimer = null;
        loadJobs();
      }
    } catch { /* retry next tick */ }
  }

  async function selectJob(jobId) {
    state.activeJobId = jobId;
    state.activeJobSource = "";
    state.selectedClipPath = null;
    state.openTweakIdx = null;
    if (state.pollTimer) { clearInterval(state.pollTimer); state.pollTimer = null; }
    await pollActiveJob();
    loadJobs();
    if (!$("cancelJobBtn").classList.contains("hidden")) {
      state.pollTimer = setInterval(pollActiveJob, 1500);
    }
  }

  $("renderBtn").onclick = async () => {
    showFormError("");
    const source = currentSource();
    if (!source) { showFormError("Please select a local video or enter a URL."); return; }

    const rawMaxClips = $("maxClipsInput").value.trim();
    const parsedMaxClips = rawMaxClips === "" ? 0 : Math.max(0, parseInt(rawMaxClips, 10) || 0);
    const parsedWorkers = Math.max(1, Math.min(4, parseInt($("workersInput").value, 10) || 1));
    const sfxEnabled = $("sfxEnabledToggle").checked;
    const payload = {
      source,
      mode: state.mode,
      caption_preset: $("captionSelect").value,
      safe_zone: $("safeZoneSelect").value,
      punch_zoom: $("punchZoomToggle").checked,
      bg_music: $("bgMusicToggle").checked,
      bg_preset: $("bgMusicToggle").checked ? $("bgPresetSelect").value : "none",
      clip_len: Number($("clipLenInput").value) || 30,
      max_clips: parsedMaxClips,
      hook: $("hookInput").value.trim(),
      export_kits: $("exportKitsToggle").checked,
      workers: parsedWorkers,
      trim_silence: $("trimSilenceToggle").checked,
      sfx_enabled: sfxEnabled,
      sfx_preset: sfxEnabled ? $("sfxPresetSelect").value : "none",
      llm_proofread: $("llmProofreadToggle").checked,
    };
    const hotwordsVal = $("hotwordsInput").value.trim();
    if (hotwordsVal) payload.hotwords = hotwordsVal;
    const logoBoxVal = $("logoBoxInput").value.trim();
    if (logoBoxVal) payload.logo_box = logoBoxVal;
    const layoutCutsVal = $("layoutCutsInput").value.trim();
    if (layoutCutsVal && state.mode === "dynamic") payload.layout_cuts = layoutCutsVal;
    if (state.camBox) {
      payload.cam_box = `${state.camBox.x},${state.camBox.y},${state.camBox.w},${state.camBox.h}`;
    }

    $("renderBtn").disabled = true;
    try {
      const r = await fetch("/api/jobs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const d = await r.json();
      if (!r.ok || !d.ok) {
        showFormError(d.error || `Submit failed (HTTP ${r.status})`);
        return;
      }
      await selectJob(d.job_id);
    } catch (e) {
      showFormError(`Submit failed: ${e.message}`);
    } finally {
      $("renderBtn").disabled = false;
    }
  };

  $("cancelJobBtn").onclick = async () => {
    if (!state.activeJobId) return;
    $("cancelJobBtn").disabled = true;
    try {
      await fetch(`/api/jobs/${encodeURIComponent(state.activeJobId)}/cancel`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
      });
      await pollActiveJob();
      loadJobs();
    } finally {
      $("cancelJobBtn").disabled = false;
    }
  };

  // Boot
  Promise.all([loadHealth(), loadPresets(), loadRecordings(), loadJobs()]);
})();
</script>
</body>
</html>
"""
