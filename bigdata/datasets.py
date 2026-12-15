"""Curated datasets the Spark pipeline produces, and the reference each one is checked against.

Only keys, tolerances and the reference source are declared. Columns are deliberately not
repeated: the reference Parquet file defines the expected schema, so this contract cannot
drift from what the existing (pre-Spark) implementation actually produces.

Reference sources:
  processed        data/processed/<run_id>/<name>.parquet       (Polars pipeline)
  postgres         SQL over the published database               (materialized views)
  artifact:themes  artifacts/themes/<active>/course_aspects.parquet  (Polars, ml/themes.py)
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CuratedDataset:
    name: str
    keys: tuple[str, ...]
    reference: str
    description: str
    abs_tol: float = 0.0
    rel_tol: float = 0.0


_ALL = [
    CuratedDataset("courses", ("slug",), "processed", "Cleaned catalogue, one row per course"),
    CuratedDataset("course_skills", ("slug", "position"), "processed", "Course skills in source order"),
    CuratedDataset("categories", ("parent_slug", "slug"), "processed", "Domains and their subdomains"),
    CuratedDataset("reviews", ("review_key",), "processed", "Cleaned reviews linked to catalogue courses"),
    # PostgreSQL rounds to 3-4 decimals; Spark must reproduce the same rounded values.
    CuratedDataset("course_review_stats", ("course_slug",), "postgres",
                   "Per-course star counts, average and star-derived sentiment shares", abs_tol=1e-9),
    # Shares are stored as float4 (real) in PostgreSQL, hence the float32-level tolerance.
    CuratedDataset("course_sentiment", ("course_slug",), "postgres",
                   "Per-course sentiment shares from the active sentiment model", abs_tol=1e-6),
    CuratedDataset("course_aspects", ("course_slug", "aspect"), "artifact:themes",
                   "Per-course aspect mentions with sentence-level sentiment shares", abs_tol=1e-9),
]

DATASETS: dict[str, CuratedDataset] = {d.name: d for d in _ALL}
