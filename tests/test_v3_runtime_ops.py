"""v3.0.0 Slice 3 regression tests: pipeline, config, queue, CLI, watcher, MCP, UI, paths."""

from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

import dropzone_clipper as cli_mod
import dropzone_clipper.mcp_server as mcp_mod
import dropzone_clipper.pipeline as pipeline_mod
import dropzone_clipper.reframe as reframe_mod
import dropzone_clipper.ui_server as ui_mod
import dropzone_clipper.watcher as watch_mod
from dropzone_clipper.config import (
    BgMusicConfig,
    Config,
    DetectionConfig,
    PathsConfig,
    QueueConfig,
    ServerConfig,
    load_config,
    resolve_bg_music_config,
)
from dropzone_clipper.paths import FALLBACK_VERSION, resolve_model_path
from dropzone_clipper.pipeline import (
    _parse_section_start_sec,
    _select_candidates,
    clean_work_dir,
    detect_highlights,
    run_pipeline,
)
from dropzone_clipper.queue import JobQueue
from dropzone_clipper.selector import ClipCandidate
from dropzone_clipper.signals import VideoMeta, WordTiming
from dropzone_clipper.ui_server import create_ui_server, shutdown_ui_server
from dropzone_clipper.watcher import watch_folder, watcher_state_path


def _parse_mcp_response(resp) -> dict[str, Any]:
    text = resp.text.strip()
    if text.startswith("event:"):
        for line in text.splitlines():
            if line.startswith("data: "):
                return json.loads(line[6:])
    return resp.json()


# ---------------------------------------------------------------------------
# 1. Pipeline: detect_highlights(max_clips), cam_box validation, PiP assets,
#    URL shifting + chat_only ASR, hybrid LLM backfill, clean_work_dir
# ---------------------------------------------------------------------------


def test_detect_highlights_accepts_max_clips_and_cmd_detect_no_typeerror(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    vid = tmp_path / "vod.mp4"
    vid.write_bytes(b"fake-video")
    audio_bins = [{"t": float(t), "db": -5.0 if t in (20, 80, 140) else -32.0, "centroid": 1200.0} for t in range(180)]
    monkeypatch.setattr(
        pipeline_mod,
        "load_or_extract_signals",
        lambda **_kw: (VideoMeta(1920, 1080, 30.0, 180.0), [], audio_bins, []),
    )
    cfg = Config(paths=PathsConfig(work_dir=str(tmp_path / "work")), root_dir=tmp_path)

    res = detect_highlights(str(vid), cfg, max_clips=1)
    assert res.get("ok") is True
    assert len(res["candidates"]) == 1

    # CLI `quik-clip detect --top 1 --json` must work without TypeError
    cli_mod.main(["detect", str(vid), "--top", "1", "--work-dir", str(tmp_path / "work"), "--json"])
    out = json.loads(capsys.readouterr().out)
    assert out.get("ok") is True
    assert len(out["candidates"]) == 1


def test_run_pipeline_invalid_cam_box_returns_error_dict(tmp_path: Path) -> None:
    vid = tmp_path / "vod.mp4"
    vid.write_bytes(b"fake")
    cfg = Config(paths=PathsConfig(work_dir=str(tmp_path / "work"), output_dir=str(tmp_path / "out")), root_dir=tmp_path)

    res = run_pipeline(str(vid), cfg, cam_box="not,valid,ints,here")
    assert "error" in res
    assert "cam_box" in res["error"]

    res_bad_dims = run_pipeline(str(vid), cfg, cam_box="10,10,0,100")
    assert "error" in res_bad_dims


def test_render_one_clip_uses_pip_overlay_assets_and_cleans_up_on_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    src = tmp_path / "src.mp4"
    src.write_bytes(b"00")
    work = tmp_path / "work"
    out = tmp_path / "out" / "clip1.mp4"
    work.mkdir()
    out.parent.mkdir()

    alpha_png = work / "clip1_pip_alpha.png"
    bezel_png = work / "clip1_pip_bezel.png"

    def _fake_pip_assets(cam_box, work_dir, stem, target_height=430):
        alpha_png.write_bytes(b"PNG-ALPHA")
        bezel_png.write_bytes(b"PNG-BEZEL")
        return {"alpha_png": alpha_png, "bezel_png": bezel_png, "cam_box": cam_box, "target_height": target_height}

    seen_kwargs: dict[str, Any] = {}

    def _failing_render(**kw: Any) -> None:
        seen_kwargs.update(kw)
        raise RuntimeError("simulated render failure")

    monkeypatch.setattr(pipeline_mod, "probe_video", lambda _p: VideoMeta(1920, 1080, 30.0, 20.0))
    monkeypatch.setattr(pipeline_mod, "detect_facecam_regions", lambda **_kw: ((10, 20, 200, 150), [(10, 20, 200, 150)]))
    monkeypatch.setattr(pipeline_mod, "plan_track_sendcmd", lambda **_kw: "scale=1080:1920")
    monkeypatch.setattr(reframe_mod, "render_pip_overlay_assets", _fake_pip_assets, raising=False)
    monkeypatch.setattr(pipeline_mod, "render_clip_nvenc", _failing_render)

    cfg = Config(queue=QueueConfig(cleanup_temp=True), root_dir=tmp_path)
    cancel_fn = lambda: False  # noqa: E731

    with pytest.raises(RuntimeError, match="simulated render failure"):
        pipeline_mod._render_one_clip(
            video_path=src,
            clip_start=0.0,
            clip_end=10.0,
            out_mp4=out,
            work_dir=work,
            config=cfg,
            mode="greenscreen",
            bg_music=False,
            cancel_check=cancel_fn,
        )

    assert seen_kwargs["cutout_path"] is None
    assert seen_kwargs["pip_assets"]["alpha_png"] == alpha_png
    assert seen_kwargs["cancel_check"] is cancel_fn
    # Even after exception, PNGs + ASS + sendcmd were cleaned up in finally:
    assert not alpha_png.exists()
    assert not bezel_png.exists()
    assert not (work / "clip1.ass").exists()
    assert not (work / "clip1.sendcmd").exists()


def test_hybrid_llm_backfill_preserves_bookmarks_and_score_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pipeline_mod, "llm_configured", lambda: True)
    monkeypatch.setattr(
        pipeline_mod,
        "select_highlights_with_llm",
        lambda *a, **kw: [ClipCandidate(start=10.0, end=35.0, peak=20.0, score=9.5, hook="LLM PICK")],
    )
    audio_bins = [{"t": float(t), "db": -4.0 if 115 <= t <= 125 else -32.0, "centroid": 1500.0} for t in range(180)]
    words = [
        WordTiming(118.0, 118.5, "clip", 0.99),
        WordTiming(118.6, 119.0, "that!", 0.99),
    ]
    det = DetectionConfig(min_gap_sec=20.0, snap_to_sentence=False)
    selected = _select_candidates(
        duration=180.0,
        scenes=[],
        audio_bins=audio_bins,
        words=words,
        heatmap=[],
        chat_bins=[],
        chat_bin_sec=10.0,
        clip_len=25.0,
        top_k=2,
        detection=det,
    )
    assert len(selected) == 2
    assert any(c.hook == "LLM PICK" for c in selected)
    assert any(c.reason == "voice_bookmark" for c in selected)


def test_url_mode_shifts_scenes_audio_bins_peak_and_section_offset(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert _parse_section_start_sec("*815-850") == 815.0
    assert _parse_section_start_sec("*13:35-14:10") == 815.0
    assert _parse_section_start_sec("*01:02:03-01:05:00") == 3723.0

    work = tmp_path / "work"
    out = tmp_path / "out"
    ingest_audio = work / "ingest" / "vod.m4a"
    ingest_audio.parent.mkdir(parents=True)
    ingest_audio.write_bytes(b"audio")
    seg_mp4 = work / "sections" / "vod_clip1.mp4"
    seg_mp4.parent.mkdir(parents=True)
    seg_mp4.write_bytes(b"video")

    monkeypatch.setattr(
        pipeline_mod,
        "ingest_audio_and_chat",
        lambda _url, _dir: {"audio_path": ingest_audio, "info_json": None, "chat_path": None},
    )
    monkeypatch.setattr(
        pipeline_mod,
        "load_or_extract_signals",
        lambda **_kw: (
            VideoMeta(1920, 1080, 30.0, 200.0),
            [50.0, 105.0, 115.0, 180.0],
            [{"t": 99.0, "db": -30.0}, {"t": 105.0, "db": -8.0}, {"t": 120.0, "db": -5.0}, {"t": 150.0, "db": -30.0}],
            [WordTiming(102.0, 103.0, "boom", 0.99)],
        ),
    )
    monkeypatch.setattr(
        pipeline_mod,
        "_select_candidates",
        lambda **_kw: [ClipCandidate(start=100.0, end=130.0, peak=120.0, score=8.0, hook="BOOM")],
    )
    monkeypatch.setattr(pipeline_mod, "download_video_section", lambda *a, **kw: seg_mp4)

    captured: dict[str, Any] = {}

    def _fake_render_one(**kw: Any) -> dict[str, Any]:
        captured.update(kw)
        return {"clip": str(kw["out_mp4"]), "start": kw["clip_start"], "end": kw["clip_end"], "score": 8.0, "cam_box": None}

    monkeypatch.setattr(pipeline_mod, "_render_one_clip", _fake_render_one)
    cfg = Config(paths=PathsConfig(work_dir=str(work), output_dir=str(out)), queue=QueueConfig(cleanup_temp=True), root_dir=tmp_path)

    res = run_pipeline("https://example.com/vod", cfg, mode="blur", max_clips=1)
    assert res.get("ok") is True
    assert captured["clip_start"] == 0.0
    assert captured["clip_end"] == 30.0
    assert captured["scenes"] == [5.0, 15.0]
    assert [b["t"] for b in captured["audio_bins"]] == [5.0, 20.0]
    assert captured["peak"] == 20.0
    assert [w.start for w in captured["words"]] == [2.0]


def test_clean_work_dir_removes_stale_scratch_preserves_db_and_watcher_state(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    work = tmp_path / "work"
    (work / "sections").mkdir(parents=True)
    (work / "ingest").mkdir(parents=True)

    stale_files = [
        work / "old.wav",
        work / "old_cutout.mkv",
        work / "old_active.mp4",
        work / "old.ass",
        work / "old.sendcmd",
        work / "old_pip_alpha.png",
        work / "old_pip_bezel.png",
        work / "old_signals.json",
        work / "old.pipeline_stamp.json",
        work / "old_manifest.json",
        work / "sections" / "seg1.mp4",
        work / "ingest" / "vod.m4a",
    ]
    protected = [
        work / "dropzone_jobs.db",
        work / "dropzone_jobs.db-wal",
        work / "watcher_state.json",
        work / "watcher_state_abcdef123456.json",
    ]
    fresh_wav = work / "fresh.wav"

    old_ts = time.time() - 10 * 86400.0
    for p in stale_files + protected:
        p.write_bytes(b"x" * 128)
        os.utime(p, (old_ts, old_ts))
    fresh_wav.write_bytes(b"fresh")

    dry = clean_work_dir(work, max_age_days=7.0, dry_run=True)
    assert dry["ok"] is True
    assert dry["dry_run"] is True
    assert dry["removed_count"] == len(stale_files)
    assert all(p.exists() for p in stale_files)

    res = clean_work_dir(work, max_age_days=7.0, dry_run=False)
    assert res["ok"] is True
    assert res["removed_count"] == len(stale_files)
    assert res["freed_bytes"] == len(stale_files) * 128
    assert all(not p.exists() for p in stale_files)
    assert all(p.exists() for p in protected)
    assert fresh_wav.exists()

    # CLI subcommand `quik-clip clean --dry-run --json`
    cli_mod.main(["clean", "--work-dir", str(work), "--max-age-days", "0", "--dry-run", "--json"])
    cli_out = json.loads(capsys.readouterr().out)
    assert cli_out["ok"] is True
    assert cli_out["removed_count"] == 1


# ---------------------------------------------------------------------------
# 2. Config & Paths
# ---------------------------------------------------------------------------


def test_config_bg_ambient_lowpass_preserved_missing_file_raises_and_bro_removed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolved = resolve_bg_music_config(BgMusicConfig(preset="chill_ukulele"))
    assert resolved.eq.lowpass_hz == 3200
    assert resolved.ambient_fallback.lowpass_hz == 450

    assert "bro" not in DetectionConfig().hook_keywords

    with pytest.raises(FileNotFoundError):
        load_config(tmp_path / "does_not_exist.json")

    custom_home = tmp_path / "dyn_home"
    monkeypatch.setenv("QUIK_CLIP_HOME", str(custom_home))
    assert Config().root_dir == custom_home.resolve()

    assert FALLBACK_VERSION == "3.0.0"
    cache_dir = tmp_path / "clean_cache"
    monkeypatch.setenv("QUIK_CLIP_CACHE", str(cache_dir))
    mpath = resolve_model_path("./models/custom_yolo.pt", custom_home)
    assert mpath == (cache_dir / "models" / "custom_yolo.pt").resolve()
    assert not (cache_dir / "models").exists()  # mkdir deferred


# ---------------------------------------------------------------------------
# 3. Queue: recover_orphans=False, live owner_pid, terminal-state SQL guard, params_json
# ---------------------------------------------------------------------------


def test_queue_recover_orphans_false_live_pid_and_terminal_guard(tmp_path: Path) -> None:
    db_path = tmp_path / "jobs.db"
    vid = tmp_path / "vod.mp4"
    vid.write_bytes(b"fake")
    cfg = Config(queue=QueueConfig(db_path=str(db_path), max_workers=1), root_dir=tmp_path)

    # Seed DB via an initial queue, then insert an active job
    q0 = JobQueue(cfg, processor=lambda _p: {"ok": True}, recover_orphans=False)
    enq = q0.enqueue(str(vid), user_id="u1", mode="track", max_clips=3)
    jid_live = enq["job_id"]
    q0.shutdown(wait=True)

    # Verify params_json was persisted
    conn = sqlite3.connect(str(db_path))
    row = conn.execute("SELECT params_json FROM jobs WHERE job_id = ?", (jid_live,)).fetchone()
    assert row is not None and json.loads(row[0])["mode"] == "track"
    assert json.loads(row[0])["max_clips"] == 3

    # Insert an unowned running job + a live-PID running job
    conn.execute(
        "INSERT INTO jobs (job_id, user_id, source, status, stage, progress, owner_pid, created_at, updated_at) "
        "VALUES ('orphan_null', 'u1', ?, 'running', 'rendering', 0.3, NULL, '2026-01-01', '2026-01-01')",
        (str(vid),),
    )
    conn.execute(
        "INSERT INTO jobs (job_id, user_id, source, status, stage, progress, owner_pid, created_at, updated_at) "
        "VALUES ('live_other', 'u1', ?, 'running', 'rendering', 0.5, ?, '2026-01-01', '2026-01-01')",
        (str(vid), os.getpid()),
    )
    conn.commit()
    conn.close()

    # recover_orphans=False must NOT interrupt ANY active job
    q_ro = JobQueue(cfg, processor=lambda _p: {"ok": True}, recover_orphans=False)
    try:
        assert q_ro.get_status("orphan_null")["status"] == "running"
        assert q_ro.get_status("live_other")["status"] == "running"
    finally:
        q_ro.shutdown(wait=True)

    # recover_orphans=True interrupts NULL/dead PID, but preserves live owner_pid
    q_rec = JobQueue(cfg, processor=lambda _p: {"ok": True}, recover_orphans=True)
    try:
        assert q_rec.get_status("orphan_null")["status"] == "interrupted"
        assert q_rec.get_status("live_other")["status"] == "running"

        # Terminal-state SQL guard: cancelled job cannot be overwritten back to running/completed
        q_rec._update_job("live_other", "cancelled", 1.0, error="Cancelled by user", stage="cancelled")
        assert q_rec.get_status("live_other")["status"] == "cancelled"
        q_rec._update_job("live_other", "running", 0.7, stage="rendering")
        q_rec._update_job("live_other", "completed", 1.0, result_json='{"ok": true}', stage="completed")
        assert q_rec.get_status("live_other")["status"] == "cancelled"
    finally:
        q_rec.shutdown(wait=True)


# ---------------------------------------------------------------------------
# 4. MCP Server: .fcpxml/.post.txt downloads, tenant isolation, persist kits
# ---------------------------------------------------------------------------


def test_mcp_downloads_fcpxml_post_txt_and_tenant_isolation(tmp_path: Path) -> None:
    out_dir = tmp_path / "output"
    out_dir.mkdir()
    clip_a = out_dir / "alice_clip.mp4"
    clip_a.write_bytes(b"alice-mp4")
    fcpxml_a = out_dir / "alice_clip.fcpxml"
    fcpxml_a.write_text("<fcpxml version='1.10'/>", encoding="utf-8")
    post_a = out_dir / "alice_clip.post.txt"
    post_a.write_text("INSANE PLAY\n#shorts\n", encoding="utf-8")
    edl_a = out_dir / "alice_clip.edl"
    edl_a.write_text("TITLE: TEST\n", encoding="utf-8")
    plain_txt = out_dir / "secret.txt"
    plain_txt.write_text("do not serve", encoding="utf-8")

    cfg = Config(
        paths=PathsConfig(output_dir=str(out_dir)),
        queue=QueueConfig(db_path=str(tmp_path / "jobs.db")),
        server=ServerConfig(
            transport="streamable-http",
            stateless_http=True,
            public_base_url="https://clip.example.com",
            allowed_hosts=("testserver", "127.0.0.1:*", "clip.example.com"),
            api_keys={
                "alice_tok": {"user_id": "alice"},
                "bob_tok": {"user_id": "bob"},
            },
        ),
        root_dir=tmp_path,
    )
    q = JobQueue(
        cfg,
        processor=lambda _p: {
            "ok": True,
            "clips": [
                {
                    "clip": str(clip_a),
                    "edl": str(edl_a),
                    "fcpxml": str(fcpxml_a),
                    "post_file": str(post_a),
                }
            ],
        },
    )
    server = mcp_mod.build_server(cfg, queue=q)
    ts = mcp_mod._build_transport_security(cfg)
    app = server.streamable_http_app(stateless_http=True, transport_security=ts)

    try:
        with TestClient(app) as client:
            mcp_hdrs = {"Accept": "application/json, text/event-stream", "Authorization": "Bearer alice_tok"}
            sub = client.post(
                "/mcp",
                headers=mcp_hdrs,
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": "submit_clip_job", "arguments": {"source": "https://example.com/vod"}},
                },
            )
            job_id = _parse_mcp_response(sub)["result"]["structuredContent"]["job_id"]
            time.sleep(0.05)

            st = client.post(
                "/mcp",
                headers=mcp_hdrs,
                json={
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "get_job_status", "arguments": {"job_id": job_id}},
                },
            )
            clip_out = _parse_mcp_response(st)["result"]["structuredContent"]["result"]["clips"][0]
            assert clip_out["edl_download_url"] == "https://clip.example.com/downloads/alice_clip.edl"
            assert clip_out["fcpxml_download_url"] == "https://clip.example.com/downloads/alice_clip.fcpxml"
            assert clip_out["post_text_download_url"] == "https://clip.example.com/downloads/alice_clip.post.txt"

            # Alice can download .fcpxml and .post.txt, but NOT bare .txt
            r_xml = client.get("/downloads/alice_clip.fcpxml", headers={"Authorization": "Bearer alice_tok"})
            assert r_xml.status_code == 200
            assert r_xml.headers["content-type"].startswith("application/xml")

            r_post = client.get("/downloads/alice_clip.post.txt", headers={"Authorization": "Bearer alice_tok"})
            assert r_post.status_code == 200
            assert r_post.headers["content-type"].startswith("text/plain")

            r_plain = client.get("/downloads/secret.txt", headers={"Authorization": "Bearer alice_tok"})
            assert r_plain.status_code == 400

            # Tenant isolation: Bob MUST be forbidden from downloading Alice's job artifacts
            assert client.get("/downloads/alice_clip.mp4", headers={"Authorization": "Bearer bob_tok"}).status_code == 403
            assert client.get("/downloads/alice_clip.fcpxml", headers={"Authorization": "Bearer bob_tok"}).status_code == 403
            assert client.get("/downloads/alice_clip.post.txt", headers={"Authorization": "Bearer bob_tok"}).status_code == 403
    finally:
        q.shutdown(wait=True)


# ---------------------------------------------------------------------------
# 5. UI Server: CSRF guard, malformed overrides -> 400, /api/health cache
# ---------------------------------------------------------------------------


def test_ui_server_csrf_malformed_overrides_and_health_cache(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    health_calls = 0

    def _fake_health(_cfg: Config) -> dict[str, Any]:
        nonlocal health_calls
        health_calls += 1
        return {"ok": True, "calls": health_calls}

    monkeypatch.setattr(ui_mod, "check_environment", _fake_health)

    cfg = Config(queue=QueueConfig(db_path=str(tmp_path / "ui.db")), root_dir=tmp_path)
    q = JobQueue(cfg, processor=lambda _p: {"ok": True, "clips": []}, recover_orphans=False)
    server = create_ui_server(cfg, host="127.0.0.1", port=0, queue=q)
    port = server.server_address[1]
    base = f"http://127.0.0.1:{port}"
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()

    vid = tmp_path / "vid.mp4"
    vid.write_bytes(b"00")

    try:
        assert ui_mod._StudioRequestHandler.timeout == 30

        # Non-JSON Content-Type rejected (415)
        req_ct = urllib.request.Request(
            f"{base}/api/jobs",
            data=b'{"source": "x"}',
            headers={"Content-Type": "text/plain"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_ct:
            urllib.request.urlopen(req_ct, timeout=5)
        assert exc_ct.value.code == 415

        # Cross-origin Origin rejected (403)
        req_orig = urllib.request.Request(
            f"{base}/api/jobs",
            data=json.dumps({"source": str(vid)}).encode("utf-8"),
            headers={"Content-Type": "application/json", "Origin": "https://evil.example.com"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_orig:
            urllib.request.urlopen(req_orig, timeout=5)
        assert exc_orig.value.code == 403

        # Malformed nested overrides section returns 400 (not 500)
        req_bad_ov = urllib.request.Request(
            f"{base}/api/jobs",
            data=json.dumps({"source": str(vid), "overrides": {"detection": "not-a-dict"}}).encode("utf-8"),
            headers={"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{port}"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_ov:
            urllib.request.urlopen(req_bad_ov, timeout=5)
        assert exc_ov.value.code == 400

        # /api/health cached for 30s and refreshed via ?refresh=1
        with urllib.request.urlopen(f"{base}/api/health", timeout=5) as r1:
            assert json.loads(r1.read().decode("utf-8"))["calls"] == 1
        with urllib.request.urlopen(f"{base}/api/health", timeout=5) as r2:
            assert json.loads(r2.read().decode("utf-8"))["calls"] == 1
        with urllib.request.urlopen(f"{base}/api/health?refresh=1", timeout=5) as r3:
            assert json.loads(r3.read().decode("utf-8"))["calls"] == 2
    finally:
        shutdown_ui_server(server)
        thread.join(timeout=2.0)
        q.shutdown(wait=True)


# ---------------------------------------------------------------------------
# 6. Watcher: transient retry, per-folder hashed state, CLI watch flags
# ---------------------------------------------------------------------------


def test_watcher_retries_transient_errors_and_hashes_state_per_folder(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    replays = tmp_path / "replays"
    work = tmp_path / "work"
    replays.mkdir()
    clip = replays / "cap_01.mp4"
    clip.write_bytes(b"video-bytes")

    cfg = Config(paths=PathsConfig(work_dir=str(work)), root_dir=tmp_path)
    attempts = 0

    def _flaky_pipeline(source: str, config: Config, **kwargs: Any) -> dict[str, Any]:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("transient IO error")
        return {"ok": True, "clips": [{"clip": str(tmp_path / "out.mp4")}]}

    monkeypatch.setattr(watch_mod, "run_pipeline", _flaky_pipeline)

    # First run fails transiently -> must NOT permanently mark seen
    r1 = watch_folder(replays, cfg, settle_sec=0.0, process_existing=True, once=True)
    assert len(r1) == 1 and r1[0]["ok"] is False
    sp = watcher_state_path(work, replays)
    assert not sp.exists() or "cap_01.mp4" not in json.loads(sp.read_text(encoding="utf-8"))

    # Second run retries and succeeds -> now persisted in hashed state file
    r2 = watch_folder(replays, cfg, settle_sec=0.0, process_existing=True, once=True)
    assert len(r2) == 1 and r2[0]["ok"] is True
    assert sp.is_file()
    assert "cap_01.mp4" in json.loads(sp.read_text(encoding="utf-8"))

    # Third run skips already-seen file
    r3 = watch_folder(replays, cfg, settle_sec=0.0, process_existing=True, once=True)
    assert r3 == []
    assert attempts == 2

    # CLI watch new flags parse cleanly
    parser = cli_mod.build_parser()
    wargs = parser.parse_args(
        ["watch", str(replays), "--safe-zone", "universal", "--punch-zoom", "--cam-box", "10,20,300,200", "--no-asr", "--once"]
    )
    assert wargs.safe_zone == "universal"
    assert wargs.punch_zoom is True
    assert wargs.cam_box == "10,20,300,200"
    assert wargs.no_asr is True
    assert cli_mod.build_cli_overrides(wargs) == {
        "captions": {"safe_zone": "universal"},
        "reframe": {"punch_zoom": True},
    }
