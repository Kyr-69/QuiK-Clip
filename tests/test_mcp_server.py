import asyncio
import json
import time
from pathlib import Path

from starlette.testclient import TestClient

import dropzone_clipper.mcp_server as mcp_mod
from dropzone_clipper.config import Config, PathsConfig, QueueConfig, ServerConfig
from dropzone_clipper.queue import JobQueue


def _call_tool_sync(server, name: str, args: dict):
    async def _run():
        res = await server.call_tool(name, args)
        if hasattr(res, "structured_content") and res.structured_content is not None:
            return res.structured_content
        if isinstance(res, tuple) and len(res) == 2 and isinstance(res[1], dict):
            return res[1]
        return res

    return asyncio.run(_run())


def test_mcp_error_contract(tmp_path: Path) -> None:
    cfg = Config(queue=QueueConfig(db_path=str(tmp_path / "jobs.db")), root_dir=tmp_path)
    q = JobQueue(cfg, processor=lambda p: {"ok": True})
    server = mcp_mod.build_server(cfg, queue=q)
    try:
        # Malformed / relative / bad scheme inputs must return {"error": ...}
        assert "error" in _call_tool_sync(server, "detect_highlights", {"source": ""})
        assert "error" in _call_tool_sync(server, "detect_highlights", {"source": "ftp://example.com/v.mp4"})
        assert "error" in _call_tool_sync(server, "detect_highlights", {"source": "relative/path.mp4"})
        assert "error" in _call_tool_sync(server, "get_job_status", {"job_id": "does-not-exist"})
        assert "error" in _call_tool_sync(server, "submit_clip_job", {"source": "relative.mp4", "mode": "invalid_mode"})
        assert "error" in _call_tool_sync(
            server,
            "render_segment",
            {"source": str(tmp_path / "missing.mp4"), "start": 10.0, "end": 5.0},
        )
    finally:
        q.shutdown(wait=True)


def test_mcp_get_config_url_limit_and_render_segment_overrides(tmp_path: Path, monkeypatch) -> None:
    cfg = Config(queue=QueueConfig(db_path=str(tmp_path / "jobs.db")), root_dir=tmp_path)
    q = JobQueue(cfg, processor=lambda p: {"ok": True})
    server = mcp_mod.build_server(cfg, queue=q)
    try:
        # get_config returns all 9 sections
        cfg_res = _call_tool_sync(server, "get_config", {})
        assert cfg_res.get("ok") is True
        assert {"detection", "asr", "captions", "reframe", "bg_music", "render", "queue", "paths", "server"}.issubset(
            cfg_res["config"].keys()
        )
        assert "tiers" not in cfg_res["config"]

        # submit_clip_job accepts VOD URLs with no tier or duration limit
        sub_ok = _call_tool_sync(
            server,
            "submit_clip_job",
            {"source": "https://example.com/long_vod"},
        )
        assert sub_ok.get("ok") is True
        assert "tier" not in sub_ok

        # render_segment forwards overrides
        captured = {}

        def fake_render_segment(source, start, end, config, **kwargs):
            captured["overrides"] = kwargs.get("overrides")
            captured["mode"] = kwargs.get("mode")
            return {"ok": True, "start": start, "end": end}

        monkeypatch.setattr(mcp_mod, "pipeline_render_segment", fake_render_segment)
        seg_res = _call_tool_sync(
            server,
            "render_segment",
            {
                "source": str(tmp_path / "clip.mp4"),
                "start": 1.0,
                "end": 5.0,
                "overrides": {"bg_music": {"preset": "cozy_lofi"}},
            },
        )
        assert seg_res.get("ok") is True
        assert captured["overrides"] == {"bg_music": {"preset": "cozy_lofi"}}
        assert captured["mode"] == cfg.reframe.default_mode
    finally:
        q.shutdown(wait=True)


def test_mcp_check_health_responsive_during_slow_tool(tmp_path: Path, monkeypatch) -> None:
    cfg = Config(queue=QueueConfig(db_path=str(tmp_path / "jobs.db")), root_dir=tmp_path)
    q = JobQueue(cfg, processor=lambda p: {"ok": True})

    def slow_detect(*args, **kwargs):
        time.sleep(0.5)
        return {"ok": True, "candidates": []}

    def fast_health(_cfg):
        return {"ok": True, "status": "healthy"}

    monkeypatch.setattr(mcp_mod, "pipeline_detect_highlights", slow_detect)
    monkeypatch.setattr(mcp_mod, "check_environment", fast_health)
    server = mcp_mod.build_server(cfg, queue=q)

    async def _run():
        slow_task = asyncio.create_task(server.call_tool("detect_highlights", {"source": "https://example.com/v"}))
        await asyncio.sleep(0.05)
        t0 = time.perf_counter()
        health_res = await server.call_tool("check_health", {})
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        await slow_task
        return elapsed_ms, health_res

    try:
        elapsed_ms, _ = asyncio.run(_run())
        assert elapsed_ms < 200.0, f"check_health took {elapsed_ms:.1f}ms"
    finally:
        q.shutdown(wait=True)


def test_mcp_get_config_redacts_api_keys_and_tool_annotations(tmp_path: Path) -> None:
    cfg = Config(
        queue=QueueConfig(db_path=str(tmp_path / "jobs.db")),
        server=ServerConfig(api_keys={"secret_tok_123": {"user_id": "alice"}}),
        root_dir=tmp_path,
    )
    q = JobQueue(cfg, processor=lambda p: {"ok": True})
    server = mcp_mod.build_server(cfg, queue=q)
    try:
        cfg_res = _call_tool_sync(server, "get_config", {})
        assert cfg_res["ok"] is True
        srv_out = cfg_res["config"]["server"]
        assert "api_keys" not in srv_out
        assert srv_out["auth_enabled"] is True
        assert srv_out["api_key_count"] == 1
        assert "secret_tok_123" not in json.dumps(cfg_res)

        tools = {t.name: t for t in server._tool_manager.list_tools()}
        assert set(tools.keys()) == {
            "get_version", "check_health", "get_config", "list_styles", "list_recordings",
            "get_job_status", "list_jobs", "cancel_job",
            "detect_highlights", "submit_clip_job", "render_segment", "inspect_audio",
        }
        for ro_local in ("get_version", "check_health", "get_config", "list_styles", "list_recordings", "get_job_status", "list_jobs", "inspect_audio"):
            ann = tools[ro_local].annotations
            assert ann is not None
            assert ann.read_only_hint is True
            assert ann.destructive_hint is False
            assert ann.idempotent_hint is True
            assert ann.open_world_hint is False
        assert tools["detect_highlights"].annotations.read_only_hint is True
        assert tools["detect_highlights"].annotations.open_world_hint is True
        assert tools["cancel_job"].annotations.read_only_hint is False
        assert tools["cancel_job"].annotations.destructive_hint is True
        for wr in ("submit_clip_job", "render_segment"):
            ann = tools[wr].annotations
            assert ann is not None
            assert ann.read_only_hint is False
            assert ann.destructive_hint is False
            assert ann.idempotent_hint is False
            assert ann.open_world_hint is True
    finally:
        q.shutdown(wait=True)


def _parse_mcp_response(resp) -> dict:
    text = resp.text.strip()
    if text.startswith("event:"):
        for line in text.splitlines():
            if line.startswith("data: "):
                return json.loads(line[6:])
    return resp.json()


def test_mcp_http_health_downloads_auth_and_public_urls(tmp_path: Path, monkeypatch) -> None:
    out_dir = tmp_path / "output"
    out_dir.mkdir()
    clip_file = out_dir / "demo_clip.mp4"
    clip_file.write_bytes(b"fake-mp4-data")
    meta_file = out_dir / "demo_clip.meta.json"
    meta_file.write_text(json.dumps({"hook": "CLUTCH"}), encoding="utf-8")
    disallowed_txt = out_dir / "notes.txt"
    disallowed_txt.write_text("nope", encoding="utf-8")
    disallowed_db = out_dir / "dropzone_jobs.db"
    disallowed_db.write_bytes(b"sqlite")
    local_video = tmp_path / "local_input.mp4"
    local_video.write_bytes(b"local-mp4")
    secret_file = tmp_path / "secret.txt"
    secret_file.write_text("nope", encoding="utf-8")
    symlink_escape = out_dir / "escape.mp4"
    symlink_escape.symlink_to(secret_file)

    cfg = Config(
        paths=PathsConfig(output_dir=str(out_dir)),
        queue=QueueConfig(db_path=str(tmp_path / "jobs.db")),
        server=ServerConfig(
            transport="streamable-http",
            stateless_http=True,
            public_base_url="https://clip.example.com",
            allowed_hosts=("testserver", "127.0.0.1:*", "clip.example.com"),
            api_keys={
                "good_tok": {"user_id": "bound_user"},
                "other_tok": {"user_id": "other_user"},
            },
        ),
        root_dir=tmp_path,
    )
    q = JobQueue(cfg, processor=lambda p: {"ok": True, "clips": [{"clip": str(clip_file)}]})
    monkeypatch.setattr(
        mcp_mod,
        "pipeline_render_segment",
        lambda *a, **kw: {"ok": True, "clip": str(clip_file), "start": 1.0, "end": 5.0},
    )
    server = mcp_mod.build_server(cfg, queue=q)
    ts = mcp_mod._build_transport_security(cfg)
    app = server.streamable_http_app(stateless_http=True, transport_security=ts)

    try:
        with TestClient(app) as client:
            # /health is open
            h = client.get("/health")
            assert h.status_code == 200
            assert h.json() == {"ok": True, "service": "dropzone-clipper"}

            # /downloads enforces bearer/query token, allowed extensions, media_type, and blocks traversal/symlinks
            assert client.get("/downloads/demo_clip.mp4").status_code == 401
            assert client.get("/downloads/demo_clip.mp4", headers={"Authorization": "Bearer bad"}).status_code == 401
            dl_ok = client.get("/downloads/demo_clip.mp4", headers={"Authorization": "Bearer good_tok"})
            assert dl_ok.status_code == 200
            assert dl_ok.headers["content-type"].startswith("video/mp4")
            assert dl_ok.content == b"fake-mp4-data"
            dl_json = client.get("/downloads/demo_clip.meta.json", headers={"Authorization": "Bearer good_tok"})
            assert dl_json.status_code == 200
            assert dl_json.headers["content-type"].startswith("application/json")
            assert dl_json.json() == {"hook": "CLUTCH"}
            assert client.get("/downloads/notes.txt?token=good_tok").status_code in (400, 404)
            assert client.get("/downloads/dropzone_jobs.db?token=good_tok").status_code in (400, 404)
            assert client.get("/downloads/demo_clip.mp4?token=good_tok").status_code == 200
            assert client.get("/downloads/..%2Fsecret.txt?token=good_tok").status_code in (400, 404)
            assert client.get("/downloads/escape.mp4?token=good_tok").status_code in (400, 403, 404)

            # /mcp requires valid Bearer token
            mcp_headers = {"Accept": "application/json, text/event-stream"}
            assert client.post("/mcp", headers=mcp_headers, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).status_code == 401
            assert client.post(
                "/mcp",
                headers={**mcp_headers, "Authorization": "Bearer wrong"},
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            ).status_code == 401

            # submit_clip_job with valid token locks user_id to bound_user
            auth_hdrs = {**mcp_headers, "Authorization": "Bearer good_tok"}
            other_hdrs = {**mcp_headers, "Authorization": "Bearer other_tok"}
            sub = client.post(
                "/mcp",
                headers=auth_hdrs,
                json={
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "submit_clip_job",
                        "arguments": {
                            "source": "https://example.com/vod",
                            "user_id": "spoofed_user",
                        },
                    },
                },
            )
            assert sub.status_code == 200
            sub_data = _parse_mcp_response(sub)["result"]["structuredContent"]
            assert sub_data["ok"] is True
            assert sub_data["user_id"] == "bound_user"
            assert "tier" not in sub_data
            job_id = sub_data["job_id"]

            # Poll get_job_status until completed and verify download_url
            deadline = time.monotonic() + 5.0
            st_data = {}
            while True:
                st = client.post(
                    "/mcp",
                    headers=auth_hdrs,
                    json={
                        "jsonrpc": "2.0",
                        "id": 3,
                        "method": "tools/call",
                        "params": {"name": "get_job_status", "arguments": {"job_id": job_id}},
                    },
                )
                assert st.status_code == 200
                st_data = _parse_mcp_response(st)["result"]["structuredContent"]
                if st_data.get("status") in {"completed", "partial", "failed", "cancelled"}:
                    break
                if time.monotonic() >= deadline:
                    break
                time.sleep(0.02)
            assert st_data["status"] == "completed"
            assert st_data["result"]["clips"][0]["download_url"] == "https://clip.example.com/downloads/demo_clip.mp4"

            # Cross-tenant get_job_status must hide another tenant's job
            st_other = client.post(
                "/mcp",
                headers=other_hdrs,
                json={
                    "jsonrpc": "2.0",
                    "id": 31,
                    "method": "tools/call",
                    "params": {"name": "get_job_status", "arguments": {"job_id": job_id}},
                },
            )
            assert st_other.status_code == 200
            st_other_data = _parse_mcp_response(st_other)["result"]["structuredContent"]
            assert st_other_data == {"error": f"Job not found: {job_id}"}

            # Remote authenticated callers cannot pass local filesystem paths
            for req_id, tool_name, tool_args in [
                (41, "submit_clip_job", {"source": str(local_video)}),
                (42, "detect_highlights", {"source": str(local_video)}),
                (43, "render_segment", {"source": str(local_video), "start": 1.0, "end": 5.0}),
            ]:
                rej = client.post(
                    "/mcp",
                    headers=auth_hdrs,
                    json={
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "method": "tools/call",
                        "params": {"name": tool_name, "arguments": tool_args},
                    },
                )
                assert rej.status_code == 200
                rej_data = _parse_mcp_response(rej)["result"]["structuredContent"]
                assert rej_data == {"error": "Remote authenticated callers must provide an http(s) URL"}

            # Remote authenticated callers cannot scan local recordings or cancel another tenant's job
            rec_rej = client.post(
                "/mcp",
                headers=auth_hdrs,
                json={
                    "jsonrpc": "2.0",
                    "id": 44,
                    "method": "tools/call",
                    "params": {"name": "list_recordings", "arguments": {"directory": str(tmp_path)}},
                },
            )
            assert rec_rej.status_code == 200
            assert "disabled for remote" in _parse_mcp_response(rec_rej)["result"]["structuredContent"]["error"]

            cancel_other = client.post(
                "/mcp",
                headers=other_hdrs,
                json={
                    "jsonrpc": "2.0",
                    "id": 45,
                    "method": "tools/call",
                    "params": {"name": "cancel_job", "arguments": {"job_id": job_id}},
                },
            )
            assert cancel_other.status_code == 200
            assert _parse_mcp_response(cancel_other)["result"]["structuredContent"] == {"error": f"Job not found: {job_id}"}

            # render_segment also gets download_url
            seg = client.post(
                "/mcp",
                headers=auth_hdrs,
                json={
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {
                        "name": "render_segment",
                        "arguments": {"source": "https://example.com/vod", "start": 1.0, "end": 5.0},
                    },
                },
            )
            assert seg.status_code == 200
            seg_data = _parse_mcp_response(seg)["result"]["structuredContent"]
            assert seg_data["download_url"] == "https://clip.example.com/downloads/demo_clip.mp4"
    finally:
        q.shutdown(wait=True)


def test_mcp_schema_descriptions_and_resources(tmp_path: Path) -> None:
    cfg = Config(
        queue=QueueConfig(db_path=str(tmp_path / "jobs.db")),
        server=ServerConfig(api_keys={"secret_tok_xyz": {"user_id": "alice"}}),
        root_dir=tmp_path,
    )
    q = JobQueue(cfg, processor=lambda p: {"ok": True})
    server = mcp_mod.build_server(cfg, queue=q)

    async def _inspect():
        tools = await server.list_tools()
        resources = await server.list_resources()
        prompts = await server.list_prompts()
        guide = list(await server.read_resource("dropzone://guide"))
        qguide = list(await server.read_resource("quikclip://guide"))
        conf = list(await server.read_resource("dropzone://config"))
        qconf = list(await server.read_resource("quikclip://config"))
        return tools, resources, prompts, guide, qguide, conf, qconf

    try:
        tools, resources, prompts, guide_items, qguide_items, conf_items, qconf_items = asyncio.run(_inspect())
        assert len(tools) == 12
        for tool in tools:
            assert tool.description and tool.description.strip()
            props = (tool.input_schema or {}).get("properties", {})
            for param_name, schema in props.items():
                desc = schema.get("description", "")
                assert isinstance(desc, str) and desc.strip(), f"{tool.name}.{param_name} missing description"

        uris = {str(r.uri) for r in resources}
        assert {"dropzone://guide", "dropzone://config", "quikclip://guide", "quikclip://config"}.issubset(uris)

        prompt_names = {p.name for p in prompts}
        assert {"clip_gaming_vod", "clip_chat_spikes", "batch_clip_folder"}.issubset(prompt_names)

        guide_text = str(guide_items[0].content)
        assert guide_text == str(qguide_items[0].content)
        assert "check_health" in guide_text
        assert "cancel_job" in guide_text
        assert "greenscreen" in guide_text
        assert "chill_ukulele" in guide_text
        assert "cozy_lofi" in guide_text

        conf_text = str(conf_items[0].content)
        assert conf_text == str(qconf_items[0].content)
        assert "secret_tok_xyz" not in conf_text
        conf_data = json.loads(conf_text)
        assert "api_keys" not in conf_data["server"]
        assert conf_data["server"]["auth_enabled"] is True
        assert conf_data["server"]["api_key_count"] == 1
    finally:
        q.shutdown(wait=True)
