"""Universal FastMCP (MCPServer) entrypoint for dropzone_clipper (stdio, Streamable HTTP, SSE)."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlparse

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken, TokenVerifier
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import Field
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response

from .config import Config, apply_overrides, config_to_dict, load_config
from .pipeline import (
    check_environment,
    is_url,
    validate_source,
)
from .pipeline import (
    detect_highlights as pipeline_detect_highlights,
)
from .pipeline import (
    render_segment as pipeline_render_segment,
)
from .queue import JobQueue
from .signals import probe_url_duration, probe_video

FastMCP = MCPServer
_VALID_MODES = {"blur", "track", "split", "greenscreen", "dual"}
_VALID_TRANSPORTS = ("stdio", "streamable-http", "sse")
_DOWNLOAD_MEDIA_TYPES = {
    ".mp4": "video/mp4",
    ".json": "application/json",
}
_REMOTE_URL_ERROR = "Remote authenticated callers must provide an http(s) URL"

_SERVER_INSTRUCTIONS = (
    "Dropzone Stream Clipper turns 16:9 videos/livestreams into 9:16 vertical short-form clips "
    "(1080x1920, YOLOv11 tracking/cutout, faster-whisper karaoke captions, DMCA-safe ducked BG audio, NVENC).\n"
    "Workflow: 1) Call check_health to verify GPU/FFmpeg readiness. "
    "2) Call get_config (or read dropzone://config and dropzone://guide) to inspect active defaults. "
    "3) Call detect_highlights to preview ranked [start, end] windows without rendering, or submit_clip_job to queue "
    "async multi-clip rendering, then poll get_job_status(job_id) until status is 'completed' or 'failed'. "
    "For a single known window, call render_segment directly.\n"
    "Layout modes: blur (16:9 over blurred 9:16), track (YOLOv11+ByteTrack pan), split (facecam+gameplay stack), "
    "greenscreen (default; YOLO-seg speaker cutout over tracked gameplay), dual (two-speaker vertical split).\n"
    "DMCA-safe BG audio presets (auto-fallback to FFmpeg anoisesrc when assets/music/ is empty): "
    "chill_ukulele (default), cozy_lofi, ambient_brown, ambient_rain, comedy_gaming, dreamy_ambient.\n"
    "Overrides: pass a partial nested dict that deep-merges into config.json for that call, e.g. "
    "{\"bg_music\": {\"preset\": \"cozy_lofi\"}, \"render\": {\"fps\": 60}}.\n"
    "Source & auth rules: local stdio callers may pass http(s) URLs or existing absolute local paths; "
    "authenticated remote HTTP callers must pass http(s) URLs only (local host paths are rejected) and their "
    "user_id/tier/jobs are scoped to their Bearer token.\n"
    "Outputs: clip dicts include clip (MP4 path), download_url (when server.public_base_url is set), "
    "meta (.meta.json path), music_credit, start, end, hook, and mode. Tool failures always return {\"error\": \"...\"}."
)

_READ_ONLY_LOCAL = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=False,
)
_READ_ONLY_OPEN = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=True,
)
_WRITE_OPEN = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=False,
    idempotent_hint=False,
    open_world_hint=True,
)


class ApiKeyTokenVerifier(TokenVerifier):
    """Bearer API-key verifier mapping tokens to bound (user_id, tier) claims."""

    def __init__(self, api_keys: dict[str, dict[str, str]]) -> None:
        self._api_keys = api_keys

    async def verify_token(self, token: str) -> AccessToken | None:
        entry = self._api_keys.get(token)
        if entry is None:
            return None
        user_id = str(entry.get("user_id", "default"))
        tier = str(entry.get("tier", "free"))
        return AccessToken(
            token=token,
            client_id=user_id,
            scopes=["clip"],
            claims={"user_id": user_id, "tier": tier},
        )


def _redacted_config_dict(config: Config) -> dict[str, Any]:
    cfg_dict = config_to_dict(config)
    srv = cfg_dict.get("server")
    if isinstance(srv, dict):
        raw_keys = srv.pop("api_keys", {})
        srv["auth_enabled"] = bool(raw_keys)
        srv["api_key_count"] = len(raw_keys)
    return cfg_dict


def _token_user_id(tok: AccessToken) -> str:
    claims = tok.claims or {}
    return str(claims.get("user_id") or tok.client_id or "")


def _is_http_url(source: str) -> bool:
    s = (source or "").strip()
    if not is_url(s):
        return False
    parsed = urlparse(s)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def _build_operator_guide(config: Config) -> str:
    preset_lines = []
    for name, preset in config.bg_music.presets.items():
        note = f" — {preset.notes}" if preset.notes else ""
        preset_lines.append(f"- `{name}` (vol={preset.base_volume}, ambient={preset.ambient_type}){note}")
    presets_block = "\n".join(preset_lines)
    return (
        "# Dropzone Stream Clipper — Operator Guide\n\n"
        "Turns 16:9 videos and livestreams into 9:16 vertical short-form clips with YOLOv11 tracking/segmentation, "
        "faster-whisper karaoke captions, DMCA-safe ducked background audio, and NVENC/x264 encoding.\n\n"
        "## Recommended Workflow\n"
        "1. `check_health()` — verify GPU, FFmpeg, yt-dlp, and pipeline tool readiness.\n"
        "2. `get_config()` (or read `dropzone://config`) — inspect active defaults (secrets redacted).\n"
        "3. `detect_highlights(source, overrides?)` — preview ranked `[start, end]` windows without rendering.\n"
        "4. `submit_clip_job(source, ...)` — enqueue async multi-clip rendering with tier quota enforcement, "
        "then poll `get_job_status(job_id)` until `status` is `completed` or `failed`.\n"
        "5. `render_segment(source, start, end, ...)` — synchronously render one exact `[start, end]` clip.\n"
        "6. `list_jobs(user_id?, limit?, tier?)` — inspect recent jobs and remaining monthly tier quota.\n\n"
        "## Layout Modes (`mode`)\n"
        "- `greenscreen` (default): YOLO-seg speaker cutout overlaid on YOLOv11-tracked gameplay (falls back to `track` if no facecam).\n"
        "- `track`: YOLOv11 + ByteTrack pan/crop following the primary subject.\n"
        "- `split`: facecam top + tracked gameplay bottom vertical split.\n"
        "- `blur`: centered 16:9 frame over a blurred 9:16 background.\n"
        "- `dual`: two-speaker top/bottom vertical split.\n\n"
        "## DMCA-Safe BG Audio Presets (`bg_music.preset`)\n"
        f"{presets_block}\n"
        "When `assets/music/` has no matching track, FFmpeg `anoisesrc` synthesizes low-volume ambient noise automatically.\n\n"
        "## Per-Call `overrides` Examples\n"
        "`overrides` deep-merges into the active `config.json` for a single call:\n"
        "```json\n"
        "{\"bg_music\": {\"preset\": \"cozy_lofi\"}, \"detection\": {\"max_clips\": 3}, \"render\": {\"fps\": 60}}\n"
        "```\n"
        "Disable background music/ambient fallback for a call: `{\"bg_music\": {\"enabled\": false}}`.\n\n"
        "## Auth, Remote URLs & Output Fields\n"
        "- **Local (`stdio`)**: `source` may be an `http(s)` URL or an existing absolute local file path.\n"
        "- **Remote (Bearer token over HTTP)**: `source` MUST be an `http(s)` URL (local host paths are rejected). "
        "`user_id`, `tier`, `list_jobs`, and `get_job_status` are strictly scoped to the caller's Bearer token.\n"
        "- **Outputs**: clip objects include `clip` (local MP4), `download_url` (when `public_base_url` is configured; "
        "serves `.mp4` and `.json` only), `meta` (`.meta.json`), `music_credit`, `start`, `end`, `hook`, `mode`.\n\n"
        "## Error Contract\n"
        "All tools return structured dicts and never raise raw errors to the caller: failures return `{\"error\": \"...\"}`.\n"
    )


def _attach_download_urls(payload: dict[str, Any], public_base_url: str) -> dict[str, Any]:
    base = (public_base_url or "").strip().rstrip("/")
    if not base or not isinstance(payload, dict):
        return payload

    def _enrich_clip(item: dict[str, Any]) -> None:
        mp4_path = item.get("clip") or item.get("mp4")
        if isinstance(mp4_path, str) and mp4_path:
            item["download_url"] = f"{base}/downloads/{Path(mp4_path).name}"

    _enrich_clip(payload)
    res = payload.get("result")
    if isinstance(res, dict) and isinstance(res.get("clips"), list):
        for clip_item in res["clips"]:
            if isinstance(clip_item, dict):
                _enrich_clip(clip_item)
    return payload


def _build_transport_security(config: Config) -> TransportSecuritySettings | None:
    hosts = list(config.server.allowed_hosts)
    origins = list(config.server.allowed_origins)
    pub = config.server.public_base_url.strip()
    if pub:
        parsed = urlparse(pub)
        if parsed.netloc and parsed.netloc not in hosts:
            if not hosts:
                hosts.extend([f"{config.server.host}:{config.server.port}", "127.0.0.1:*", "localhost:*"])
            hosts.append(parsed.netloc)
    if not hosts and not origins:
        return None
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=hosts,
        allowed_origins=origins,
    )


def build_server(config: Config, queue: JobQueue | None = None) -> MCPServer:
    """Construct and register all MCP tools, resources, and HTTP routes on a fresh MCPServer instance."""
    api_keys = config.server.api_keys
    verifier = ApiKeyTokenVerifier(api_keys) if api_keys else None
    auth_settings: AuthSettings | None = None
    if verifier is not None:
        base_url = (
            config.server.public_base_url.strip().rstrip("/")
            or f"http://{config.server.host}:{config.server.port}"
        )
        auth_settings = AuthSettings(
            issuer_url=base_url,
            resource_server_url=base_url,
            validate_token_resource=False,
        )

    server = MCPServer(
        name="dropzone-clipper",
        title="Dropzone Stream Clipper",
        description="Automated 9:16 vertical stream clipper with YOLOv11 tracking, karaoke captions, and NVENC.",
        instructions=_SERVER_INSTRUCTIONS,
        token_verifier=verifier,
        auth=auth_settings,
    )
    job_queue = queue or JobQueue(config)

    @server.custom_route("/health", methods=["GET"])
    async def http_health(_request: Request) -> Response:
        return JSONResponse({"ok": True, "service": "dropzone-clipper"})

    @server.custom_route("/downloads/{filename}", methods=["GET"])
    async def http_download(request: Request) -> Response:
        if api_keys:
            auth_hdr = request.headers.get("authorization", "")
            token = ""
            if auth_hdr.lower().startswith("bearer "):
                token = auth_hdr[7:].strip()
            if not token:
                token = request.query_params.get("token", "").strip()
            if not token or token not in api_keys:
                return JSONResponse({"error": "Unauthorized"}, status_code=401)

        filename = request.path_params.get("filename", "")
        if not filename or filename in (".", "..") or "/" in filename or "\\" in filename:
            return JSONResponse({"error": "Invalid filename"}, status_code=400)

        out_dir = config.resolve_path(config.paths.output_dir).resolve()
        target = (out_dir / filename).resolve()
        if not target.is_relative_to(out_dir) or target.parent != out_dir:
            return JSONResponse({"error": "Invalid path"}, status_code=400)

        media_type = _DOWNLOAD_MEDIA_TYPES.get(target.suffix.lower())
        if media_type is None:
            return JSONResponse({"error": "Unsupported file type"}, status_code=400)
        if not target.is_file():
            return JSONResponse({"error": "File not found"}, status_code=404)
        return FileResponse(target, media_type=media_type, filename=target.name)

    @server.resource(
        "dropzone://guide",
        name="dropzone-guide",
        title="Dropzone Operator Guide",
        description="Cold-start operator guide: workflow, layout modes, BG audio presets, overrides, auth/remote rules, and error contract.",
        mime_type="text/markdown",
    )
    def resource_guide() -> str:
        return _build_operator_guide(config)

    @server.resource(
        "dropzone://config",
        name="dropzone-config",
        title="Dropzone Active Configuration",
        description="Live resolved configuration JSON with server.api_keys redacted.",
        mime_type="application/json",
    )
    def resource_config() -> str:
        return json.dumps(_redacted_config_dict(config), indent=2)

    @server.tool(annotations=_READ_ONLY_LOCAL)
    async def check_health() -> dict[str, Any]:
        """Check GPU, FFmpeg, yt-dlp, and pipeline tool readiness. Returns {ok, torch, cuda, gpu, tools} or {error}."""
        try:
            return await asyncio.to_thread(check_environment, config)
        except Exception as exc:  # noqa: BLE001
            return {"error": str(exc)}

    @server.tool(annotations=_READ_ONLY_LOCAL)
    async def get_config() -> dict[str, Any]:
        """Return the active 10-section resolved config dict (server.api_keys redacted) as {ok, config} or {error}."""
        try:
            return {"ok": True, "config": _redacted_config_dict(config)}
        except Exception as exc:  # noqa: BLE001
            return {"error": str(exc)}

    @server.tool(annotations=_WRITE_OPEN)
    async def submit_clip_job(
        source: Annotated[
            str,
            Field(
                description=(
                    "Video or livestream URL (http/https) or existing absolute local file path. "
                    "Authenticated remote HTTP callers must provide an http(s) URL."
                )
            ),
        ],
        user_id: Annotated[
            str,
            Field(
                description=(
                    "Tenant identifier for monthly quota tracking (default 'default'). "
                    "Overridden by Bearer token claims on authenticated HTTP calls."
                )
            ),
        ] = "default",
        tier: Annotated[
            str,
            Field(
                description=(
                    "Quota tier name from config.tiers ('free', 'pro', 'enterprise'; default 'free'). "
                    "Overridden by Bearer token claims on authenticated HTTP calls."
                )
            ),
        ] = "free",
        mode: Annotated[
            str | None,
            Field(
                description=(
                    "9:16 layout mode: 'greenscreen', 'track', 'split', 'blur', or 'dual'. "
                    "Defaults to config.reframe.default_mode ('greenscreen')."
                )
            ),
        ] = None,
        max_clips: Annotated[
            int | None,
            Field(
                description=(
                    "Maximum number of non-overlapping clips to render. "
                    "Defaults to config.detection.max_clips (8)."
                )
            ),
        ] = None,
        overrides: Annotated[
            dict[str, Any] | None,
            Field(
                description=(
                    "Optional nested dict deep-merged into config.json for this job, e.g. "
                    "{'bg_music': {'preset': 'cozy_lofi'}, 'render': {'fps': 60}}."
                )
            ),
        ] = None,
    ) -> dict[str, Any]:
        """Enqueue an async multi-clip rendering job with tier quota enforcement. Returns {ok, job_id, status, user_id, tier} or {error}."""
        try:
            tok = get_access_token()
            eff_user_id = user_id
            eff_tier = tier
            if tok is not None:
                if not _is_http_url(source):
                    return {"error": _REMOTE_URL_ERROR}
                claims = tok.claims or {}
                eff_user_id = str(claims.get("user_id") or tok.client_id or user_id)
                eff_tier = str(claims.get("tier") or tier)

            eff_mode = mode if mode is not None else config.reframe.default_mode
            if eff_mode not in _VALID_MODES:
                return {"error": f"Invalid mode '{eff_mode}'. Must be one of {sorted(_VALID_MODES)}"}
            ok, err = validate_source(source, require_absolute_local=True)
            if not ok:
                return {"error": err}

            def _submit() -> dict[str, Any]:
                if is_url(source):
                    vod_dur = probe_url_duration(source)
                else:
                    vod_dur = probe_video(Path(source)).duration
                return job_queue.enqueue(
                    source=source,
                    user_id=eff_user_id,
                    tier=eff_tier,
                    mode=eff_mode,
                    max_clips=max_clips,
                    overrides=overrides,
                    vod_duration_sec=vod_dur,
                    require_absolute_local=True,
                )

            return await asyncio.to_thread(_submit)
        except Exception as exc:  # noqa: BLE001
            return {"error": str(exc)}

    @server.tool(annotations=_READ_ONLY_LOCAL)
    async def get_job_status(
        job_id: Annotated[
            str,
            Field(description="Job identifier returned by submit_clip_job. Scoped to the caller's Bearer token when authenticated."),
        ],
    ) -> dict[str, Any]:
        """Fetch status, progress, and clip outputs (with download_url when configured) for a job. Returns {ok, job_id, status, progress, result, ...} or {error}."""
        try:
            if not job_id or not job_id.strip():
                return {"error": "job_id cannot be empty"}
            clean_id = job_id.strip()
            res = await asyncio.to_thread(job_queue.get_status, clean_id)
            tok = get_access_token()
            if tok is not None and res.get("ok") and res.get("user_id") != _token_user_id(tok):
                return {"error": f"Job not found: {clean_id}"}
            return _attach_download_urls(res, config.server.public_base_url)
        except Exception as exc:  # noqa: BLE001
            return {"error": str(exc)}

    @server.tool(annotations=_READ_ONLY_LOCAL)
    async def list_jobs(
        user_id: Annotated[
            str | None,
            Field(
                description=(
                    "Optional tenant user_id filter (returns monthly quota summary when set). "
                    "Locked to Bearer token user_id on authenticated HTTP calls."
                )
            ),
        ] = None,
        limit: Annotated[
            int,
            Field(description="Maximum number of recent jobs to return (clamped to 1..100, default 20)."),
        ] = 20,
        tier: Annotated[
            str | None,
            Field(
                description=(
                    "Optional tier name ('free', 'pro', 'enterprise') used to compute quota.limit/remaining. "
                    "Locked to Bearer token tier on authenticated HTTP calls."
                )
            ),
        ] = None,
    ) -> dict[str, Any]:
        """List recent clipping jobs and optional monthly quota summary. Returns {ok, jobs, quota?} or {error}."""
        try:
            tok = get_access_token()
            eff_user_id = user_id
            eff_tier = tier
            if tok is not None:
                claims = tok.claims or {}
                eff_user_id = str(claims.get("user_id") or tok.client_id or "default")
                eff_tier = str(claims.get("tier") or tier or "free")
            return await asyncio.to_thread(job_queue.list_jobs, eff_user_id, limit, eff_tier)
        except Exception as exc:  # noqa: BLE001
            return {"error": str(exc)}

    @server.tool(annotations=_READ_ONLY_OPEN)
    async def detect_highlights(
        source: Annotated[
            str,
            Field(
                description=(
                    "Video or livestream URL (http/https) or existing absolute local file path. "
                    "Authenticated remote HTTP callers must provide an http(s) URL."
                )
            ),
        ],
        overrides: Annotated[
            dict[str, Any] | None,
            Field(
                description=(
                    "Optional nested dict deep-merged into config.json for analysis, e.g. "
                    "{'detection': {'max_clips': 5, 'clip_len_sec': 25}, 'asr': {'model': 'small'}}."
                )
            ),
        ] = None,
    ) -> dict[str, Any]:
        """Detect and rank candidate [start, end] highlight windows without rendering video. Returns {ok, source, duration, candidates} or {error}."""
        try:
            if get_access_token() is not None and not _is_http_url(source):
                return {"error": _REMOTE_URL_ERROR}
            cfg = apply_overrides(config, overrides)
            return await asyncio.to_thread(
                pipeline_detect_highlights,
                source,
                cfg,
                require_absolute_local=True,
            )
        except Exception as exc:  # noqa: BLE001
            return {"error": str(exc)}

    @server.tool(annotations=_WRITE_OPEN)
    async def render_segment(
        source: Annotated[
            str,
            Field(
                description=(
                    "Video or livestream URL (http/https) or existing absolute local file path. "
                    "Authenticated remote HTTP callers must provide an http(s) URL."
                )
            ),
        ],
        start: Annotated[
            float,
            Field(description="Segment start timestamp in seconds (>= 0)."),
        ],
        end: Annotated[
            float,
            Field(description="Segment end timestamp in seconds (must be > start)."),
        ],
        mode: Annotated[
            str | None,
            Field(
                description=(
                    "9:16 layout mode: 'greenscreen', 'track', 'split', 'blur', or 'dual'. "
                    "Defaults to config.reframe.default_mode ('greenscreen')."
                )
            ),
        ] = None,
        hook: Annotated[
            str,
            Field(description="Optional top hook banner text. Leave empty to auto-derive from speech transcript."),
        ] = "",
        bg_music: Annotated[
            bool | None,
            Field(description="Override background music/ambient audio on (true) or off (false). Defaults to config.bg_music.enabled."),
        ] = None,
        overrides: Annotated[
            dict[str, Any] | None,
            Field(
                description=(
                    "Optional nested dict deep-merged into config.json for this render, e.g. "
                    "{'bg_music': {'preset': 'cozy_lofi'}, 'captions': {'enabled': true}}."
                )
            ),
        ] = None,
    ) -> dict[str, Any]:
        """Synchronously render one [start, end] 9:16 vertical clip. Returns {ok, clip, download_url?, meta, music_credit, start, end, hook, mode} or {error}."""
        try:
            if get_access_token() is not None and not _is_http_url(source):
                return {"error": _REMOTE_URL_ERROR}
            eff_mode = mode if mode is not None else config.reframe.default_mode
            if eff_mode not in _VALID_MODES:
                return {"error": f"Invalid mode '{eff_mode}'. Must be one of {sorted(_VALID_MODES)}"}
            res = await asyncio.to_thread(
                pipeline_render_segment,
                source,
                float(start),
                float(end),
                config,
                mode=eff_mode,
                hook=hook,
                bg_music=bg_music,
                require_absolute_local=True,
                overrides=overrides,
            )
            return _attach_download_urls(res, config.server.public_base_url)
        except Exception as exc:  # noqa: BLE001
            return {"error": str(exc)}

    return server


def _parse_bool_env(val: str | None) -> bool | None:
    if val is None or not val.strip():
        return None
    return val.strip().lower() in ("1", "true", "yes", "on")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Dropzone Stream Clipper MCP Server")
    parser.add_argument("--config", default=None, help="Path to config.json")
    parser.add_argument("--transport", choices=_VALID_TRANSPORTS, default=None)
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--path", default=None)
    parser.add_argument("--stateless", action="store_true", default=None)
    parser.add_argument("--public-base-url", default=None)
    args = parser.parse_args(argv)

    cfg_path = args.config or os.environ.get("DROPZONE_CONFIG")
    cfg = load_config(cfg_path)

    transport = args.transport or os.environ.get("DROPZONE_TRANSPORT") or cfg.server.transport
    host = args.host or os.environ.get("DROPZONE_HOST") or cfg.server.host
    env_port = os.environ.get("DROPZONE_PORT")
    port = args.port if args.port is not None else (int(env_port) if env_port else cfg.server.port)
    path = args.path or os.environ.get("DROPZONE_MCP_PATH") or cfg.server.path
    env_stateless = _parse_bool_env(os.environ.get("DROPZONE_STATELESS_HTTP"))
    stateless = args.stateless if args.stateless is not None else (
        env_stateless if env_stateless is not None else cfg.server.stateless_http
    )
    public_base_url = (
        args.public_base_url
        if args.public_base_url is not None
        else (os.environ.get("DROPZONE_PUBLIC_BASE_URL") or cfg.server.public_base_url)
    )

    cfg = apply_overrides(
        cfg,
        {
            "server": {
                "transport": transport,
                "host": host,
                "port": port,
                "path": path,
                "stateless_http": stateless,
                "public_base_url": public_base_url,
            }
        },
    )
    server = build_server(cfg)
    if transport == "stdio":
        server.run(transport="stdio")
        return

    ts = _build_transport_security(cfg)
    if transport == "streamable-http":
        kwargs: dict[str, Any] = {
            "host": host,
            "port": port,
            "streamable_http_path": path,
            "stateless_http": stateless,
        }
        if ts is not None:
            kwargs["transport_security"] = ts
        server.run(transport="streamable-http", **kwargs)
    else:
        kwargs = {"host": host, "port": port}
        if ts is not None:
            kwargs["transport_security"] = ts
        server.run(transport="sse", **kwargs)


if __name__ == "__main__":
    main()
