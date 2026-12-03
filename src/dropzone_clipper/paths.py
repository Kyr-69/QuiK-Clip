"""Relocatable filesystem, cache, model, and bundled asset path resolution.

Supports both in-repo checkouts (editable/local dev) and installed wheels
(`pip install quik-clip-mcp` / `uvx quik-clip-mcp`) without relying on
repo-relative `Path(__file__).parents[2]` layouts.
"""

from __future__ import annotations

import importlib.metadata
import importlib.resources
import os
import shutil
import sys
from pathlib import Path

PACKAGE_DIST_NAME = "quik-clip-mcp"
LEGACY_DIST_NAME = "dropzone-clipper"
FALLBACK_VERSION = "0.2.0"


def get_version() -> str:
    """Return installed package version, falling back to legacy dist name or constant."""
    for dist in (PACKAGE_DIST_NAME, LEGACY_DIST_NAME):
        try:
            return importlib.metadata.version(dist)
        except importlib.metadata.PackageNotFoundError:
            continue
    return FALLBACK_VERSION


def _repo_root_candidate() -> Path:
    return Path(__file__).resolve().parents[2]


def is_repo_checkout() -> bool:
    """Return True when running from a source checkout rather than an installed wheel."""
    cand = _repo_root_candidate()
    return (cand / "pyproject.toml").is_file() and (cand / "config.example.json").is_file()


def get_install_mode() -> str:
    """Return 'repo' for source checkouts without home override, else 'package'."""
    if os.environ.get("QUIK_CLIP_HOME") or os.environ.get("DROPZONE_HOME"):
        return "package"
    return "repo" if is_repo_checkout() else "package"


def _os_user_data_dir() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "quik-clip"
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        return base / "quik-clip"
    xdg = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg).expanduser() if xdg else (Path.home() / ".local" / "share")
    return base / "quik-clip"


def _os_user_cache_dir() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "quik-clip"
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        return base / "quik-clip" / "cache"
    xdg = os.environ.get("XDG_CACHE_HOME")
    base = Path(xdg).expanduser() if xdg else (Path.home() / ".cache")
    return base / "quik-clip"


def get_data_root() -> Path:
    """Resolve writable root directory for config.json, work/, output/, and SQLite jobs DB."""
    override = (os.environ.get("QUIK_CLIP_HOME") or os.environ.get("DROPZONE_HOME") or "").strip()
    if override:
        return Path(override).expanduser().resolve()
    if is_repo_checkout():
        return _repo_root_candidate().resolve()
    return _os_user_data_dir().resolve()


def get_cache_root() -> Path:
    """Resolve persistent cache directory for auto-downloaded models and extracted resources."""
    override = (os.environ.get("QUIK_CLIP_CACHE") or "").strip()
    if override:
        return Path(override).expanduser().resolve()
    return _os_user_cache_dir().resolve()


def resolve_fonts_dir(root_dir: Path | None = None) -> Path | None:
    """Resolve font directory for libass: repo assets/fonts first, then bundled package data."""
    candidates: list[Path] = []
    if root_dir is not None:
        candidates.append(root_dir / "assets" / "fonts")
    if is_repo_checkout():
        candidates.append(_repo_root_candidate() / "assets" / "fonts")
    for cand in candidates:
        if cand.is_dir() and any(cand.glob("*.ttf")):
            return cand.resolve()

    try:
        pkg_fonts = importlib.resources.files("dropzone_clipper").joinpath("data", "fonts")
        if pkg_fonts.is_dir():
            fs_path = Path(str(pkg_fonts))
            if fs_path.is_dir():
                return fs_path.resolve()
            # Materialize into cache dir if running from a zip/non-filesystem loader.
            cache_fonts = get_cache_root() / "fonts"
            cache_fonts.mkdir(parents=True, exist_ok=True)
            for item in pkg_fonts.iterdir():
                if item.is_file():
                    dest = cache_fonts / item.name
                    if not dest.exists():
                        dest.write_bytes(item.read_bytes())
            return cache_fonts.resolve()
    except Exception:  # noqa: BLE001
        return None
    return None


def resolve_catalog_path(track_dir: Path) -> Path | None:
    """Resolve DMCA-safe music CATALOG.json from track_dir or bundled package data."""
    local = track_dir / "CATALOG.json"
    if local.is_file():
        return local.resolve()
    if is_repo_checkout():
        repo_cat = _repo_root_candidate() / "assets" / "music" / "CATALOG.json"
        if repo_cat.is_file():
            return repo_cat.resolve()
    try:
        pkg_cat = importlib.resources.files("dropzone_clipper").joinpath("data", "music", "CATALOG.json")
        if pkg_cat.is_file():
            fs_path = Path(str(pkg_cat))
            if fs_path.is_file():
                return fs_path.resolve()
            cache_cat = get_cache_root() / "CATALOG.json"
            cache_cat.parent.mkdir(parents=True, exist_ok=True)
            if not cache_cat.exists():
                cache_cat.write_bytes(pkg_cat.read_bytes())
            return cache_cat.resolve()
    except Exception:  # noqa: BLE001
        return None
    return None


def resolve_model_path(raw: str | Path, root_dir: Path) -> Path:
    """Resolve YOLO model weights: explicit/repo path if present, else persistent user cache."""
    p = Path(raw).expanduser()
    if p.is_absolute():
        return p
    local = (root_dir / p).resolve()
    if local.is_file():
        return local
    if is_repo_checkout():
        repo_model = (_repo_root_candidate() / p).resolve()
        if repo_model.is_file():
            return repo_model
    cache_models = get_cache_root() / "models"
    cache_models.mkdir(parents=True, exist_ok=True)
    return (cache_models / p.name).resolve()


def resolve_hyperframes_bin(root_dir: Path) -> tuple[Path | None, Path | None]:
    """Locate HyperFrames CLI binary + project dir if available, else (None, None)."""
    bin_names = ("hyperframes.cmd", "hyperframes") if os.name == "nt" else ("hyperframes",)
    proj_candidates = [root_dir / "hyperframes"]
    if is_repo_checkout():
        repo_hf = _repo_root_candidate() / "hyperframes"
        if repo_hf not in proj_candidates:
            proj_candidates.append(repo_hf)

    for proj in proj_candidates:
        for bname in bin_names:
            local_bin = proj / "node_modules" / ".bin" / bname
            if local_bin.is_file():
                return local_bin.resolve(), proj.resolve()

    global_bin = shutil.which("hyperframes")
    if global_bin:
        for proj in proj_candidates:
            if proj.is_dir():
                return Path(global_bin).resolve(), proj.resolve()
        return Path(global_bin).resolve(), None

    return None, None
