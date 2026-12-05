"""Step-artifact resume stamps and cache invalidation (pipeline_stamp.json)."""

from __future__ import annotations

import glob
import hashlib
import json
import os
from pathlib import Path
from typing import Any

STAMP_SUFFIX = ".pipeline_stamp.json"


def source_fingerprint(source: str, local_path: Path | None = None) -> dict[str, Any]:
    """Compute a lightweight fingerprint for a local video file or remote URL."""
    if local_path is not None and local_path.exists():
        st = local_path.stat()
        return {
            "kind": "file",
            "path": str(local_path.resolve()),
            "size": st.st_size,
            "mtime_ns": st.st_mtime_ns,
        }
    return {"kind": "url", "source": source.strip()}


def stage_hash(payload: dict[str, Any]) -> str:
    """Deterministic short SHA-256 hash over JSON-serializable stage config."""
    raw = json.dumps(payload, sort_keys=True, default=str, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def stamp_path(work_dir: Path, slug: str) -> Path:
    return work_dir / f"{slug}{STAMP_SUFFIX}"


def load_stamp(work_dir: Path, slug: str) -> dict[str, Any]:
    p = stamp_path(work_dir, slug)
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_stamp(work_dir: Path, slug: str, data: dict[str, Any]) -> Path:
    work_dir.mkdir(parents=True, exist_ok=True)
    p = stamp_path(work_dir, slug)
    tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, p)
    return p


def stamp_matches(stamp: dict[str, Any], stage: str, expected_hash: str) -> bool:
    stages = stamp.get("stages")
    if not isinstance(stages, dict):
        return False
    entry = stages.get(stage)
    if not isinstance(entry, dict):
        return False
    return entry.get("hash") == expected_hash


def record_stage(
    work_dir: Path,
    slug: str,
    stage: str,
    stage_digest: str,
    artifact: str | Path | None = None,
    fingerprint: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Record or update a completed stage stamp on disk."""
    stamp = load_stamp(work_dir, slug)
    if fingerprint is not None:
        stamp["source"] = fingerprint
    stages = stamp.setdefault("stages", {})
    if not isinstance(stages, dict):
        stages = {}
        stamp["stages"] = stages
    entry: dict[str, Any] = {"hash": stage_digest}
    if artifact is not None:
        entry["artifact"] = str(artifact)
    stages[stage] = entry
    save_stamp(work_dir, slug, stamp)
    return stamp


def clear_pipeline_cache(work_dir: Path, slug: str) -> int:
    """Remove pipeline stamp and cached signal/audio artifacts for a source slug."""
    if not work_dir.is_dir():
        return 0
    escaped = glob.escape(slug)
    removed = 0
    patterns = [
        f"{escaped}{STAMP_SUFFIX}",
        f"{escaped}_*_signals.json",
        f"{escaped}.wav",
        f"{escaped}_16k.wav",
    ]
    for pattern in patterns:
        for path in work_dir.glob(pattern):
            try:
                if path.is_file():
                    path.unlink()
                    removed += 1
            except OSError:
                continue
    return removed
