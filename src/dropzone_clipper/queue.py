"""SQLite-backed job queue with tier quota enforcement, progress/ETA, restart recovery, and cancellation."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import threading
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .config import Config, apply_overrides
from .pipeline import PipelineCancelledError, run_pipeline, validate_source

TERMINAL_STATUSES = {"completed", "failed", "cancelled", "partial", "interrupted"}
DEFAULT_POLL_AFTER_SEC = 3


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _current_month() -> str:
    return datetime.now(UTC).strftime("%Y-%m")


class JobQueue:
    """SQLite job queue and monthly quota gate with bounded worker pool."""

    def __init__(
        self,
        config: Config,
        processor: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    ) -> None:
        self.config = config
        self.db_path: Path = config.resolve_path(config.queue.db_path)
        self._max_workers = max(1, min(2, int(config.queue.max_workers)))
        self._processor = processor or self._default_processor
        self._executor = ThreadPoolExecutor(max_workers=self._max_workers, thread_name_prefix="dz-worker")
        self._lock = threading.Lock()
        self._cancel_events: dict[str, threading.Event] = {}
        self._active_procs: dict[str, set[subprocess.Popen[Any]]] = {}
        self._partial_clips: dict[str, list[dict[str, Any]]] = {}
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_db(self) -> None:
        conn = self._connect()
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    job_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    tier TEXT NOT NULL,
                    source TEXT NOT NULL,
                    status TEXT NOT NULL,
                    stage TEXT NOT NULL DEFAULT 'queued',
                    progress REAL NOT NULL DEFAULT 0.0,
                    eta_sec REAL,
                    result_json TEXT,
                    error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            # Safe schema migration for existing DBs created before stage/eta_sec existed.
            cols = {row["name"] for row in conn.execute("PRAGMA table_info(jobs)").fetchall()}
            if "stage" not in cols:
                conn.execute("ALTER TABLE jobs ADD COLUMN stage TEXT NOT NULL DEFAULT 'queued'")
            if "eta_sec" not in cols:
                conn.execute("ALTER TABLE jobs ADD COLUMN eta_sec REAL")

            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS usage (
                    user_id TEXT NOT NULL,
                    month TEXT NOT NULL,
                    vod_count INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (user_id, month)
                )
                """
            )
            # Recover orphaned in-flight rows from a previous crashed/restarted server process.
            conn.execute(
                """
                UPDATE jobs
                SET status = 'interrupted',
                    stage = 'interrupted',
                    error = COALESCE(error, 'Interrupted by server restart'),
                    eta_sec = NULL,
                    updated_at = ?
                WHERE status IN ('queued', 'running')
                """,
                (_utc_now(),),
            )
            conn.commit()
        finally:
            conn.close()

    def is_cancelled(self, job_id: str) -> bool:
        with self._lock:
            ev = self._cancel_events.get(job_id)
            return bool(ev and ev.is_set())

    def register_process(self, job_id: str, proc: subprocess.Popen[Any]) -> None:
        should_kill = False
        with self._lock:
            ev = self._cancel_events.get(job_id)
            if ev is not None and ev.is_set():
                should_kill = True
            else:
                self._active_procs.setdefault(job_id, set()).add(proc)
        if should_kill:
            self._terminate_proc(proc)

    def unregister_process(self, job_id: str, proc: subprocess.Popen[Any]) -> None:
        with self._lock:
            procs = self._active_procs.get(job_id)
            if procs is not None:
                procs.discard(proc)

    @staticmethod
    def _terminate_proc(proc: subprocess.Popen[Any]) -> None:
        try:
            if proc.poll() is not None:
                return
            proc.terminate()
            try:
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                proc.kill()
        except OSError:
            pass

    def report_progress(
        self,
        job_id: str,
        stage: str,
        progress: float,
        eta_sec: float | None = None,
    ) -> None:
        if self.is_cancelled(job_id):
            return
        pct = max(0.0, min(1.0, float(progress)))
        conn = self._connect()
        try:
            conn.execute(
                """
                UPDATE jobs
                SET stage = ?, progress = ?, eta_sec = ?, updated_at = ?
                WHERE job_id = ? AND status IN ('queued', 'running')
                """,
                (stage, pct, eta_sec, _utc_now(), job_id),
            )
            conn.commit()
        finally:
            conn.close()

    def _record_partial_clip(self, job_id: str, clip_item: dict[str, Any]) -> None:
        with self._lock:
            clips = self._partial_clips.setdefault(job_id, [])
            clips.append(clip_item)
            snapshot = list(clips)
        conn = self._connect()
        try:
            conn.execute(
                """
                UPDATE jobs
                SET result_json = ?, updated_at = ?
                WHERE job_id = ? AND status IN ('queued', 'running')
                """,
                (json.dumps({"ok": True, "clips": snapshot}), _utc_now(), job_id),
            )
            conn.commit()
        finally:
            conn.close()

    def _default_processor(self, payload: dict[str, Any]) -> dict[str, Any]:
        job_id = str(payload["job_id"])
        cfg = apply_overrides(self.config, payload.get("overrides"))
        return run_pipeline(
            source=payload["source"],
            config=cfg,
            mode=payload.get("mode", "greenscreen"),
            max_clips=payload.get("max_clips"),
            require_absolute_local=True,
            export_kits=bool(payload.get("export_kits", False)),
            fresh=bool(payload.get("fresh", False)),
            progress_cb=lambda st, pct, eta: self.report_progress(job_id, st, pct, eta),
            cancel_check=lambda: self.is_cancelled(job_id),
            on_process_start=lambda proc: self.register_process(job_id, proc),
            on_process_end=lambda proc: self.unregister_process(job_id, proc),
            on_clip_done=lambda item: self._record_partial_clip(job_id, item),
        )

    def enqueue(
        self,
        source: str,
        user_id: str = "default",
        tier: str = "free",
        mode: str = "greenscreen",
        max_clips: int | None = None,
        overrides: dict[str, Any] | None = None,
        vod_duration_sec: float | None = None,
        require_absolute_local: bool = True,
        export_kits: bool = False,
        fresh: bool = False,
    ) -> dict[str, Any]:
        ok, err = validate_source(source, require_absolute_local=require_absolute_local)
        if not ok:
            return {"error": err}

        tier_cfg = self.config.tiers.get(tier)
        if tier_cfg is None:
            return {"error": f"Unknown tier: {tier}"}

        if vod_duration_sec is not None and vod_duration_sec > tier_cfg.max_vod_sec:
            return {
                "error": (
                    f"VOD duration {vod_duration_sec:.0f}s exceeds {tier} tier limit "
                    f"({tier_cfg.max_vod_sec}s)"
                )
            }

        month = _current_month()
        job_id = uuid.uuid4().hex[:12]
        now = _utc_now()

        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT vod_count FROM usage WHERE user_id = ? AND month = ?",
                (user_id, month),
            ).fetchone()
            used = int(row["vod_count"]) if row else 0
            if used >= tier_cfg.monthly_vod_limit:
                return {
                    "error": (
                        f"Monthly VOD limit ({tier_cfg.monthly_vod_limit}) reached "
                        f"for user '{user_id}' on tier '{tier}'"
                    )
                }

            conn.execute(
                """
                INSERT INTO usage (user_id, month, vod_count)
                VALUES (?, ?, 1)
                ON CONFLICT(user_id, month) DO UPDATE SET vod_count = vod_count + 1
                """,
                (user_id, month),
            )
            conn.execute(
                """
                INSERT INTO jobs (job_id, user_id, tier, source, status, stage, progress, eta_sec, result_json, error, created_at, updated_at)
                VALUES (?, ?, ?, ?, 'queued', 'queued', 0.0, NULL, NULL, NULL, ?, ?)
                """,
                (job_id, user_id, tier, source, now, now),
            )
            conn.commit()
        finally:
            conn.close()

        with self._lock:
            self._cancel_events[job_id] = threading.Event()
            self._active_procs[job_id] = set()
            self._partial_clips[job_id] = []

        payload = {
            "job_id": job_id,
            "user_id": user_id,
            "tier": tier,
            "source": source,
            "mode": mode,
            "max_clips": max_clips,
            "overrides": overrides,
            "export_kits": export_kits,
            "fresh": fresh,
        }
        self._executor.submit(self._run_job, job_id, payload)
        return {
            "ok": True,
            "job_id": job_id,
            "status": "queued",
            "stage": "queued",
            "poll_after_sec": DEFAULT_POLL_AFTER_SEC,
            "user_id": user_id,
            "tier": tier,
        }

    def _update_job(
        self,
        job_id: str,
        status: str,
        progress: float,
        result_json: str | None = None,
        error: str | None = None,
        stage: str | None = None,
        eta_sec: float | None = None,
    ) -> None:
        conn = self._connect()
        try:
            conn.execute(
                """
                UPDATE jobs
                SET status = ?, stage = ?, progress = ?, eta_sec = ?, result_json = ?, error = ?, updated_at = ?
                WHERE job_id = ?
                """,
                (status, stage or status, progress, eta_sec, result_json, error, _utc_now(), job_id),
            )
            conn.commit()
        finally:
            conn.close()

    def _run_job(self, job_id: str, payload: dict[str, Any]) -> None:
        if self.is_cancelled(job_id):
            self._finalize_cancelled(job_id)
            return

        self._update_job(job_id, "running", 0.05, stage="starting")
        try:
            result = self._processor(payload)
            if self.is_cancelled(job_id) or (isinstance(result, dict) and result.get("status") == "cancelled"):
                self._finalize_cancelled(job_id, result if isinstance(result, dict) else None)
            elif isinstance(result, dict) and "error" in result and not result.get("ok"):
                self._update_job(
                    job_id,
                    "failed",
                    1.0,
                    result_json=json.dumps(result) if result.get("clips") else None,
                    error=str(result["error"]),
                    stage="failed",
                    eta_sec=0.0,
                )
            elif isinstance(result, dict) and result.get("status") == "partial":
                errs = result.get("errors") or []
                err_summary = f"{len(errs)} clip(s) failed" if errs else "Partial completion"
                self._update_job(
                    job_id,
                    "partial",
                    1.0,
                    result_json=json.dumps(result),
                    error=err_summary,
                    stage="partial",
                    eta_sec=0.0,
                )
            else:
                self._update_job(
                    job_id,
                    "completed",
                    1.0,
                    result_json=json.dumps(result),
                    stage="completed",
                    eta_sec=0.0,
                )
        except PipelineCancelledError:
            self._finalize_cancelled(job_id)
        except Exception as exc:  # noqa: BLE001
            if self.is_cancelled(job_id):
                self._finalize_cancelled(job_id)
            else:
                self._update_job(job_id, "failed", 1.0, error=str(exc), stage="failed", eta_sec=0.0)
        finally:
            with self._lock:
                self._cancel_events.pop(job_id, None)
                self._active_procs.pop(job_id, None)
                self._partial_clips.pop(job_id, None)

    def _finalize_cancelled(self, job_id: str, result: dict[str, Any] | None = None) -> None:
        with self._lock:
            saved_clips = list(self._partial_clips.get(job_id, []))
        payload = result or {}
        if saved_clips and not payload.get("clips"):
            payload = {**payload, "clips": saved_clips}
        res_json = json.dumps(payload) if payload.get("clips") else None
        self._update_job(
            job_id,
            "cancelled",
            1.0,
            result_json=res_json,
            error="Cancelled by user",
            stage="cancelled",
            eta_sec=0.0,
        )

    def cancel_job(self, job_id: str, user_id: str | None = None) -> dict[str, Any]:
        """Cancel an active job, terminate child FFmpeg/yt-dlp procs, and keep any finished clips."""
        cur = self.get_status(job_id)
        if not cur.get("ok"):
            return cur
        if user_id is not None and cur.get("user_id") != user_id:
            return {"error": f"Job not found: {job_id}"}
        if cur["status"] in TERMINAL_STATUSES:
            return {
                "ok": True,
                "job_id": job_id,
                "status": cur["status"],
                "already_terminal": True,
                "result": cur.get("result"),
            }

        procs_to_kill: list[subprocess.Popen[Any]] = []
        with self._lock:
            ev = self._cancel_events.get(job_id)
            if ev is None:
                ev = threading.Event()
                self._cancel_events[job_id] = ev
            ev.set()
            procs_to_kill = list(self._active_procs.get(job_id, set()))

        for proc in procs_to_kill:
            self._terminate_proc(proc)

        self._finalize_cancelled(job_id, cur.get("result"))
        updated = self.get_status(job_id)
        return {
            "ok": True,
            "job_id": job_id,
            "status": updated.get("status", "cancelled"),
            "terminated_processes": len(procs_to_kill),
            "result": updated.get("result"),
        }

    def get_status(self, job_id: str) -> dict[str, Any]:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
        finally:
            conn.close()
        if row is None:
            return {"error": f"Job not found: {job_id}"}
        result = json.loads(row["result_json"]) if row["result_json"] else None
        status = row["status"]
        poll_after = 0 if status in TERMINAL_STATUSES else DEFAULT_POLL_AFTER_SEC
        return {
            "ok": True,
            "job_id": row["job_id"],
            "user_id": row["user_id"],
            "tier": row["tier"],
            "source": row["source"],
            "status": status,
            "stage": row["stage"] or status,
            "progress": row["progress"],
            "eta_sec": row["eta_sec"],
            "poll_after_sec": poll_after,
            "result": result,
            "error": row["error"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def list_jobs(self, user_id: str | None = None, limit: int = 20, tier: str | None = None) -> dict[str, Any]:
        lim = max(1, min(100, int(limit)))
        conn = self._connect()
        used = 0
        month = _current_month()
        try:
            if user_id:
                rows = conn.execute(
                    "SELECT job_id, user_id, tier, source, status, stage, progress, eta_sec, error, created_at, updated_at "
                    "FROM jobs WHERE user_id = ? ORDER BY created_at DESC LIMIT ?",
                    (user_id, lim),
                ).fetchall()
                u_row = conn.execute(
                    "SELECT vod_count FROM usage WHERE user_id = ? AND month = ?",
                    (user_id, month),
                ).fetchone()
                used = int(u_row["vod_count"]) if u_row else 0
            else:
                rows = conn.execute(
                    "SELECT job_id, user_id, tier, source, status, stage, progress, eta_sec, error, created_at, updated_at "
                    "FROM jobs ORDER BY created_at DESC LIMIT ?",
                    (lim,),
                ).fetchall()
        finally:
            conn.close()
        jobs = [dict(r) for r in rows]
        result: dict[str, Any] = {
            "ok": True,
            "jobs": jobs,
        }
        if user_id:
            eff_tier = tier or (jobs[0]["tier"] if jobs else "free")
            tier_cfg = self.config.tiers.get(eff_tier) or self.config.tiers.get("free")
            monthly_limit = tier_cfg.monthly_vod_limit if tier_cfg is not None else 0
            result["quota"] = {
                "tier": eff_tier,
                "month": month,
                "used": used,
                "limit": monthly_limit,
                "remaining": max(0, monthly_limit - used),
            }
        return result

    def shutdown(self, wait: bool = True) -> None:
        self._executor.shutdown(wait=wait)
