"""OBS Replay Buffer / local folder auto-clipper watcher."""

from __future__ import annotations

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
    poll_interval: float = 2.0,
    settle_sec: float = 1.5,
    process_existing: bool = False,
    once: bool = False,
    on_clip: Callable[[dict[str, Any]], None] | None = None,
) -> list[dict[str, Any]]:
    """Watch an OBS replay/recordings folder and auto-clip newly settled video files."""
    watch_dir = Path(folder).expanduser().resolve()
    work_dir = config.resolve_path(config.paths.work_dir)
    state_path = work_dir / STATE_FILENAME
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
            for video_path in _scan_video_files(watch_dir):
                fp = _file_fingerprint(video_path)
                if fp is None:
                    continue
                key = _state_key(video_path, watch_dir)
                if _is_seen(state, key, fp):
                    continue
                if not is_file_stable(video_path, wait_sec=settle_sec):
                    continue

                final_fp = _file_fingerprint(video_path) or fp
                log_err(f"[watcher] clipping {video_path.name}")
                try:
                    raw = run_pipeline(
                        str(video_path),
                        eff_cfg,
                        mode=eff_mode,
                        clip_len=clip_len,
                        max_clips=max_clips,
                        export_kits=export_kits,
                    )
                    if isinstance(raw, dict):
                        entry: dict[str, Any] = {"source": str(video_path), **raw}
                    else:
                        entry = {"ok": False, "source": str(video_path), "error": str(raw)}
                except Exception as exc:  # noqa: BLE001
                    log_err(f"[watcher] failed on {video_path.name}: {exc}")
                    entry = {"ok": False, "source": str(video_path), "error": str(exc)}

                state[key] = final_fp
                save_watcher_state(state_path, state)
                results.append(entry)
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
