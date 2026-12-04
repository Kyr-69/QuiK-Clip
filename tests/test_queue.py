import threading
import time
from pathlib import Path

from dropzone_clipper.config import Config, QueueConfig
from dropzone_clipper.queue import JobQueue


def _make_cfg(tmp_path: Path, max_workers: int = 2) -> Config:
    return Config(
        queue=QueueConfig(db_path=str(tmp_path / "jobs.db"), max_workers=max_workers, cleanup_temp=True),
        root_dir=tmp_path,
    )


def test_unlimited_enqueue_no_quota_or_tier(tmp_path: Path) -> None:
    vid = tmp_path / "sample.mp4"
    vid.write_bytes(b"fake")
    q = JobQueue(_make_cfg(tmp_path), processor=lambda p: {"ok": True})
    try:
        sources = [
            str(vid),
            str(vid),
            str(vid),
            "https://example.com/long_vod_4h",
            "https://example.com/another_long_vod",
        ]
        for src in sources:
            res = q.enqueue(src, user_id="u1")
            assert res.get("ok") is True
            assert res["user_id"] == "u1"
            assert "tier" not in res
            assert "quota" not in res
    finally:
        q.shutdown(wait=True)


def test_list_jobs_scoped_without_quota(tmp_path: Path) -> None:
    vid = tmp_path / "sample.mp4"
    vid.write_bytes(b"fake")
    q = JobQueue(_make_cfg(tmp_path), processor=lambda p: {"ok": True})
    try:
        before = q.list_jobs(user_id="u2")
        assert before == {"ok": True, "jobs": []}
        assert "quota" not in before

        q.enqueue(str(vid), user_id="u1")
        q.enqueue(str(vid), user_id="u2")
        after = q.list_jobs(user_id="u2")
        assert after["ok"] is True
        assert "quota" not in after
        assert len(after["jobs"]) == 1
        assert after["jobs"][0]["user_id"] == "u2"
        assert "tier" not in after["jobs"][0]
    finally:
        q.shutdown(wait=True)


def test_concurrency_cap_respected(tmp_path: Path) -> None:
    vid = tmp_path / "sample.mp4"
    vid.write_bytes(b"fake")
    lock = threading.Lock()
    active = 0
    peak_active = 0

    def slow_proc(_payload: dict) -> dict:
        nonlocal active, peak_active
        with lock:
            active += 1
            peak_active = max(peak_active, active)
        time.sleep(0.12)
        with lock:
            active -= 1
        return {"ok": True}

    q = JobQueue(_make_cfg(tmp_path, max_workers=2), processor=slow_proc)
    try:
        job_ids = []
        for i in range(4):
            res = q.enqueue(str(vid), user_id=f"user{i}")
            assert res.get("ok") is True
            job_ids.append(res["job_id"])
        q.shutdown(wait=True)
        assert peak_active <= 2
        for jid in job_ids:
            st = q.get_status(jid)
            assert st["status"] == "completed"
    finally:
        q.shutdown(wait=True)
