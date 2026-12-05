"""SQLite-backed job queue with progress/ETA, restart recovery, and cancellation."""

from __future__ import annotations

import json
import os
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


def _is_pid_alive(pid: int | None) -> bool:
    if pid is None or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _artifact_stem(name: str) -> str:
    lower = name.lower()
    for suffix in (
        ".meta.json",
        ".cover.jpg",
        ".post.txt",
        ".kit.zip",
        ".fcpxml",
        ".edl",
        ".mp4",
        ".json",
        ".jpg",
        ".zip",
        ".txt",
    ):
        if lower.endswith(suffix):
            return name[: -len(suffix)]
    return Path(name).stem


class JobQueue:
    """SQLite job queue with bounded worker pool."""

    def __init__(
        self,
        config: Config,
        processor: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
        *,
        recover_orphans: bool = True,
    ) -> None:
        self.config = config
        self.db_path: Path = config.resolve_path(config.queue.db_path)
        self._max_workers = max(1, min(2, int(config.queue.max_workers)))
        self._processor = processor or self._default_processor
        self._recover_orphans = bool(recover_orphans)
        self._executor = ThreadPoolExecutor(max_workers=self._max_workers, thread_name_prefix="dz-worker")
        self._lock = threading.Lock()
        self._cancel_events: dict[str, threading.Event] = {}
        self._active_procs: dict[str, set[subprocess.Popen[Any]]] = {}
        self._partial_clips: dict[str, list[dict[str, Any]]] = {}
        self._has_legacy_tier_col = False
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=30000;")
        return conn

    def _init_db(self) -> None:
        conn = self._connect()
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    job_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    source TEXT NOT NULL,
                    status TEXT NOT NULL,
                    stage TEXT NOT NULL DEFAULT 'queued',
                    progress REAL NOT NULL DEFAULT 0.0,
                    eta_sec REAL,
                    params_json TEXT,
                    owner_pid INTEGER,
                    result_json TEXT,
                    error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            # Safe schema migration for existing DBs created before newer columns existed.
            cols = {row["name"] for row in conn.execute("PRAGMA table_info(jobs)").fetchall()}
            self._has_legacy_tier_col = "tier" in cols
            if "stage" not in cols:
                conn.execute("ALTER TABLE jobs ADD COLUMN stage TEXT NOT NULL DEFAULT 'queued'")
            if "eta_sec" not in cols:
                conn.execute("ALTER TABLE jobs ADD COLUMN eta_sec REAL")
            if "params_json" not in cols:
                conn.execute("ALTER TABLE jobs ADD COLUMN params_json TEXT")
            if "owner_pid" not in cols:
                conn.execute("ALTER TABLE jobs ADD COLUMN owner_pid INTEGER")

            # Recover orphaned in-flight rows from dead/crashed server processes when enabled.
            if self._recover_orphans:
                rows = conn.execute(
                    "SELECT job_id, owner_pid FROM jobs WHERE status IN ('queued', 'running')"
                ).fetchall()
                stale_ids = [
                    r["job_id"]
                    for r in rows
                    if r["owner_pid"] is None or not _is_pid_alive(int(r["owner_pid"]))
                ]
                if stale_ids:
                    now = _utc_now()
                    placeholders = ",".join("?" for _ in stale_ids)
                    conn.execute(
                        f"""
                        UPDATE jobs
                        SET status = 'interrupted',
                            stage = 'interrupted',
                            error = COALESCE(error, 'Interrupted by server restart'),
                            eta_sec = NULL,
                            updated_at = ?
                        WHERE job_id IN ({placeholders})
                          AND status IN ('queued', 'running')
                        """,
                        (now, *stale_ids),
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
                try:
                    proc.wait(timeout=3.0)
                except subprocess.TimeoutExpired:
                    pass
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
        mode: str = "greenscreen",
        max_clips: int | None = None,
        overrides: dict[str, Any] | None = None,
        require_absolute_local: bool = True,
        export_kits: bool = False,
        fresh: bool = False,
    ) -> dict[str, Any]:
        ok, err = validate_source(source, require_absolute_local=require_absolute_local)
        if not ok:
            return {"error": err}

        job_id = uuid.uuid4().hex[:12]
        now = _utc_now()
        owner_pid = os.getpid()
        params_json = json.dumps(
            {
                "mode": mode,
                "max_clips": max_clips,
                "overrides": overrides,
                "export_kits": export_kits,
                "fresh": fresh,
            }
        )

        conn = self._connect()
        try:
            if self._has_legacy_tier_col:
                conn.execute(
                    """
                    INSERT INTO jobs (job_id, user_id, tier, source, status, stage, progress, eta_sec, params_json, owner_pid, result_json, error, created_at, updated_at)
                    VALUES (?, ?, '', ?, 'queued', 'queued', 0.0, NULL, ?, ?, NULL, NULL, ?, ?)
                    """,
                    (job_id, user_id, source, params_json, owner_pid, now, now),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO jobs (job_id, user_id, source, status, stage, progress, eta_sec, params_json, owner_pid, result_json, error, created_at, updated_at)
                    VALUES (?, ?, ?, 'queued', 'queued', 0.0, NULL, ?, ?, NULL, NULL, ?, ?)
                    """,
                    (job_id, user_id, source, params_json, owner_pid, now, now),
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
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    UPDATE jobs
                    SET status = ?, stage = ?, progress = ?, eta_sec = ?, result_json = ?, error = ?, updated_at = ?
                    WHERE job_id = ?
                      AND status NOT IN ('cancelled', 'completed', 'failed', 'partial', 'interrupted')
                    """,
                    (status, stage or status, progress, eta_sec, result_json, error, _utc_now(), job_id),
                )
                conn.commit()
            finally:
                conn.close()

    def update_result_json(self, job_id: str, result: dict[str, Any]) -> None:
        """Persist enriched result_json (e.g. on-demand Publish Kits) without altering job status."""
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    "UPDATE jobs SET result_json = ?, updated_at = ? WHERE job_id = ?",
                    (json.dumps(result), _utc_now(), job_id),
                )
                conn.commit()
            finally:
                conn.close()

    def find_artifact_owners(self, filename: str) -> set[str]:
        """Return user_ids whose jobs produced filename or a sibling artifact with the same clip stem."""
        target_name = Path(filename).name
        target_stem = _artifact_stem(target_name)
        owners: set[str] = set()
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT user_id, result_json FROM jobs WHERE result_json IS NOT NULL"
            ).fetchall()
        finally:
            conn.close()
        artifact_keys = ("clip", "mp4", "meta", "cover", "kit_path", "edl", "edl_path", "fcpxml", "fcpxml_path", "post_file")
        for row in rows:
            try:
                res = json.loads(row["result_json"])
            except (TypeError, ValueError):
                continue
            if not isinstance(res, dict):
                continue
            clips = res.get("clips")
            items: list[dict[str, Any]] = [res]
            if isinstance(clips, list):
                items.extend(c for c in clips if isinstance(c, dict))
            for item in items:
                for key in artifact_keys:
                    val = item.get(key)
                    if not isinstance(val, str) or not val:
                        continue
                    art_name = Path(val).name
                    if art_name == target_name or _artifact_stem(art_name) == target_stem:
                        owners.add(str(row["user_id"]))
                        break
        return owners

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

    def list_jobs(self, user_id: str | None = None, limit: int = 20) -> dict[str, Any]:
        lim = max(1, min(100, int(limit)))
        conn = self._connect()
        try:
            if user_id:
                rows = conn.execute(
                    "SELECT job_id, user_id, source, status, stage, progress, eta_sec, error, created_at, updated_at "
                    "FROM jobs WHERE user_id = ? ORDER BY created_at DESC LIMIT ?",
                    (user_id, lim),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT job_id, user_id, source, status, stage, progress, eta_sec, error, created_at, updated_at "
                    "FROM jobs ORDER BY created_at DESC LIMIT ?",
                    (lim,),
                ).fetchall()
        finally:
            conn.close()
        return {
            "ok": True,
            "jobs": [dict(r) for r in rows],
        }

    def shutdown(self, wait: bool = True) -> None:
        if not wait:
            with self._lock:
                for ev in self._cancel_events.values():
                    ev.set()
                procs = [p for ps in self._active_procs.values() for p in ps]
            for proc in procs:
                self._terminate_proc(proc)
            self._executor.shutdown(wait=False)
            return
        self._executor.shutdown(wait=True)
        with self._lock:
            procs = [p for ps in self._active_procs.values() for p in ps]
        for proc in procs:
            self._terminate_proc(proc)
