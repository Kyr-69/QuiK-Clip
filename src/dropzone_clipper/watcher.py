"""OBS Replay Buffer / local folder auto-clipper watcher."""

from __future__ import annotations

import hashlib
import json
import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .config import Config, apply_overrides
from .pipeline import log_err, run_pipeline

VIDEO_EXTS: set[str] = {".mp4", ".mkv", ".mov", ".webm", ".ts", ".flv"}
STATE_FILENAME = "watcher_state.json"
_MODE_ALIASES: dict[str, str] = {"pip": "greenscreen"}
_MAX_WATCHER_RESULTS = 200
_DEFAULT_MAX_RETRIES = 3


def watcher_state_path(work_dir: Path, folder: Path) -> Path:
    """Return a per-watched-folder hashed state path inside work_dir."""
    folder_hash = hashlib.sha1(str(folder.resolve()).encode("utf-8")).hexdigest()[:12]
    return work_dir / f"watcher_state_{folder_hash}.json"


def is_file_stable(path: Path, wait_sec: float = 1.0) -> bool:
    """Return True when file exists, is non-empty, and its size is unchanged across wait_sec."""
    try:
        if not path.is_file():
            return False
        size_before = path.stat().st_size
    except OSError:
        return False

    if size_before <= 0:
        return False
    if wait_sec <= 0:
        return True

    time.sleep(wait_sec)
    try:
        if not path.is_file():
            return False
        size_after = path.stat().st_size
    except OSError:
        return False
    return size_after == size_before and size_after > 0


def load_watcher_state(state_path: Path) -> dict[str, dict[str, int]]:
    """Load persisted seen-file fingerprints from watcher_state.json."""
    if not state_path.is_file():
        return {}
    try:
        raw = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(raw, dict):
        return {}
    cleaned: dict[str, dict[str, int]] = {}
    for key, val in raw.items():
        if isinstance(key, str) and isinstance(val, dict):
            try:
                cleaned[key] = {
                    "size": int(val["size"]),
                    "mtime_ns": int(val["mtime_ns"]),
                }
            except (KeyError, TypeError, ValueError):
                continue
    return cleaned


def save_watcher_state(state_path: Path, state: dict[str, dict[str, int]]) -> None:
    """Atomically persist seen-file fingerprints to watcher_state.json."""
    state_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = state_path.with_suffix(state_path.suffix + ".tmp")
    tmp_path.write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp_path, state_path)


def _file_fingerprint(path: Path) -> dict[str, int] | None:
    try:
        st = path.stat()
    except OSError:
        return None
    return {"size": int(st.st_size), "mtime_ns": int(st.st_mtime_ns)}


def _state_key(path: Path, folder: Path) -> str:
    try:
        return path.relative_to(folder).as_posix()
    except ValueError:
        return path.name


def _is_seen(state: dict[str, dict[str, int]], key: str, fp: dict[str, int]) -> bool:
    prev = state.get(key)
    return bool(prev and prev.get("size") == fp["size"] and prev.get("mtime_ns") == fp["mtime_ns"])


def _scan_video_files(folder: Path) -> list[Path]:
    if not folder.is_dir():
        return []
    entries: list[tuple[int, str, Path]] = []
    try:
        children = list(folder.iterdir())
    except OSError:
        return []
    for entry in children:
        name = entry.name
        if name.startswith((".", "~")):
            continue
        if entry.suffix.lower() not in VIDEO_EXTS:
            continue
        try:
            if not entry.is_file():
                continue
            mtime_ns = entry.stat().st_mtime_ns
        except OSError:
            continue
        entries.append((mtime_ns, name, entry))
    entries.sort(key=lambda item: (item[0], item[1]))
    return [item[2] for item in entries]


def _build_effective_config(
    config: Config,
    *,
    bg_preset: str | None,
    caption_preset: str | None,
    max_clips: int | None,
) -> Config:
    overrides: dict[str, Any] = {}
    if bg_preset is not None:
        clean_bg = bg_preset.strip()
        if clean_bg.lower() in ("none", "off", "false"):
            overrides["bg_music"] = {"enabled": False}
        elif clean_bg:
            overrides["bg_music"] = {"enabled": True, "preset": clean_bg}
    if caption_preset is not None and caption_preset.strip():
        overrides["captions"] = {"preset": caption_preset.strip()}
    if max_clips is not None:
        overrides.setdefault("detection", {})["max_clips"] = int(max_clips)
    return apply_overrides(config, overrides) if overrides else config


def watch_folder(
    folder: Path,
    config: Config,
    *,
    mode: str | None = None,
    clip_len: float | None = None,
    max_clips: int = 1,
    export_kits: bool = True,
    bg_preset: str | None = None,
    caption_preset: str | None = None,
    cam_box: str = "",
    no_asr: bool = False,
    poll_interval: float = 2.0,
    settle_sec: float = 1.5,
    process_existing: bool = False,
    once: bool = False,
    max_retries: int = _DEFAULT_MAX_RETRIES,
    on_clip: Callable[[dict[str, Any]], None] | None = None,
) -> list[dict[str, Any]]:
    """Watch an OBS replay/recordings folder and auto-clip newly settled video files."""
    watch_dir = Path(folder).expanduser().resolve()
    work_dir = config.resolve_path(config.paths.work_dir)
    state_path = watcher_state_path(work_dir, watch_dir)
    state = load_watcher_state(state_path)

    eff_cfg = _build_effective_config(
        config,
        bg_preset=bg_preset,
        caption_preset=caption_preset,
        max_clips=max_clips,
    )
    eff_mode: str | None = None
    if mode is not None and mode.strip():
        clean_mode = mode.strip().lower()
        eff_mode = _MODE_ALIASES.get(clean_mode, clean_mode)

    results: list[dict[str, Any]] = []
    # Non-blocking multi-poll stability tracker: key -> (size, mtime_ns, stable_since_mono)
    pending_stability: dict[str, tuple[int, int, float]] = {}
    # Transient error retry tracker: key -> {"fp": dict, "count": int, "next_retry_at": float}
    retry_state: dict[str, dict[str, Any]] = {}
    retry_limit = max(1, int(max_retries))

    if not process_existing and not once:
        seeded = 0
        for video_path in _scan_video_files(watch_dir):
            fp = _file_fingerprint(video_path)
            if fp is None:
                continue
            key = _state_key(video_path, watch_dir)
            if not _is_seen(state, key, fp):
                state[key] = fp
                seeded += 1
        if seeded:
            save_watcher_state(state_path, state)
            log_err(f"[watcher] seeded {seeded} existing file(s) in {watch_dir}")

    try:
        while True:
            scanned = _scan_video_files(watch_dir)
            present_keys = {_state_key(p, watch_dir) for p in scanned}

            # Prune state and trackers for deleted/moved files
            stale_keys = [k for k in state if k not in present_keys]
            if stale_keys:
                for k in stale_keys:
                    state.pop(k, None)
                save_watcher_state(state_path, state)
            for k in list(pending_stability):
                if k not in present_keys:
                    pending_stability.pop(k, None)
            for k in list(retry_state):
                if k not in present_keys:
                    retry_state.pop(k, None)

            now_mono = time.monotonic()
            for video_path in scanned:
                fp = _file_fingerprint(video_path)
                if fp is None or fp["size"] <= 0:
                    continue
                key = _state_key(video_path, watch_dir)
                if _is_seen(state, key, fp):
                    pending_stability.pop(key, None)
                    retry_state.pop(key, None)
                    continue

                # Respect retry backoff on transient errors for unchanged fingerprint
                prev_fail = retry_state.get(key)
                if prev_fail is not None:
                    if prev_fail.get("fp") != fp:
                        retry_state.pop(key, None)
                    elif not once and now_mono < float(prev_fail.get("next_retry_at", 0.0)):
                        continue

                if once:
                    if settle_sec > 0 and not is_file_stable(video_path, wait_sec=settle_sec):
                        continue
                else:
                    if settle_sec > 0:
                        prev_stab = pending_stability.get(key)
                        if prev_stab is None or prev_stab[0] != fp["size"] or prev_stab[1] != fp["mtime_ns"]:
                            pending_stability[key] = (fp["size"], fp["mtime_ns"], now_mono)
                            continue
                        if (now_mono - prev_stab[2]) < settle_sec:
                            continue
                    pending_stability.pop(key, None)

                final_fp = _file_fingerprint(video_path) or fp
                log_err(f"[watcher] clipping {video_path.name}")
                succeeded = False
                try:
                    raw = run_pipeline(
                        str(video_path),
                        eff_cfg,
                        mode=eff_mode,
                        cam_box=cam_box,
                        clip_len=clip_len,
                        max_clips=max_clips,
                        no_asr=no_asr,
                        export_kits=export_kits,
                    )
                    if isinstance(raw, dict):
                        entry: dict[str, Any] = {"source": str(video_path), **raw}
                        succeeded = bool(raw.get("ok"))
                    else:
                        entry = {"ok": False, "source": str(video_path), "error": str(raw)}
                except Exception as exc:  # noqa: BLE001
                    log_err(f"[watcher] failed on {video_path.name}: {exc}")
                    entry = {"ok": False, "source": str(video_path), "error": str(exc)}

                if succeeded:
                    retry_state.pop(key, None)
                    state[key] = final_fp
                    save_watcher_state(state_path, state)
                else:
                    prev_count = 0
                    cur_fail = retry_state.get(key)
                    if cur_fail is not None and cur_fail.get("fp") == final_fp:
                        prev_count = int(cur_fail.get("count", 0))
                    new_count = prev_count + 1
                    if new_count >= retry_limit:
                        log_err(f"[watcher] giving up on {video_path.name} after {new_count} failed attempt(s)")
                        retry_state.pop(key, None)
                        state[key] = final_fp
                        save_watcher_state(state_path, state)
                    else:
                        backoff = min(60.0, max(0.05, float(poll_interval)) * (2 ** (new_count - 1)))
                        retry_state[key] = {
                            "fp": final_fp,
                            "count": new_count,
                            "next_retry_at": time.monotonic() + backoff,
                        }

                results.append(entry)
                if not once and len(results) > _MAX_WATCHER_RESULTS:
                    del results[:-_MAX_WATCHER_RESULTS]
                if on_clip is not None:
                    try:
                        on_clip(entry)
                    except Exception as cb_exc:  # noqa: BLE001
                        log_err(f"[watcher] on_clip callback error: {cb_exc}")

            if once:
                break
            time.sleep(max(0.05, float(poll_interval)))
    except KeyboardInterrupt:
        log_err("[watcher] stopped by user")

    return results
