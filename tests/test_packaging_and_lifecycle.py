import asyncio
import json
import sqlite3
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path

import dropzone_clipper as cli_mod
import dropzone_clipper.mcp_server as mcp_mod
from dropzone_clipper.config import Config, PathsConfig, QueueConfig, TierConfig, load_config
from dropzone_clipper.paths import (
    get_cache_root,
    get_data_root,
    get_install_mode,
    get_version,
    resolve_catalog_path,
    resolve_fonts_dir,
    resolve_model_path,
)
from dropzone_clipper.publish_kit import build_publish_kit, format_post_copy
from dropzone_clipper.queue import JobQueue
from dropzone_clipper.resume import clear_pipeline_cache, load_stamp, record_stage, stage_hash, stamp_matches


def _call_tool_sync(server, name: str, args: dict):
    async def _run():
        res = await server.call_tool(name, args)
        if hasattr(res, "structured_content") and res.structured_content is not None:
            return res.structured_content
        if isinstance(res, tuple) and len(res) == 2 and isinstance(res[1], dict):
            return res[1]
        return res

    return asyncio.run(_run())


def test_paths_relocatable_home_cache_and_bundled_assets(tmp_path: Path, monkeypatch) -> None:
    home = tmp_path / "quik_home"
    cache = tmp_path / "quik_cache"
    monkeypatch.setenv("QUIK_CLIP_HOME", str(home))
    monkeypatch.setenv("QUIK_CLIP_CACHE", str(cache))

    assert get_data_root() == home.resolve()
    assert get_cache_root() == cache.resolve()
    assert get_install_mode() == "package"
    assert isinstance(get_version(), str) and len(get_version()) >= 3

    cfg = load_config()
    assert cfg.root_dir == home.resolve()

    # Bundled fonts & catalog must resolve even when home is an empty directory
    fonts = resolve_fonts_dir(home)
    assert fonts is not None and fonts.is_dir()
    assert any(fonts.glob("*.ttf"))

    cat = resolve_catalog_path(home / "assets" / "music")
    assert cat is not None and cat.is_file()

    # Non-existent model falls back into persistent user cache dir
    mpath = resolve_model_path("./models/nonexistent-custom-model.pt", home)
    assert mpath.parent == (cache / "models").resolve()
    assert mpath.name == "nonexistent-custom-model.pt"


def test_resume_stamp_and_clear_cache(tmp_path: Path) -> None:
    work = tmp_path / "work"
    work.mkdir()
    sig_file = work / "vod_small_signals.json"
    wav_file = work / "vod.wav"
    sig_file.write_text("{}", encoding="utf-8")
    wav_file.write_bytes(b"RIFF")

    d1 = stage_hash({"model": "small", "size": 100})
    d2 = stage_hash({"model": "large-v3-turbo", "size": 100})
    assert d1 != d2

    record_stage(work, "vod", "signals", d1, artifact=sig_file)
    loaded = load_stamp(work, "vod")
    assert stamp_matches(loaded, "signals", d1) is True
    assert stamp_matches(loaded, "signals", d2) is False

    removed = clear_pipeline_cache(work, "vod")
    assert removed == 3
    assert not sig_file.exists()
    assert not wav_file.exists()
    assert load_stamp(work, "vod") == {}


def test_publish_kit_cover_post_and_zip(tmp_path: Path) -> None:
    mp4 = tmp_path / "demo_clip.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=0x1e293b:s=360x640:r=24:d=2.0",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=2.0",
            "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac",
            str(mp4),
        ],
        check=True,
    )
    meta = tmp_path / "demo_clip.meta.json"
    meta.write_text(json.dumps({"hook": "INSANE CLUTCH"}), encoding="utf-8")
    ass = tmp_path / "demo_clip.ass"
    ass.write_text("[Script Info]\n", encoding="utf-8")

    kit = build_publish_kit(
        {
            "clip": str(mp4),
            "meta": str(meta),
            "ass": str(ass),
            "start": 12.5,
            "end": 14.5,
            "hook": "INSANE CLUTCH",
            "music_credit": "Music: Cozy Lofi (StreamBeats)",
        },
        default_hashtags=("#shorts", "#gaming", "#clips", "#twitch", "#extra_ignored"),
        fps=30,
    )
    assert kit["cover"] and Path(kit["cover"]).is_file()
    assert kit["edl"] and Path(kit["edl"]).is_file()
    edl_text = Path(kit["edl"]).read_text(encoding="utf-8")
    assert "TITLE: INSANE CLUTCH" in edl_text
    assert "00:00:12:15 00:00:14:15" in edl_text
    assert Path(kit["post_file"]).is_file()
    assert Path(kit["kit_path"]).is_file()
    # Capped at 4 hashtags max
    assert "#extra_ignored" not in kit["post_text"]
    assert "#twitch" in kit["post_text"]

    with zipfile.ZipFile(kit["kit_path"], "r") as zf:
        names = set(zf.namelist())
        assert {
            "demo_clip.mp4",
            "demo_clip.cover.jpg",
            "demo_clip.post.txt",
            "demo_clip.edl",
            "demo_clip.meta.json",
            "demo_clip.ass",
        } <= names

    copy_txt = format_post_copy("TEST", ["shorts", "#gaming"])
    assert "#shorts #gaming" in copy_txt


def test_queue_progress_cancel_subprocess_partial_and_restart_recovery(tmp_path: Path) -> None:
    db_path = tmp_path / "jobs.db"
    vid = tmp_path / "vod.mp4"
    vid.write_bytes(b"fake")
    cfg = Config(
        queue=QueueConfig(db_path=str(db_path), max_workers=2),
        tiers={"pro": TierConfig(max_vod_sec=3600, monthly_vod_limit=50)},
        root_dir=tmp_path,
    )

    # 1. Cancel active job with a real child subprocess
    started = threading.Event()
    proc_holder: dict[str, subprocess.Popen] = {}
    q_ref: dict[str, JobQueue] = {}

    def slow_subproc(payload: dict) -> dict:
        jid = payload["job_id"]
        q_inst = q_ref["q"]
        q_inst.report_progress(jid, "rendering", 0.5, eta_sec=12.0)
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        proc_holder["proc"] = proc
        q_inst.register_process(jid, proc)
        started.set()
        try:
            proc.wait(timeout=10)
        finally:
            q_inst.unregister_process(jid, proc)
        return {"ok": True}

    q = JobQueue(cfg, processor=slow_subproc)
    q_ref["q"] = q
    try:
        enq = q.enqueue(str(vid), user_id="u1", tier="pro")
        assert enq["ok"] is True
        assert enq["poll_after_sec"] > 0
        jid = enq["job_id"]
        assert started.wait(timeout=3.0)

        mid = q.get_status(jid)
        assert mid["stage"] == "rendering"
        assert mid["eta_sec"] == 12.0
        assert mid["poll_after_sec"] > 0

        cancelled = q.cancel_job(jid, user_id="u1")
        assert cancelled["ok"] is True
        assert cancelled["status"] == "cancelled"
        assert cancelled["terminated_processes"] >= 1
        assert proc_holder["proc"].poll() is not None

        final_st = q.get_status(jid)
        assert final_st["status"] == "cancelled"
        assert final_st["poll_after_sec"] == 0
    finally:
        q.shutdown(wait=True)

    # 2. Partial terminal state
    q_part = JobQueue(
        cfg,
        processor=lambda _p: {
            "ok": True,
            "status": "partial",
            "clips": [{"clip": str(vid)}],
            "errors": [{"clip_index": 2, "error": "boom"}],
        },
    )
    try:
        enq2 = q_part.enqueue(str(vid), user_id="u2", tier="pro")
        q_part.shutdown(wait=True)
        st2 = q_part.get_status(enq2["job_id"])
        assert st2["status"] == "partial"
        assert st2["poll_after_sec"] == 0
        assert len(st2["result"]["clips"]) == 1
    finally:
        q_part.shutdown(wait=True)

    # 3. Orphaned 'running' row becomes 'interrupted' on fresh JobQueue startup
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        "INSERT INTO jobs (job_id, user_id, tier, source, status, stage, progress, created_at, updated_at) "
        "VALUES ('orphan123', 'u3', 'pro', ?, 'running', 'rendering', 0.4, '2026-01-01', '2026-01-01')",
        (str(vid),),
    )
    conn.commit()
    conn.close()

    q_rec = JobQueue(cfg, processor=lambda _p: {"ok": True})
    try:
        rec = q_rec.get_status("orphan123")
        assert rec["status"] == "interrupted"
        assert rec["poll_after_sec"] == 0
        assert "restart" in (rec["error"] or "").lower()
    finally:
        q_rec.shutdown(wait=True)


def test_mcp_new_tools_and_cli_json_outputs(tmp_path: Path, capsys) -> None:
    inp = tmp_path / "input"
    out = tmp_path / "output"
    inp.mkdir()
    out.mkdir()
    older = inp / "obs_old.mkv"
    newer = inp / "obs_new.mp4"
    older.write_bytes(b"1234")
    time.sleep(0.02)
    newer.write_bytes(b"567890")
    (inp / "obs_new.chat.json").write_text("[]", encoding="utf-8")

    cfg = Config(
        paths=PathsConfig(input_dir=str(inp), output_dir=str(out), work_dir=str(tmp_path / "work")),
        queue=QueueConfig(db_path=str(tmp_path / "jobs.db")),
        root_dir=tmp_path,
    )
    q = JobQueue(cfg, processor=lambda p: {"ok": True})
    server = mcp_mod.build_server(cfg, queue=q)
    try:
        ver = _call_tool_sync(server, "get_version", {})
        assert ver["ok"] is True
        assert ver["name"] == "quik-clip-mcp"

        styles = _call_tool_sync(server, "list_styles", {})
        assert styles["ok"] is True
        assert {m["id"] for m in styles["modes"]} == {"greenscreen", "track", "split", "blur", "dual"}
        assert len(styles["bg_presets"]) == 6

        recs = _call_tool_sync(server, "list_recordings", {"directory": str(inp), "limit": 10})
        assert recs["ok"] is True
        assert [r["name"] for r in recs["recordings"]] == ["obs_new.mp4", "obs_old.mkv"]
        assert recs["recordings"][0]["has_chat"] is True
    finally:
        q.shutdown(wait=True)

    # CLI outputs --json
    cli_mod.main(["outputs", "--output-dir", str(out), "--json"])
    captured = json.loads(capsys.readouterr().out)
    assert captured["ok"] is True
    assert captured["clips"] == []
