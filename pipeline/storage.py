"""Versioned Parquet layers.

data/clean/<run_id>/      per-source cleaned tables
data/processed/<run_id>/  integrated, load-ready tables
Each directory carries a manifest.json (row counts, checksums, inputs,
transformations) and is never modified after it is written.
"""
from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

import polars as pl

from .raw import sha256_file


def write_layer(root: Path, run_id: str, tables: dict[str, pl.DataFrame], *, layer: str,
                inputs: dict, transformations: list[str], code_version: str,
                extra_files: dict[str, pl.DataFrame] | None = None, stats: dict | None = None) -> Path:
    final = root / run_id
    if final.exists():
        raise FileExistsError(f"{layer} version {run_id} already exists; versions are immutable")
    staging = root / f".staging-{run_id}"
    staging.mkdir(parents=True)
    try:
        files = {}
        for name, df in tables.items():
            path = staging / f"{name}.parquet"
            df.write_parquet(path, compression="zstd", statistics=True)
            files[name] = {"file": path.name, "rows": df.height, "columns": df.columns,
                           "sha256": sha256_file(path)}
        for name, df in (extra_files or {}).items():
            path = staging / f"{name}.csv"
            df.write_csv(path)
            files[name] = {"file": path.name, "rows": df.height, "sha256": sha256_file(path)}
        manifest = {
            "layer": layer, "version": run_id, "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "code_version": code_version, "inputs": inputs, "tables": files,
            "transformations": transformations, "stats": stats or {},
        }
        (staging / "manifest.json").write_text(json.dumps(manifest, indent=2, default=str), encoding="utf-8")
        staging.rename(final)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return final


def read_layer(path: Path) -> tuple[dict[str, pl.DataFrame], dict]:
    manifest = json.loads((path / "manifest.json").read_text(encoding="utf-8"))
    tables = {}
    for name, meta in manifest["tables"].items():
        if meta["file"].endswith(".parquet"):
            f = path / meta["file"]
            if sha256_file(f) != meta["sha256"]:
                raise ValueError(f"checksum mismatch for {f}; processed data was modified")
            tables[name] = pl.read_parquet(f)
    return tables, manifest


def latest_version(root: Path) -> Path | None:
    versions = sorted(p for p in root.glob("*") if p.is_dir() and not p.name.startswith(".")
                      and (p / "manifest.json").exists())
    return versions[-1] if versions else None
