"""SQLite-backed job queue with tier quota enforcement and bounded worker pool."""

from __future__ import annotations

import json
import sqlite3
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .config import Config, apply_overrides
from .pipeline import run_pipeline, validate_source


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
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    job_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    tier TEXT NOT NULL,
                    source TEXT NOT NULL,
                    status TEXT NOT NULL,
                    progress REAL NOT NULL DEFAULT 0.0,
                    result_json TEXT,
                    error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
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
            conn.commit()

    def _default_processor(self, payload: dict[str, Any]) -> dict[str, Any]:
        cfg = apply_overrides(self.config, payload.get("overrides"))
        return run_pipeline(
            source=payload["source"],
            config=cfg,
            mode=payload.get("mode", "greenscreen"),
            max_clips=payload.get("max_clips"),
            require_absolute_local=True,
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
                INSERT INTO jobs (job_id, user_id, tier, source, status, progress, result_json, error, created_at, updated_at)
                VALUES (?, ?, ?, ?, 'queued', 0.0, NULL, NULL, ?, ?)
                """,
                (job_id, user_id, tier, source, now, now),
            )
            conn.commit()
        finally:
            conn.close()

        payload = {
            "job_id": job_id,
            "user_id": user_id,
            "tier": tier,
            "source": source,
            "mode": mode,
            "max_clips": max_clips,
            "overrides": overrides,
        }
        self._executor.submit(self._run_job, job_id, payload)
        return {
            "ok": True,
            "job_id": job_id,
            "status": "queued",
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
    ) -> None:
        conn = self._connect()
        try:
            conn.execute(
                """
                UPDATE jobs
                SET status = ?, progress = ?, result_json = ?, error = ?, updated_at = ?
                WHERE job_id = ?
                """,
                (status, progress, result_json, error, _utc_now(), job_id),
            )
            conn.commit()
        finally:
            conn.close()

    def _run_job(self, job_id: str, payload: dict[str, Any]) -> None:
        self._update_job(job_id, "running", 0.1)
        try:
            result = self._processor(payload)
            if isinstance(result, dict) and "error" in result:
                self._update_job(job_id, "failed", 1.0, error=str(result["error"]))
            else:
                self._update_job(job_id, "completed", 1.0, result_json=json.dumps(result))
        except Exception as exc:  # noqa: BLE001
            self._update_job(job_id, "failed", 1.0, error=str(exc))

    def get_status(self, job_id: str) -> dict[str, Any]:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
        finally:
            conn.close()
        if row is None:
            return {"error": f"Job not found: {job_id}"}
        result = json.loads(row["result_json"]) if row["result_json"] else None
        return {
            "ok": True,
            "job_id": row["job_id"],
            "user_id": row["user_id"],
            "tier": row["tier"],
            "source": row["source"],
            "status": row["status"],
            "progress": row["progress"],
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
                    "SELECT job_id, user_id, tier, source, status, progress, error, created_at, updated_at "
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
                    "SELECT job_id, user_id, tier, source, status, progress, error, created_at, updated_at "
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
