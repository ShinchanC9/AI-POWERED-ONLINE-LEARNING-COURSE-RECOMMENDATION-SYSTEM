"""Raw data contracts: what each raw file must look like before it is cleaned.

Derived from the profiling evidence in docs/DATA_PROFILE.md. Raw files are read
with every column as text so that no value is silently coerced.
"""
from __future__ import annotations

from pathlib import Path

import polars as pl

from . import quality as q

COURSE_COLUMNS = ["Course Name", "University", "Difficulty Level", "Course Rating",
                  "Course URL", "Course Description", "Skills"]
KNOWN_DIFFICULTIES = ["Beginner", "Intermediate", "Advanced", "Conversant", "Not Calibrated"]
COURSE_URL_RE = r"^https://www\.coursera\.org/learn/[A-Za-z0-9\-_.~%]+/?$"

REVIEW_COLUMNS = ["CourseId", "Review", "Label"]
SLUG_RE = r"^[A-Za-z0-9\-_.~%]+$"


def read_raw_csv(path: Path) -> pl.DataFrame:
    """Read a raw CSV strictly: UTF-8 only, all columns as strings, ragged rows rejected."""
    return pl.read_csv(path, infer_schema=False, encoding="utf8", truncate_ragged_lines=False)


def validate_courses_raw(df: pl.DataFrame, min_rows: int = 100) -> list[q.QualityResult]:
    s, d = "raw_validation", "courses"
    res = [q.required_columns(df, COURSE_COLUMNS, stage=s, dataset=d)]
    if not res[0].passed:
        return res
    rating_ok = (pl.col("Course Rating").str.strip_chars().cast(pl.Float64, strict=False).is_not_null()
                 | (pl.col("Course Rating").str.strip_chars() == "Not Calibrated"))
    res += [
        q.min_rows(df, min_rows, stage=s, dataset=d),
        *[q.null_share(df, c, 0.0, stage=s, dataset=d, severity="warning") for c in COURSE_COLUMNS],
        q.share_matching(df, "Course URL", pl.col("Course URL").str.contains(COURSE_URL_RE), 0.99,
                         check="url_format", stage=s, dataset=d),
        q.share_matching(df, "Course Rating", rating_ok, 1.0, check="rating_parseable", stage=s, dataset=d),
        q.share_matching(df, "Difficulty Level", pl.col("Difficulty Level").is_in(KNOWN_DIFFICULTIES), 1.0,
                         check="difficulty_known", stage=s, dataset=d, severity="warning"),
    ]
    return res


def validate_reviews_raw(df: pl.DataFrame, min_rows: int = 1000) -> list[q.QualityResult]:
    s, d = "raw_validation", "reviews"
    res = [q.required_columns(df, REVIEW_COLUMNS, stage=s, dataset=d)]
    if not res[0].passed:
        return res
    res += [
        q.min_rows(df, min_rows, stage=s, dataset=d),
        *[q.null_share(df, c, 0.0, stage=s, dataset=d) for c in REVIEW_COLUMNS],
        q.share_matching(df, "Label", pl.col("Label").str.strip_chars().is_in(["1", "2", "3", "4", "5"]), 1.0,
                         check="label_in_1_5", stage=s, dataset=d),
        q.share_matching(df, "CourseId", pl.col("CourseId").str.contains(SLUG_RE), 0.99,
                         check="course_id_format", stage=s, dataset=d),
    ]
    return res
