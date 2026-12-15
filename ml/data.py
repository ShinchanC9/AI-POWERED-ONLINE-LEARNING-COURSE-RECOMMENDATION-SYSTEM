"""Access to versioned processed data for training and evaluation."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import polars as pl

from pipeline.settings import get_settings
from pipeline.storage import latest_version, read_layer


@dataclass
class DataVersion:
    run_id: str
    path: Path
    tables: dict[str, pl.DataFrame]
    manifest: dict


def load_processed(run_id: str | None = None, processed_dir: Path | None = None) -> DataVersion:
    root = processed_dir or get_settings().processed_dir
    path = (root / run_id) if run_id else latest_version(root)
    if path is None or not path.exists():
        raise FileNotFoundError(f"no processed data version found in {root}; run `python -m pipeline.run` first")
    tables, manifest = read_layer(path)  # verifies checksums
    return DataVersion(path.name, path, tables, manifest)
