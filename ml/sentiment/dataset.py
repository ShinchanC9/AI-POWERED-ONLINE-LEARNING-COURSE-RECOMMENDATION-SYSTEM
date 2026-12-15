"""Leakage-safe train/validation/test splits for sentiment.

Labels come from the reviewers' own star ratings (dataset author's mapping:
1-2 negative, 3 neutral, 4-5 positive). Rules:

* reviews whose identical text has conflicting star labels within a course are excluded;
* texts are grouped by a normalised key (case, punctuation and whitespace removed) so that
  "Great course!" and "great course" are one example; a group takes its majority class and
  is dropped on ties;
* the split is assigned per group by a stable hash, so no text can appear in two splits.
"""
from __future__ import annotations

import hashlib
import re

import polars as pl

from ml.metrics import SENTIMENT_LABELS

SPLITS = (("train", 80), ("val", 90), ("test", 100))  # cumulative percentage buckets


def text_key(text: str) -> str:
    return re.sub(r"[\W_]+", " ", text.casefold()).strip()


def bucket(key: str) -> int:
    return int.from_bytes(hashlib.sha256(key.encode("utf-8")).digest()[:4], "big") % 100


def split_for(key: str) -> str:
    b = bucket(key)
    for name, upper in SPLITS:
        if b < upper:
            return name
    raise AssertionError("unreachable")


def build_dataset(reviews: pl.DataFrame) -> tuple[pl.DataFrame, dict]:
    stats = {"reviews_in": reviews.height}
    df = reviews.filter(~pl.col("is_label_conflict"))
    stats["label_conflicts_excluded"] = reviews.height - df.height

    df = df.with_columns(key=pl.col("text").map_elements(text_key, return_dtype=pl.String))
    before = df.height
    df = df.filter(pl.col("key") != "")
    stats["empty_after_normalisation"] = before - df.height

    counts = (df.group_by("key", "star_sentiment").len()
              .sort(["key", "len"], descending=[False, True]))
    top = counts.group_by("key", maintain_order=True).agg(
        label=pl.col("star_sentiment").first(),
        top_n=pl.col("len").first(),
        second_n=pl.col("len").get(1, null_on_oob=True).fill_null(0),
        n_reviews=pl.col("len").sum(),
    )
    ties = top.filter(pl.col("top_n") == pl.col("second_n"))
    stats["groups_dropped_tie"] = ties.height
    top = top.filter(pl.col("top_n") > pl.col("second_n"))

    reps = df.unique(subset=["key"], keep="first", maintain_order=True).select("key", "text", "language")
    ds = (top.join(reps, on="key", how="left")
          .with_columns(split=pl.col("key").map_elements(split_for, return_dtype=pl.String))
          .select("key", "text", "label", "n_reviews", "language", "split")
          .sort("key"))
    stats["unique_examples"] = ds.height
    # reviews merged into an existing group (same normalised text) - not separate examples
    stats["duplicate_texts_collapsed"] = int(top["n_reviews"].sum()) - ds.height
    stats["distribution"] = {
        s: {lab: int(ds.filter((pl.col("split") == s) & (pl.col("label") == lab)).height) for lab in SENTIMENT_LABELS}
        for s, _ in SPLITS
    }
    return ds, stats
