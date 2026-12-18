import math

import polars as pl
import pytest

from bigdata.datasets import DATASETS
from bigdata.parity import compare, compare_dataset, main

KEYS = ["slug"]


def ref() -> pl.DataFrame:
    return pl.DataFrame({"slug": ["a", "b", "c"], "n": [1, 2, 3], "share": [0.5, 0.25, None],
                         "title": ["A", None, "C"]})


def test_identical_in_any_order_passes():
    r = compare(ref(), ref().reverse(), KEYS)
    assert r.passed
    assert all(d.mismatches == 0 for d in r.column_diffs)


def test_missing_and_unexpected_keys_fail():
    cand = pl.concat([ref().filter(pl.col("slug") != "b"),
                      pl.DataFrame({"slug": ["z"], "n": [9], "share": [0.1], "title": ["Z"]})])
    r = compare(ref(), cand, KEYS)
    assert not r.passed
    assert (r.missing_in_candidate, r.unexpected_in_candidate) == (1, 1)
    assert r.sample_missing == [{"slug": "b"}] and r.sample_unexpected == [{"slug": "z"}]


def test_same_row_count_but_different_values_fails():
    cand = ref().with_columns(title=pl.Series(["A", None, "X"]))
    r = compare(ref(), cand, KEYS)
    assert not r.passed
    title = next(d for d in r.column_diffs if d.column == "title")
    assert title.mismatches == 1 and title.sample == [{"slug": "c", "reference": "C", "candidate": "X"}]


def test_null_versus_value_is_a_mismatch_but_null_equals_null():
    r = compare(ref(), ref().with_columns(share=pl.Series([0.5, 0.25, 0.0])), KEYS)
    assert next(d for d in r.column_diffs if d.column == "share").mismatches == 1
    assert compare(ref(), ref(), KEYS).passed


def test_float_tolerance_and_nan():
    base = pl.DataFrame({"slug": ["a", "b"], "x": [0.1 + 0.2, math.nan]})
    near = pl.DataFrame({"slug": ["a", "b"], "x": [0.3, math.nan]})
    assert not compare(base, near, KEYS).passed                     # exact by default
    assert compare(base, near, KEYS, abs_tol=1e-12).passed
    far = pl.DataFrame({"slug": ["a", "b"], "x": [0.3001, math.nan]})
    assert not compare(base, far, KEYS, abs_tol=1e-6).passed


def test_duplicate_keys_in_candidate_fail():
    cand = pl.concat([ref(), ref().head(1)])
    r = compare(ref(), cand, KEYS)
    assert not r.passed and r.duplicate_keys_candidate == 2


def test_null_keys_match_each_other():
    cats = pl.DataFrame({"parent_slug": [None, "data-science"], "slug": ["data-science", "ml"], "name": ["DS", "ML"]})
    assert compare(cats, cats.reverse(), ["parent_slug", "slug"]).passed


def test_schema_differences_are_reported():
    r = compare(ref(), ref().drop("title").with_columns(extra=pl.lit(1)), KEYS)
    assert not r.passed and r.missing_columns == ["title"] and r.extra_columns == ["extra"]

    typed = compare(ref(), ref().with_columns(pl.col("n").cast(pl.String)), KEYS)
    assert not typed.passed and typed.type_mismatches == {"n": ["Int64", "String"]}


def test_integer_widths_are_compatible():
    assert compare(ref(), ref().with_columns(pl.col("n").cast(pl.Int32)), KEYS).passed


def test_missing_key_column_is_an_error():
    with pytest.raises(ValueError, match="key"):
        compare(ref(), ref().drop("slug"), KEYS)


def test_dataset_contracts_and_cli(tmp_path):
    assert set(DATASETS) >= {"courses", "reviews", "course_review_stats", "course_sentiment", "course_aspects"}
    df = pl.DataFrame({"course_slug": ["a"], "n_reviews": [3], "share_positive": [0.6667]})
    assert compare_dataset("course_review_stats", df, df).passed
    df.write_parquet(tmp_path / "r.parquet")
    df.with_columns(n_reviews=pl.lit(4)).write_parquet(tmp_path / "c.parquet")
    report = tmp_path / "out" / "report.json"
    code = main(["course_review_stats", "--reference", str(tmp_path / "r.parquet"),
                 "--candidate", str(tmp_path / "c.parquet"), "--report", str(report)])
    assert code == 1 and '"passed": false' in report.read_text(encoding="utf-8")
