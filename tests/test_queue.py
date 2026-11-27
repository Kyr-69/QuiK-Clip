import threading
import time
from pathlib import Path

from dropzone_clipper.config import Config, QueueConfig, TierConfig
from dropzone_clipper.queue import JobQueue


def _make_cfg(tmp_path: Path, max_workers: int = 2) -> Config:
    return Config(
        queue=QueueConfig(db_path=str(tmp_path / "jobs.db"), max_workers=max_workers, cleanup_temp=True),
        tiers={
            "free": TierConfig(max_vod_sec=60, monthly_vod_limit=2),
            "pro": TierConfig(max_vod_sec=3600, monthly_vod_limit=50),
        },
        root_dir=tmp_path,
    )


def test_quota_and_duration_rejection(tmp_path: Path) -> None:
    vid = tmp_path / "sample.mp4"
    vid.write_bytes(b"fake")
    q = JobQueue(_make_cfg(tmp_path), processor=lambda p: {"ok": True})
    try:
        # Unknown tier
        r_bad_tier = q.enqueue(str(vid), user_id="u1", tier="unknown")
        assert "error" in r_bad_tier

        # Exceeds max_vod_sec
        r_too_long = q.enqueue(str(vid), user_id="u1", tier="free", vod_duration_sec=120.0)
        assert "error" in r_too_long

        # 2 allowed monthly jobs
        r1 = q.enqueue(str(vid), user_id="u1", tier="free", vod_duration_sec=30.0)
        r2 = q.enqueue(str(vid), user_id="u1", tier="free", vod_duration_sec=30.0)
        assert r1.get("ok") is True
        assert r2.get("ok") is True

        # 3rd hits monthly_vod_limit=2
        r3 = q.enqueue(str(vid), user_id="u1", tier="free", vod_duration_sec=30.0)
        assert "error" in r3
    finally:
        q.shutdown(wait=True)


def test_list_jobs_returns_quota_remaining(tmp_path: Path) -> None:
    vid = tmp_path / "sample.mp4"
    vid.write_bytes(b"fake")
    q = JobQueue(_make_cfg(tmp_path), processor=lambda p: {"ok": True})
    try:
        before = q.list_jobs(user_id="u2", tier="free")
        assert before["quota"]["used"] == 0
        assert before["quota"]["limit"] == 2
        assert before["quota"]["remaining"] == 2

        q.enqueue(str(vid), user_id="u2", tier="free", vod_duration_sec=20.0)
        after = q.list_jobs(user_id="u2")
        assert after["quota"]["tier"] == "free"
        assert after["quota"]["used"] == 1
        assert after["quota"]["remaining"] == 1

        pro_view = q.list_jobs(user_id="u2", tier="pro")
        assert pro_view["quota"]["tier"] == "pro"
        assert pro_view["quota"]["limit"] == 50
        assert pro_view["quota"]["remaining"] == 49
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
            res = q.enqueue(str(vid), user_id=f"user{i}", tier="pro")
            assert res.get("ok") is True
            job_ids.append(res["job_id"])
        q.shutdown(wait=True)
        assert peak_active <= 2
        for jid in job_ids:
            st = q.get_status(jid)
            assert st["status"] == "completed"
    finally:
        q.shutdown(wait=True)
