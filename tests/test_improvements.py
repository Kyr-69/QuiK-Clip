"""Unit and integration tests for QuiK-Clip cross-platform, AI, NLE, watcher, Studio UI, and CLI/MCP improvements."""

from __future__ import annotations

import asyncio
import io
import json
import threading
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

import pytest

import dropzone_clipper.hw as hw_mod
import dropzone_clipper.mcp_server as mcp_mod
import dropzone_clipper.publish_kit as kit_mod
import dropzone_clipper.selector as sel_mod
import dropzone_clipper.watcher as watch_mod
from dropzone_clipper import build_cli_overrides, build_parser
from dropzone_clipper.config import CaptionsConfig, Config, DetectionConfig, PathsConfig, QueueConfig, RenderConfig
from dropzone_clipper.publish_kit import build_publish_kit, write_fcpxml
from dropzone_clipper.queue import JobQueue
from dropzone_clipper.render import CAPTION_PRESETS, _encoder_args, build_ass_header, resolve_caption_config
from dropzone_clipper.selector import llm_configured, select_highlights_with_llm
from dropzone_clipper.signals import WordTiming
from dropzone_clipper.ui_server import create_ui_server, shutdown_ui_server
from dropzone_clipper.watcher import watch_folder, watcher_state_path


def _call_mcp_tool(server: Any, name: str, args: dict[str, Any]) -> Any:
    async def _run() -> Any:
        res = await server.call_tool(name, args)
        if hasattr(res, "structured_content") and res.structured_content is not None:
            return res.structured_content
        if isinstance(res, tuple) and len(res) == 2 and isinstance(res[1], dict):
            return res[1]
        return res

    return asyncio.run(_run())


class _FakeHTTPResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._buf = io.BytesIO(json.dumps(payload).encode("utf-8"))

    def read(self) -> bytes:
        return self._buf.read()

    def __enter__(self) -> _FakeHTTPResponse:
        return self

    def __exit__(self, *_exc: object) -> bool:
        return False


# ---------------------------------------------------------------------------
# 1. HW detection (hw.py)
# ---------------------------------------------------------------------------


def test_detect_best_encoder_explicit_passthrough() -> None:
    assert hw_mod.detect_best_encoder("libx264") == "libx264"
    assert hw_mod.detect_best_encoder("h264_nvenc") == "h264_nvenc"
    assert hw_mod.detect_best_encoder("h264_qsv") == "h264_qsv"


@pytest.mark.parametrize(
    ("platform", "os_name", "available", "has_nvidia", "has_dri", "expected"),
    [
        # NVIDIA beats all other encoders when GPU is present
        ("linux", "posix", ["h264_nvenc", "h264_qsv", "h264_vaapi", "libx264"], True, True, "h264_nvenc"),
        # VideoToolbox on macOS when NVIDIA absent
        ("darwin", "posix", ["h264_nvenc", "h264_videotoolbox", "h264_qsv", "libx264"], False, False, "h264_videotoolbox"),
        # AMF on Windows when NVIDIA/VideoToolbox unavailable
        ("win32", "nt", ["h264_amf", "h264_qsv", "libx264"], False, False, "h264_amf"),
        # QSV when higher-priority encoders unavailable
        ("linux", "posix", ["h264_qsv", "h264_vaapi", "libx264"], False, True, "h264_qsv"),
        # VAAPI on Linux when /dev/dri/renderD128 exists
        ("linux", "posix", ["h264_vaapi", "libx264"], False, True, "h264_vaapi"),
        # VAAPI skipped when /dev/dri/renderD128 missing -> libx264 fallback
        ("linux", "posix", ["h264_vaapi", "libx264"], False, False, "libx264"),
        # Pure CPU fallback
        ("linux", "posix", ["libx264"], False, False, "libx264"),
    ],
)
def test_detect_best_encoder_auto_priority(
    monkeypatch: pytest.MonkeyPatch,
    platform: str,
    os_name: str,
    available: list[str],
    has_nvidia: bool,
    has_dri: bool,
    expected: str,
) -> None:
    monkeypatch.setattr(hw_mod.sys, "platform", platform)
    monkeypatch.setattr(hw_mod.os, "name", os_name)
    monkeypatch.setattr(hw_mod, "detect_available_encoders", lambda _bin="ffmpeg": list(available))
    monkeypatch.setattr(hw_mod, "_has_nvidia_gpu", lambda: has_nvidia)

    orig_exists = Path.exists

    def _fake_exists(self: Path) -> bool:
        if str(self) == "/dev/dri/renderD128":
            return has_dri
        return orig_exists(self)

    monkeypatch.setattr(Path, "exists", _fake_exists)
    assert hw_mod.detect_best_encoder("auto") == expected


def test_torch_and_whisper_device_fallbacks_and_summary(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hw_mod, "_torch_cuda_available", lambda: False)
    monkeypatch.setattr(hw_mod, "_torch_mps_available", lambda: False)
    monkeypatch.setattr(hw_mod, "detect_available_encoders", lambda _bin="ffmpeg": ["libx264"])
    monkeypatch.setattr(hw_mod, "_has_nvidia_gpu", lambda: False)

    assert hw_mod.detect_torch_device("auto") == "cpu"
    assert hw_mod.detect_torch_device("cuda") == "cpu"
    assert hw_mod.detect_torch_device("mps") == "cpu"
    assert hw_mod.resolve_whisper_device("auto", "int8_float16") == ("cpu", "int8")
    assert hw_mod.resolve_whisper_device("cuda", "float16") == ("cpu", "int8")

    summary = hw_mod.probe_hardware_summary()
    assert set(summary.keys()) == {
        "platform",
        "best_encoder",
        "available_encoders",
        "torch_device",
        "whisper_device",
    }
    assert summary["best_encoder"] == "libx264"
    assert summary["torch_device"] == "cpu"
    assert summary["whisper_device"] == "cpu"


# ---------------------------------------------------------------------------
# 2. Multi-encoder args & 5 caption presets (render.py)
# ---------------------------------------------------------------------------


def test_encoder_args_all_backends() -> None:
    rcfg = RenderConfig(cq=24)

    nvenc = _encoder_args("h264_nvenc", 24, rcfg)
    assert nvenc[:2] == ["-c:v", "h264_nvenc"]
    assert "-rc" in nvenc and "vbr" in nvenc
    assert "-cq" in nvenc and "24" in nvenc
    assert "-spatial-aq" in nvenc

    vt = _encoder_args("h264_videotoolbox", 24, rcfg)
    assert vt[:2] == ["-c:v", "h264_videotoolbox"]
    assert "-q:v" in vt and "-allow_sw" in vt and "1" in vt

    amf = _encoder_args("h264_amf", 24, rcfg)
    assert amf[:2] == ["-c:v", "h264_amf"]
    assert "-rc" in amf and "cqp" in amf
    assert "-qp_i" in amf and "-qp_p" in amf

    qsv = _encoder_args("h264_qsv", 24, rcfg)
    assert qsv[:2] == ["-c:v", "h264_qsv"]
    assert "-global_quality" in qsv and "24" in qsv

    vaapi = _encoder_args("h264_vaapi", 24, rcfg)
    assert vaapi == ["-c:v", "h264_vaapi", "-qp", "24"]

    x264 = _encoder_args("libx264", 24, rcfg)
    assert x264[:2] == ["-c:v", "libx264"]
    assert "-preset" in x264 and "-crf" in x264 and "24" in x264


def test_caption_presets_resolve_and_ass_header() -> None:
    expected_presets = {"wordpop", "hormozi", "mrbeast", "minimal", "neon"}
    assert set(CAPTION_PRESETS.keys()) == expected_presets

    custom_base = CaptionsConfig(font_size=70, primary_color="&H00112233")
    assert resolve_caption_config(custom_base, preset="wordpop") == custom_base

    styles_seen: set[tuple[Any, ...]] = set()
    for name in ("hormozi", "mrbeast", "minimal", "neon"):
        resolved = resolve_caption_config(CaptionsConfig(), preset=name)
        spec = CAPTION_PRESETS[name]
        assert resolved.primary_color == spec["primary_color"]
        assert resolved.font_size == spec["font_size"]
        assert resolved.outline == spec["outline"]
        assert resolved.max_words == spec["max_words"]
        assert resolved.uppercase is spec["uppercase"]

        sig = (resolved.primary_color, resolved.secondary_color, resolved.font_size, resolved.outline)
        styles_seen.add(sig)

        header = build_ass_header(CaptionsConfig(), RenderConfig(), preset=name)
        wordpop_line = next(line for line in header.splitlines() if line.startswith("Style: WordPop,"))
        assert f",{spec['font_size']}," in wordpop_line
        assert spec["primary_color"] in wordpop_line
        assert spec["secondary_color"] in wordpop_line

    assert len(styles_seen) == 4


# ---------------------------------------------------------------------------
# 3. LLM Story-Arc Selector (selector.py)
# ---------------------------------------------------------------------------


def _sample_words(count: int = 30, step: float = 4.0) -> list[WordTiming]:
    return [
        WordTiming(word=f"word{i}", start=i * step, end=i * step + 0.5, prob=0.95)
        for i in range(count)
    ]


def test_llm_configured_env_vars(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("QUIK_CLIP_LLM_BASE_URL", raising=False)
    monkeypatch.delenv("QUIK_CLIP_LLM_MODEL", raising=False)
    assert llm_configured() is False

    monkeypatch.setenv("QUIK_CLIP_LLM_BASE_URL", "http://127.0.0.1:11434/v1")
    assert llm_configured() is False

    monkeypatch.setenv("QUIK_CLIP_LLM_MODEL", "llama3.1")
    assert llm_configured() is True


def test_select_highlights_with_llm_fenced_clamping_gap_and_wrapper(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QUIK_CLIP_LLM_BASE_URL", "http://127.0.0.1:11434/v1")
    monkeypatch.setenv("QUIK_CLIP_LLM_MODEL", "test-model")
    words = _sample_words(count=45, step=4.0)  # 0..176s
    det_cfg = DetectionConfig(
        min_duration_sec=18.0,
        max_duration_sec=55.0,
        min_gap_sec=30.0,
        snap_to_sentence=False,
    )

    # 1) Fenced ```json array: tests short clamp (5s -> 18s), long clamp (90s -> 55s), min_gap filtering, hook & reason
    fenced_clips = [
        {"start": 10.0, "end": 15.0, "hook": "insane clutch!", "reason": "Setup + 1v4 finish", "score": 9.5},
        # Overlaps / violates min_gap=30s against [10..28] with lower score -> must be dropped
        {"start": 35.0, "end": 60.0, "hook": "too close", "reason": "Within min_gap", "score": 7.0},
        # Far enough (> 28 + 30 = 58s) and overly long (90s -> clamped to 55s)
        {"start": 80.0, "end": 170.0, "hook": "boss melted", "reason": "Full boss comeback", "score": 8.8},
    ]
    fenced_content = f"Here are the best clips:\n```json\n{json.dumps(fenced_clips)}\n```"
    monkeypatch.setattr(
        sel_mod.urllib.request,
        "urlopen",
        lambda _req, timeout=25.0: _FakeHTTPResponse({"choices": [{"message": {"content": fenced_content}}]}),
    )

    cands = select_highlights_with_llm(words, duration=200.0, clip_len=30.0, max_clips=5, detection=det_cfg)
    assert cands is not None
    assert len(cands) == 2
    assert cands[0].start == 10.0 and cands[0].end == 28.0  # clamped up to min_duration_sec=18
    assert cands[0].hook == "INSANE CLUTCH"
    assert cands[0].reason == "Setup + 1v4 finish"
    assert cands[1].start == 80.0 and cands[1].end == 135.0  # clamped down to max_duration_sec=55
    assert cands[1].hook == "BOSS MELTED"
    assert cands[1].reason == "Full boss comeback"

    # 2) {"clips": [...]} wrapper object
    wrapped_content = json.dumps({
        "clips": [{"start": 20.0, "end": 45.0, "hook": "wrapped arc", "reason": "Clean payoff", "score": 8.0}]
    })
    monkeypatch.setattr(
        sel_mod.urllib.request,
        "urlopen",
        lambda _req, timeout=25.0: _FakeHTTPResponse({"choices": [{"message": {"content": wrapped_content}}]}),
    )
    wrapped = select_highlights_with_llm(words, duration=200.0, clip_len=30.0, max_clips=3, detection=det_cfg)
    assert wrapped is not None and len(wrapped) == 1
    assert wrapped[0].start == 20.0 and wrapped[0].end == 45.0
    assert wrapped[0].hook == "WRAPPED ARC"
    assert wrapped[0].reason == "Clean payoff"


def test_select_highlights_with_llm_handles_http_and_json_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QUIK_CLIP_LLM_BASE_URL", "http://127.0.0.1:11434/v1")
    monkeypatch.setenv("QUIK_CLIP_LLM_MODEL", "test-model")
    words = _sample_words(count=25, step=3.0)

    def _raise_url_err(_req: Any, timeout: float = 25.0) -> Any:
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(sel_mod.urllib.request, "urlopen", _raise_url_err)
    assert select_highlights_with_llm(words, duration=120.0) is None

    monkeypatch.setattr(
        sel_mod.urllib.request,
        "urlopen",
        lambda _req, timeout=25.0: _FakeHTTPResponse({"choices": [{"message": {"content": "not valid json"}}]}),
    )
    assert select_highlights_with_llm(words, duration=120.0) is None


# ---------------------------------------------------------------------------
# 4. FCPXML 1.10 Export (publish_kit.py)
# ---------------------------------------------------------------------------


def test_write_fcpxml_structure_and_marker(tmp_path: Path) -> None:
    media = tmp_path / "clip_01.mp4"
    media.write_bytes(b"\x00\x00\x00\x18ftypmp42")
    out_xml = tmp_path / "clip_01.fcpxml"

    written = write_fcpxml(
        out_xml,
        title="Insane Clutch",
        media_path=media,
        duration_sec=12.5,
        fps=30,
        width=1080,
        height=1920,
        hook="INSANE CLUTCH",
    )
    assert written == out_xml and out_xml.is_file()

    root = ET.fromstring(out_xml.read_text(encoding="utf-8"))
    assert root.tag == "fcpxml"
    assert root.attrib["version"] == "1.10"

    fmt = root.find("./resources/format")
    assert fmt is not None
    assert fmt.attrib["width"] == "1080"
    assert fmt.attrib["height"] == "1920"
    assert fmt.attrib["frameDuration"] == "1/30s"

    asset = root.find("./resources/asset")
    assert asset is not None
    assert asset.attrib["duration"] == "375/30s"

    asset_clip = root.find("./library/event/project/sequence/spine/asset-clip")
    assert asset_clip is not None
    assert asset_clip.attrib["duration"] == "375/30s"

    marker = asset_clip.find("marker")
    assert marker is not None
    assert marker.attrib["value"] == "INSANE CLUTCH"

    # Without hook -> no marker element
    no_hook_xml = tmp_path / "clip_no_hook.fcpxml"
    write_fcpxml(no_hook_xml, title="Plain", media_path=media, duration_sec=5.0, fps=60, hook="")
    root2 = ET.fromstring(no_hook_xml.read_text(encoding="utf-8"))
    clip2 = root2.find("./library/event/project/sequence/spine/asset-clip")
    assert clip2 is not None
    assert clip2.attrib["duration"] == "300/60s"
    assert clip2.find("marker") is None


def test_build_publish_kit_includes_fcpxml_in_zip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    mp4 = tmp_path / "highlight.mp4"
    mp4.write_bytes(b"fake-mp4-bytes")

    def _fake_cover(_mp4: Path, cover_path: Path | None = None, at_sec: float | None = None) -> Path:
        out = cover_path or _mp4.with_suffix(".cover.jpg")
        out.write_bytes(b"\xff\xd8\xff\xd9")
        return out

    monkeypatch.setattr(kit_mod, "extract_cover_frame", _fake_cover)
    kit = build_publish_kit(
        {"clip": str(mp4), "start": 5.0, "end": 20.0, "hook": "BIG PLAY", "fps": 30},
        default_hashtags=["#shorts", "#gaming", "#clips"],
    )

    fcpxml_path = Path(kit["fcpxml"])
    zip_path = Path(kit["kit_path"])
    assert fcpxml_path.is_file()
    assert zip_path.is_file()
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())
    assert fcpxml_path.name in names
    assert mp4.name in names
    assert Path(kit["edl"]).name in names
    assert Path(kit["post_file"]).name in names


# ---------------------------------------------------------------------------
# 5. OBS Replay Buffer Watcher (watcher.py)
# ---------------------------------------------------------------------------


def test_watch_folder_processes_once_and_persists_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    replays_dir = tmp_path / "replays"
    work_dir = tmp_path / "work"
    replays_dir.mkdir()
    replay = replays_dir / "replay_001.mp4"
    replay.write_bytes(b"dummy-replay-data")

    cfg = Config(paths=PathsConfig(work_dir=str(work_dir)), root_dir=tmp_path)
    calls: list[dict[str, Any]] = []

    def _fake_run_pipeline(source: str, config: Config, **kwargs: Any) -> dict[str, Any]:
        calls.append({"source": source, "mode": kwargs.get("mode"), "preset": config.captions.preset})
        return {"ok": True, "clips": [{"clip": str(tmp_path / "out.mp4")}]}

    monkeypatch.setattr(watch_mod, "run_pipeline", _fake_run_pipeline)

    first = watch_folder(
        replays_dir,
        cfg,
        mode="pip",
        caption_preset="neon",
        settle_sec=0.0,
        process_existing=True,
        once=True,
    )
    assert len(first) == 1
    assert first[0]["ok"] is True
    assert len(calls) == 1
    assert calls[0]["mode"] == "greenscreen"
    assert calls[0]["preset"] == "neon"

    state_file = watcher_state_path(work_dir, replays_dir)
    assert state_file.is_file()
    saved_state = json.loads(state_file.read_text(encoding="utf-8"))
    assert "replay_001.mp4" in saved_state

    second = watch_folder(
        replays_dir,
        cfg,
        mode="pip",
        caption_preset="neon",
        settle_sec=0.0,
        process_existing=True,
        once=True,
    )
    assert second == []
    assert len(calls) == 1


# ---------------------------------------------------------------------------
# 6. Local Studio Web UI (ui_server.py)
# ---------------------------------------------------------------------------


def test_studio_ui_server_endpoints_and_security(tmp_path: Path) -> None:
    in_dir = tmp_path / "input"
    out_dir = tmp_path / "output"
    work_dir = tmp_path / "work"
    in_dir.mkdir()
    out_dir.mkdir()
    work_dir.mkdir()

    dummy_rec = in_dir / "obs_capture.mp4"
    dummy_rec.write_bytes(b"0123456789abcdef")

    out_clip = out_dir / "rendered.mp4"
    out_clip.write_bytes(b"ABCDEFGHIJ")

    cfg = Config(
        paths=PathsConfig(input_dir=str(in_dir), output_dir=str(out_dir), work_dir=str(work_dir)),
        queue=QueueConfig(db_path=str(work_dir / "jobs.db")),
        root_dir=tmp_path,
    )
    server = create_ui_server(cfg, host="127.0.0.1", port=0)
    port = server.server_address[1]
    base = f"http://127.0.0.1:{port}"
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()

    try:
        # GET / -> 200 HTML
        with urllib.request.urlopen(f"{base}/", timeout=5) as resp:
            assert resp.status == 200
            html = resp.read().decode("utf-8")
            assert "QuiK-Clip Studio" in html

        # GET /api/presets -> 5 modes, 5 caption presets, bg presets
        with urllib.request.urlopen(f"{base}/api/presets", timeout=5) as resp:
            assert resp.status == 200
            presets = json.loads(resp.read().decode("utf-8"))
            assert presets["ok"] is True
            assert presets["default_mode"] == "split"
            assert [m["id"] for m in presets["modes"][:2]] == ["split", "blur"]
            assert len(presets["modes"]) == 5
            assert len(presets["caption_presets"]) == 5
            assert len(presets["bg_presets"]) >= 1

        # GET /api/recordings -> lists dummy .mp4
        with urllib.request.urlopen(f"{base}/api/recordings", timeout=5) as resp:
            assert resp.status == 200
            recs = json.loads(resp.read().decode("utf-8"))
            assert recs["ok"] is True
            assert [r["name"] for r in recs["recordings"]] == ["obs_capture.mp4"]

        # GET /api/file?path=../../etc/passwd -> 403 Forbidden
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(f"{base}/api/file?path=../../etc/passwd", timeout=5)
        assert exc_info.value.code == 403

        # GET /api/file?path=<valid> with Range: bytes=0-3 -> 206 Partial Content
        q_path = urllib.parse.quote(str(out_clip))
        req = urllib.request.Request(f"{base}/api/file?path={q_path}", headers={"Range": "bytes=0-3"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            assert resp.status == 206
            assert resp.headers.get("Content-Range") == "bytes 0-3/10"
            assert resp.read() == b"ABCD"
    finally:
        shutdown_ui_server(server)
        thread.join(timeout=5)


# ---------------------------------------------------------------------------
# 7. CLI & MCP Wiring
# ---------------------------------------------------------------------------


def test_cli_parser_and_overrides_for_run_watch_ui() -> None:
    parser = build_parser()

    run_args = parser.parse_args(["run", "video.mp4", "--mode", "pip", "--caption-style", "hormozi"])
    assert run_args.command == "run"
    assert run_args.mode == "pip"
    assert run_args.caption_style == "hormozi"
    assert build_cli_overrides(run_args) == {"captions": {"preset": "hormozi"}}

    watch_args = parser.parse_args(["watch", "./replays", "--once", "--mode", "pip", "--caption-style", "neon"])
    assert watch_args.command == "watch"
    assert watch_args.folder == "./replays"
    assert watch_args.once is True
    assert watch_args.mode == "pip"
    assert watch_args.caption_style == "neon"

    ui_args = parser.parse_args(["ui", "--port", "8765"])
    assert ui_args.command == "ui"
    assert ui_args.port == 8765


def test_mcp_list_styles_and_submit_clip_job_caption_style(tmp_path: Path) -> None:
    cfg = Config(queue=QueueConfig(db_path=str(tmp_path / "jobs.db")), root_dir=tmp_path)
    seen_payloads: list[dict[str, Any]] = []

    def _fake_processor(payload: dict[str, Any]) -> dict[str, Any]:
        seen_payloads.append(payload)
        return {"ok": True, "clips": []}

    q = JobQueue(cfg, processor=_fake_processor)
    server = mcp_mod.build_server(cfg, queue=q)

    dummy_mp4 = tmp_path / "match.mp4"
    dummy_mp4.write_bytes(b"dummy-mp4")

    try:
        styles = _call_mcp_tool(server, "list_styles", {})
        assert styles["ok"] is True
        assert styles["default_mode"] == "split"
        assert [m["id"] for m in styles["modes"][:2]] == ["split", "blur"]
        cap_ids = {p["id"] for p in styles["caption_presets"]}
        assert cap_ids == {"wordpop", "hormozi", "mrbeast", "minimal", "neon"}
        gs_mode = next(m for m in styles["modes"] if m["id"] == "greenscreen")
        assert "pip" in gs_mode["aliases"]

        bad = _call_mcp_tool(
            server,
            "submit_clip_job",
            {"source": str(dummy_mp4), "mode": "pip", "caption_style": "invalid_preset"},
        )
        assert "error" in bad
        assert "caption_style" in bad["error"]

        good = _call_mcp_tool(
            server,
            "submit_clip_job",
            {"source": str(dummy_mp4), "mode": "pip", "caption_style": "neon"},
        )
        assert good.get("ok") is True
        assert good.get("job_id")
    finally:
        q.shutdown(wait=True)

    assert len(seen_payloads) == 1
    assert seen_payloads[0]["mode"] == "greenscreen"
    assert seen_payloads[0]["overrides"] == {"captions": {"preset": "neon"}}
