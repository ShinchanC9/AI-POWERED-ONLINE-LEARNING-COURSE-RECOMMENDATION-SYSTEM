"""Versioned model artifacts: artifacts/<component>/<version>/ with metadata.json.

Metadata records the data version, parameters, metrics and environment so that
every number in the evaluation report can be traced to a model and a dataset.
"""
from __future__ import annotations

import json
import platform
import shutil
from datetime import UTC, datetime
from pathlib import Path

from pipeline.settings import PROJECT_ROOT

ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"


def new_version(data_run_id: str, name: str) -> str:
    return f"{name}-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}-d{data_run_id[:15]}"


def artifact_dir(component: str, version: str, root: Path = ARTIFACTS_DIR) -> Path:
    return root / component / version


def save_metadata(path: Path, **meta) -> Path:
    import importlib.metadata as im

    libs = {}
    for lib in ("scikit-learn", "torch", "transformers", "sentence-transformers", "polars", "numpy"):
        try:
            libs[lib] = im.version(lib)
        except im.PackageNotFoundError:
            pass
    meta.setdefault("created_at", datetime.now(UTC).isoformat(timespec="seconds"))
    meta["environment"] = {"python": platform.python_version(), "libraries": libs}
    path.mkdir(parents=True, exist_ok=True)
    (path / "metadata.json").write_text(json.dumps(meta, indent=2, default=str), encoding="utf-8")
    return path


def load_metadata(path: Path) -> dict:
    return json.loads((path / "metadata.json").read_text(encoding="utf-8"))


def latest(component: str, prefix: str = "", root: Path = ARTIFACTS_DIR) -> Path | None:
    base = root / component
    if not base.exists():
        return None
    dirs = sorted((p for p in base.iterdir() if p.is_dir() and p.name.startswith(prefix)
                   and (p / "metadata.json").exists()), key=lambda p: p.stat().st_mtime)
    return dirs[-1] if dirs else None


def set_active(component: str, version: str, root: Path = ARTIFACTS_DIR) -> None:
    """Record which artifact version inference should use (artifacts/<component>/ACTIVE)."""
    if not (root / component / version / "metadata.json").exists():
        raise FileNotFoundError(f"{component}/{version} has no metadata.json")
    (root / component / "ACTIVE").write_text(version, encoding="utf-8")


def active(component: str, root: Path = ARTIFACTS_DIR) -> Path | None:
    marker = root / component / "ACTIVE"
    if not marker.exists():
        return None
    path = root / component / marker.read_text(encoding="utf-8").strip()
    return path if path.exists() else None


def remove(component: str, version: str, root: Path = ARTIFACTS_DIR) -> None:
    shutil.rmtree(root / component / version, ignore_errors=True)
