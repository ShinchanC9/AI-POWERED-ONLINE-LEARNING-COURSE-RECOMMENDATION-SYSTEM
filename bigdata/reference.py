"""Reference datasets for Spark parity, taken from the current (pre-Spark) implementation.

Processed tables and aspect statistics are read in place from the files the existing pipeline
wrote, so no duplicate copies are made. Values that exist only inside PostgreSQL (materialized
views) are exported once per published run to artifacts/bigdata/reference/<run_id>/.

    python -m bigdata.reference            # export references for the latest published run
"""
from __future__ import annotations

import hashlib
import json
import logging
import sys
from datetime import UTC, datetime
from pathlib import Path

import polars as pl
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from bigdata.datasets import DATASETS
from bigdata.settings import BigDataSettings, get_settings
from ml import artifacts

log = logging.getLogger("bigdata.reference")

# Explicit casts and schemas: the reference types must not depend on driver inference.
POSTGRES_REFERENCES: dict[str, tuple[str, dict[str, pl.DataType]]] = {
    "course_review_stats": ("""
        SELECT c.slug AS course_slug, s.n_reviews::bigint AS n_reviews, s.avg_stars::float8 AS avg_stars,
               s.n_5::bigint AS n_5, s.n_4::bigint AS n_4, s.n_3::bigint AS n_3, s.n_2::bigint AS n_2,
               s.n_1::bigint AS n_1, s.share_positive::float8 AS share_positive,
               s.share_negative::float8 AS share_negative, s.n_english::bigint AS n_english
        FROM course_review_stats s JOIN courses c ON c.id = s.course_id ORDER BY c.slug""",
        {"course_slug": pl.String, "n_reviews": pl.Int64, "avg_stars": pl.Float64, "n_5": pl.Int64,
         "n_4": pl.Int64, "n_3": pl.Int64, "n_2": pl.Int64, "n_1": pl.Int64, "share_positive": pl.Float64,
         "share_negative": pl.Float64, "n_english": pl.Int64}),
    "course_sentiment": ("""
        SELECT c.slug AS course_slug, s.model_version, s.n_reviews::bigint AS n_reviews,
               s.share_positive::float8 AS share_positive, s.share_neutral::float8 AS share_neutral,
               s.share_negative::float8 AS share_negative
        FROM course_sentiment s JOIN courses c ON c.id = s.course_id ORDER BY c.slug""",
        {"course_slug": pl.String, "model_version": pl.String, "n_reviews": pl.Int64,
         "share_positive": pl.Float64, "share_neutral": pl.Float64, "share_negative": pl.Float64}),
}


def published_run_id(engine: Engine) -> str:
    with engine.connect() as conn:
        run = conn.execute(text("SELECT run_id FROM pipeline_runs WHERE published "
                                "ORDER BY finished_at DESC LIMIT 1")).scalar()
    if run is None:
        raise RuntimeError("no published pipeline run in the database")
    return run


def export_postgres(engine: Engine, out_dir: Path) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    written = {}
    with engine.connect() as conn:
        for name, (sql, schema) in POSTGRES_REFERENCES.items():
            rows = conn.execute(text(sql)).all()
            path = out_dir / f"{name}.parquet"
            pl.DataFrame([tuple(r) for r in rows], schema=schema, orient="row").write_parquet(path)
            written[name] = path
    return written


def reference_path(name: str, run_id: str, s: BigDataSettings) -> Path:
    kind = DATASETS[name].reference
    if kind == "processed":
        return s.processed_dir / run_id / f"{name}.parquet"
    if kind == "postgres":
        return s.bigdata_artifacts / "reference" / run_id / f"{name}.parquet"
    if kind == "artifact:themes":
        active = artifacts.active("themes")
        if active is None:
            raise RuntimeError("no active themes artifact")
        return active / "course_aspects.parquet"
    raise ValueError(f"unknown reference kind {kind!r}")


def load_reference(name: str, run_id: str, s: BigDataSettings | None = None) -> pl.DataFrame:
    return pl.read_parquet(reference_path(name, run_id, s or get_settings()))


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def export(s: BigDataSettings | None = None) -> Path:
    s = s or get_settings()
    engine = create_engine(s.database_url.get_secret_value())
    try:
        run_id = published_run_id(engine)
        out = s.bigdata_artifacts / "reference" / run_id
        export_postgres(engine, out)
    finally:
        engine.dispose()
    datasets = {}
    for name in DATASETS:
        path = reference_path(name, run_id, s)
        datasets[name] = {"source": DATASETS[name].reference, "path": str(path),
                          "rows": pl.scan_parquet(path).select(pl.len()).collect().item(),
                          "sha256": _sha256(path)}
    (out / "manifest.json").write_text(json.dumps(
        {"run_id": run_id, "exported_at": datetime.now(UTC).isoformat(timespec="seconds"),
         "datasets": datasets}, indent=2), encoding="utf-8")
    return out


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    out = export()
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    for name, d in manifest["datasets"].items():
        log.info("%-20s %8d rows  %s", name, d["rows"], d["source"])
    log.info("references for run %s in %s", manifest["run_id"], out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
