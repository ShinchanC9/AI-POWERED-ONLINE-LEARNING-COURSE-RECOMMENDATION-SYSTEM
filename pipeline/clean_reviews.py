"""Clean course reviews (reviews_by_course.csv)."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

import polars as pl

from . import quality as q
from .language import detect_languages
from .text import normalize

SHORT_REVIEW_MAX_CHARS = 3
# Star label -> sentiment class, following the dataset author's own labelling
# (5 very positive, 4 positive, 3 neutral, 2 negative, 1 very negative).
STAR_SENTIMENT = {1: "negative", 2: "negative", 3: "neutral", 4: "positive", 5: "positive"}


def review_key(course_id: str, text: str, label: int) -> str:
    """Stable content-addressed id for a review (the source provides none)."""
    return hashlib.sha1(f"{course_id}\x1f{text}\x1f{label}".encode("utf-8")).hexdigest()


@dataclass
class CleanReviews:
    reviews: pl.DataFrame
    stats: dict = field(default_factory=dict)
    quality: list[q.QualityResult] = field(default_factory=list)


def clean_reviews(raw: pl.DataFrame, *, detect_language: bool = True) -> CleanReviews:
    stats: dict = {"rows_in": raw.height}
    df = raw.select(
        course_id=normalize(pl.col("CourseId")).str.to_lowercase(),
        text=normalize(pl.col("Review")),
        rating=pl.col("Label").str.strip_chars().cast(pl.Int16, strict=False),
    )

    before = df.height
    df = df.filter(pl.col("text").is_not_null() & (pl.col("text") != "")
                   & pl.col("rating").is_between(1, 5) & pl.col("course_id").is_not_null())
    stats["invalid_rows_removed"] = before - df.height

    before = df.height
    df = df.unique(maintain_order=True)
    stats["exact_duplicates_removed"] = before - df.height

    df = df.with_columns(
        n_labels=pl.col("rating").n_unique().over("course_id", "text"),
        char_len=pl.col("text").str.len_chars().cast(pl.Int32),
    ).with_columns(
        is_label_conflict=pl.col("n_labels") > 1,
        is_short=pl.col("char_len") <= SHORT_REVIEW_MAX_CHARS,
        has_markup=pl.col("text").str.contains(r"<[A-Za-z/][^>]*>"),
        star_sentiment=pl.col("rating").replace_strict(STAR_SENTIMENT, return_dtype=pl.String),
    ).drop("n_labels")
    stats["label_conflict_rows"] = int(df["is_label_conflict"].sum())
    stats["short_reviews"] = int(df["is_short"].sum())
    stats["markup_reviews"] = int(df["has_markup"].sum())

    keys = [review_key(c, t, r) for c, t, r in df.select("course_id", "text", "rating").iter_rows()]
    df = df.with_columns(review_key=pl.Series(keys, dtype=pl.String))

    if detect_language:
        df = df.with_columns(language=pl.Series(detect_languages(df["text"].to_list()), dtype=pl.String))
        stats["language_counts"] = {k: v for k, v in df["language"].value_counts(sort=True).head(12).iter_rows()}
    else:
        df = df.with_columns(language=pl.lit("und"))

    df = df.select("review_key", "course_id", "text", "rating", "star_sentiment", "language",
                   "char_len", "is_short", "is_label_conflict", "has_markup")
    stats["rows_out"] = df.height

    s, d = "clean", "reviews"
    checks = [
        q.unique(df, ["review_key"], stage=s, dataset=d),
        q.in_range(df, "rating", 1, 5, stage=s, dataset=d, allow_null=False),
        q.bounded("invalid_row_share", stats["invalid_rows_removed"] / max(stats["rows_in"], 1),
                  max_value=0.01, stage=s, dataset=d, severity="error"),
        q.bounded("label_conflict_share", stats["label_conflict_rows"] / max(df.height, 1),
                  max_value=0.02, stage=s, dataset=d),
        q.metric("exact_duplicates_removed", stats["exact_duplicates_removed"], stage=s, dataset=d),
        q.metric("short_reviews", stats["short_reviews"], stage=s, dataset=d),
    ]
    return CleanReviews(df, stats, checks)
