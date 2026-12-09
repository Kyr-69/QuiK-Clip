"""v3.2 Studio Web UI & MCP .srt download tests."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

import pytest
from starlette.testclient import TestClient

import dropzone_clipper.mcp_server as mcp_mod
import dropzone_clipper.ui_server as ui_mod
from dropzone_clipper.config import (
    CaptionsConfig,
    Config,
    PathsConfig,
    QueueConfig,
    RenderConfig,
    ServerConfig,
)
from dropzone_clipper.queue import JobQueue
from dropzone_clipper.ui_server import create_ui_server, shutdown_ui_server


@contextmanager
def _running_studio(cfg: Config, processor=None) -> Iterator[tuple[str, int, JobQueue]]:
    q = JobQueue(
        cfg,
        processor=processor or (lambda _p: {"ok": True, "clips": []}),
        recover_orphans=False,
    )
    server = create_ui_server(cfg, host="127.0.0.1", port=0, queue=q)
    port = int(server.server_address[1])
    base = f"http://127.0.0.1:{port}"
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:
        yield base, port, q
    finally:
        shutdown_ui_server(server)
        thread.join(timeout=2.0)
        q.shutdown(wait=True)


def _post_json(
    url: str,
    payload: dict[str, Any],
    *,
    origin: str | None = None,
) -> tuple[int, dict[str, Any]]:
    headers = {"Content-Type": "application/json"}
    if origin is not None:
        headers["Origin"] = origin
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return int(resp.status), json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            data = json.loads(body)
        except json.JSONDecodeError:
            data = {"raw": body}
        return int(exc.code), data


def test_studio_presets_include_v32_defaults(tmp_path: Path) -> None:
    cfg = Config(
        captions=CaptionsConfig(export_srt=True, llm_proofread=True),
        render=RenderConfig(render_workers=3, trim_silence=True, sfx_enabled=True, sfx_preset="punchy"),
        queue=QueueConfig(db_path=str(tmp_path / "ui.db")),
        paths=PathsConfig(
            input_dir=str(tmp_path / "in"),
            work_dir=str(tmp_path / "work"),
            output_dir=str(tmp_path / "out"),
        ),
        root_dir=tmp_path,
    )
    with _running_studio(cfg) as (base, _port, _q):
        with urllib.request.urlopen(f"{base}/api/presets", timeout=5) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))

        assert data["ok"] is True
        assert data["default_mode"] == "split"
        assert [m["id"] for m in data["modes"][:2]] == ["split", "blur"]
        assert data["default_workers"] == 3
        assert data["default_trim_silence"] is True
        assert data["default_sfx_enabled"] is True
        assert data["default_sfx_preset"] == "punchy"
        assert data["sfx_presets"] == ["subtle", "punchy", "none"]
        assert data["default_llm_proofread"] is True
        assert data["default_export_srt"] is True

        # Studio HTML includes Advanced (v3.2), Audio QA, and Tweak controls
        with urllib.request.urlopen(f"{base}/", timeout=5) as html_resp:
            html = html_resp.read().decode("utf-8")
        assert "Advanced (v3.2)" in html
        assert "Audio QA" in html
        assert "Tweak" in html
        assert "/api/rerender" in html
        assert "/api/inspect-audio" in html


def test_studio_create_job_accepts_v32_params(tmp_path: Path) -> None:
    in_dir = tmp_path / "in"
    in_dir.mkdir()
    vid = in_dir / "vod.mp4"
    vid.write_bytes(b"fake-video")

    captured_payloads: list[dict[str, Any]] = []

    def _processor(payload: dict[str, Any]) -> dict[str, Any]:
        captured_payloads.append(payload)
        return {"ok": True, "clips": []}

    cfg = Config(
        queue=QueueConfig(db_path=str(tmp_path / "ui.db")),
        paths=PathsConfig(
            input_dir=str(in_dir),
            work_dir=str(tmp_path / "work"),
            output_dir=str(tmp_path / "out"),
        ),
        root_dir=tmp_path,
    )
    with _running_studio(cfg, processor=_processor) as (base, port, _q):
        origin = f"http://127.0.0.1:{port}"
        status, data = _post_json(
            f"{base}/api/jobs",
            {
                "source": str(vid),
                "mode": "dynamic",
                "hotwords": "Valorant, Ace, Clutch",
                "logo_box": "20,20,160,60",
                "layout_cuts": "0:pip,10.5:fullscreen,15:pip",
                "workers": 2,
                "trim_silence": True,
                "sfx_enabled": True,
                "sfx_preset": "punchy",
                "llm_proofread": True,
            },
            origin=origin,
        )
        assert status == 202
        assert data["ok"] is True

        # Wait briefly for worker processor to capture payload
        for _ in range(40):
            if captured_payloads:
                break
            threading.Event().wait(0.02)
        assert len(captured_payloads) == 1
        ov = captured_payloads[0]["overrides"]
        assert ov["asr"]["hotwords"] == ["Valorant", "Ace", "Clutch"]
        assert ov["render"]["render_workers"] == 2
        assert ov["render"]["trim_silence"] is True
        assert ov["render"]["sfx_enabled"] is True
        assert ov["render"]["sfx_preset"] == "punchy"
        assert ov["captions"]["llm_proofread"] is True
        assert ov["_ui"]["logo_box"] == "20,20,160,60"
        assert ov["_ui"]["layout_cuts"] == "0:pip,10.5:fullscreen,15:pip"

        # Invalid workers rejected with 400
        bad_w_status, _ = _post_json(
            f"{base}/api/jobs",
            {"source": str(vid), "workers": 8},
            origin=origin,
        )
        assert bad_w_status == 400

        # Invalid sfx_preset rejected with 400
        bad_sfx_status, _ = _post_json(
            f"{base}/api/jobs",
            {"source": str(vid), "sfx_preset": "explosions"},
            origin=origin,
        )
        assert bad_sfx_status == 400


def test_studio_rerender_validation_and_invocation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    in_dir = tmp_path / "in"
    out_dir = tmp_path / "out"
    in_dir.mkdir()
    out_dir.mkdir()
    vid = in_dir / "source.mp4"
    vid.write_bytes(b"fake-video")
    rerendered_mp4 = out_dir / "source_10_30s.mp4"
    rerendered_mp4.write_bytes(b"mp4-bytes")
    rerendered_srt = out_dir / "source_10_30s.srt"
    rerendered_srt.write_text("1\n00:00:00,000 --> 00:00:01,500\nHELLO\n", encoding="utf-8")

    captured: dict[str, Any] = {}

    def _fake_render_segment(**kwargs: Any) -> dict[str, Any]:
        captured.update(kwargs)
        return {
            "ok": True,
            "clip": str(rerendered_mp4),
            "start": kwargs["start"],
            "end": kwargs["end"],
            "hook": kwargs["hook"],
            "mode": kwargs["mode"],
        }

    monkeypatch.setattr(ui_mod, "render_segment", _fake_render_segment)

    cfg = Config(
        queue=QueueConfig(db_path=str(tmp_path / "ui.db")),
        paths=PathsConfig(
            input_dir=str(in_dir),
            work_dir=str(tmp_path / "work"),
            output_dir=str(out_dir),
        ),
        root_dir=tmp_path,
    )
    with _running_studio(cfg) as (base, port, _q):
        origin = f"http://127.0.0.1:{port}"

        # Cross-origin blocked by CSRF check
        csrf_status, _ = _post_json(
            f"{base}/api/rerender",
            {"source": str(vid), "start": 10, "end": 30},
            origin="https://evil.example.com",
        )
        assert csrf_status == 403

        # Bad range (end <= start) -> 400
        bad_range_status, bad_range_data = _post_json(
            f"{base}/api/rerender",
            {"source": str(vid), "start": 25.0, "end": 20.0},
            origin=origin,
        )
        assert bad_range_status == 400
        assert "end" in bad_range_data["error"].lower()

        # Bad mode -> 400
        bad_mode_status, bad_mode_data = _post_json(
            f"{base}/api/rerender",
            {"source": str(vid), "start": 10.0, "end": 30.0, "mode": "bogus_mode"},
            origin=origin,
        )
        assert bad_mode_status == 400
        assert "mode" in bad_mode_data["error"].lower()

        # Valid rerender -> 200 and forwards overrides + v3.2 fields
        ok_status, ok_data = _post_json(
            f"{base}/api/rerender",
            {
                "source": str(vid),
                "start": 10.0,
                "end": 30.0,
                "mode": "pip",
                "hook": "INSANE CLUTCH",
                "caption_style": "hormozi",
                "safe_zone": "tiktok",
                "cam_box": "10,20,300,200",
                "logo_box": "15,15,120,40",
                "punch_zoom": True,
                "trim_silence": True,
                "sfx_enabled": True,
                "sfx_preset": "subtle",
                "llm_proofread": True,
                "export_kits": True,
            },
            origin=origin,
        )
        assert ok_status == 200
        assert ok_data["ok"] is True
        assert ok_data["clip"]["clip"] == str(rerendered_mp4)
        assert ok_data["clip"]["srt"] == str(rerendered_srt)
        assert captured["source"] == str(vid.resolve())
        assert captured["start"] == 10.0
        assert captured["end"] == 30.0
        assert captured["mode"] == "greenscreen"
        assert captured["hook"] == "INSANE CLUTCH"
        assert captured["cam_box"] == "10,20,300,200"
        assert captured["logo_box"] == "15,15,120,40"
        assert captured["export_kits"] is True
        assert captured["overrides"] == {
            "captions": {"preset": "hormozi", "safe_zone": "tiktok", "llm_proofread": True},
            "reframe": {"punch_zoom": True},
            "render": {"trim_silence": True, "sfx_enabled": True, "sfx_preset": "subtle"},
        }


def test_studio_inspect_audio_containment_and_qa(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    in_dir = tmp_path / "in"
    out_dir = tmp_path / "out"
    work_dir = tmp_path / "work"
    in_dir.mkdir()
    out_dir.mkdir()
    work_dir.mkdir()
    clip_mp4 = out_dir / "clip_01.mp4"
    clip_mp4.write_bytes(b"mp4-data")

    calls: list[tuple[Path, bool]] = []

    def _fake_inspect_audio(target_path: Path, *, transcribe: bool = True) -> dict[str, Any]:
        calls.append((Path(target_path), bool(transcribe)))
        return {
            "ok": True,
            "source": str(target_path),
            "loudness": {"lufs": -14.1, "true_peak_db": -1.8, "clipped_samples": 0},
            "vad": {"silence_pct": 12.4, "speech_ratio": 0.87},
            "asr": {"enabled": transcribe, "low_confidence_words": []},
            "warnings": [],
        }

    monkeypatch.setattr(ui_mod, "inspect_audio", _fake_inspect_audio)

    cfg = Config(
        queue=QueueConfig(db_path=str(tmp_path / "ui.db")),
        paths=PathsConfig(
            input_dir=str(in_dir),
            work_dir=str(work_dir),
            output_dir=str(out_dir),
        ),
        root_dir=tmp_path,
    )
    with _running_studio(cfg) as (base, port, _q):
        origin = f"http://127.0.0.1:{port}"

        # Disallowed system path -> 403
        st_passwd, _ = _post_json(
            f"{base}/api/inspect-audio",
            {"path": "/etc/passwd"},
            origin=origin,
        )
        assert st_passwd == 403

        # Traversal outside allowed roots -> 403
        st_trav, _ = _post_json(
            f"{base}/api/inspect-audio",
            {"path": "../../etc/passwd"},
            origin=origin,
        )
        assert st_trav == 403

        # Missing file inside output_dir -> 404
        st_missing, _ = _post_json(
            f"{base}/api/inspect-audio",
            {"path": str(out_dir / "missing.mp4")},
            origin=origin,
        )
        assert st_missing == 404

        # Allowed clip inside output_dir -> 200 with Audio QA JSON & transcribe=False default
        st_ok, qa = _post_json(
            f"{base}/api/inspect-audio",
            {"path": str(clip_mp4)},
            origin=origin,
        )
        assert st_ok == 200
        assert qa["ok"] is True
        assert qa["loudness"]["lufs"] == -14.1
        assert qa["loudness"]["true_peak_db"] == -1.8
        assert qa["vad"]["silence_pct"] == 12.4
        assert calls == [(clip_mp4.resolve(), False)]


def test_studio_file_serves_srt_as_text_plain(tmp_path: Path) -> None:
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    srt_file = out_dir / "demo_clip.srt"
    srt_body = "1\n00:00:00,000 --> 00:00:02,000\nLET'S GO!\n"
    srt_file.write_text(srt_body, encoding="utf-8")

    cfg = Config(
        queue=QueueConfig(db_path=str(tmp_path / "ui.db")),
        paths=PathsConfig(output_dir=str(out_dir)),
        root_dir=tmp_path,
    )
    with _running_studio(cfg) as (base, _port, _q):
        qpath = urllib.parse.quote(str(srt_file))
        with urllib.request.urlopen(f"{base}/api/file?path={qpath}", timeout=5) as resp:
            assert resp.status == 200
            assert resp.headers["Content-Type"].startswith("text/plain")
            assert resp.read().decode("utf-8") == srt_body


def test_mcp_srt_download_media_type_and_urls(tmp_path: Path) -> None:
    assert ".srt" in mcp_mod._DOWNLOAD_MEDIA_TYPES
    assert mcp_mod._DOWNLOAD_MEDIA_TYPES[".srt"].startswith("text/plain")

    payload = {
        "ok": True,
        "result": {
            "clips": [
                {
                    "clip": "/out/demo_clip.mp4",
                    "srt": "/out/demo_clip.srt",
                }
            ],
            "highlighted_clips": [
                {
                    "clip": "/out/demo_clip.mp4",
                    "srt": "/out/demo_clip.srt",
                }
            ],
        },
    }
    enriched = mcp_mod._attach_download_urls(payload, "https://clip.example.com/")
    assert enriched["result"]["clips"][0]["srt_download_url"] == "https://clip.example.com/downloads/demo_clip.srt"
    assert enriched["result"]["highlighted_clips"][0]["srt_download_url"] == "https://clip.example.com/downloads/demo_clip.srt"

    # Also verify HTTP /downloads/{filename}.srt serves text/plain
    out_dir = tmp_path / "output"
    out_dir.mkdir()
    srt_file = out_dir / "demo_clip.srt"
    srt_file.write_text("1\n00:00:00,000 --> 00:00:01,000\nNICE\n", encoding="utf-8")
    cfg = Config(
        paths=PathsConfig(output_dir=str(out_dir)),
        queue=QueueConfig(db_path=str(tmp_path / "jobs.db")),
        server=ServerConfig(
            transport="streamable-http",
            stateless_http=True,
            public_base_url="https://clip.example.com",
            allowed_hosts=("testserver", "127.0.0.1:*", "clip.example.com"),
            api_keys={"tok_1": {"user_id": "alice"}},
        ),
        root_dir=tmp_path,
    )
    q = JobQueue(cfg, processor=lambda _p: {"ok": True}, recover_orphans=False)
    server = mcp_mod.build_server(cfg, queue=q)
    app = server.streamable_http_app(stateless_http=True, transport_security=mcp_mod._build_transport_security(cfg))
    try:
        with TestClient(app) as client:
            r = client.get("/downloads/demo_clip.srt", headers={"Authorization": "Bearer tok_1"})
            assert r.status_code == 200
            assert r.headers["content-type"].startswith("text/plain")
            assert "NICE" in r.text
    finally:
        q.shutdown(wait=True)
