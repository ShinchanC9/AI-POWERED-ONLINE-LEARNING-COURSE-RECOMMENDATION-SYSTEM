import math

import polars as pl
import pytest

from ml.metrics import classification_report, ndcg_at_k, precision_at_k, recall_at_k, reciprocal_rank
from ml.ranking import CourseSignals, level_score, quality_score, rank, sentiment_score
from ml.sentiment.dataset import build_dataset, split_for, text_key


# ------------------------------------------------------------------ metrics

def test_ranking_metrics():
    ranked = ["a", "x", "b", "y"]
    rel = {"a", "b", "c"}
    assert precision_at_k(ranked, rel, 2) == 0.5
    assert recall_at_k(ranked, rel, 4) == pytest.approx(2 / 3)
    assert reciprocal_rank(["x", "a"], rel) == 0.5
    ideal = 1 + 1 / math.log2(3) + 1 / math.log2(4)
    assert ndcg_at_k(ranked, rel, 3) == pytest.approx((1 + 1 / math.log2(4)) / ideal)
    assert ndcg_at_k(["a", "b", "c"], rel, 3) == pytest.approx(1.0)


def test_classification_report_macro_f1():
    r = classification_report(["positive", "negative", "neutral", "positive"],
                              ["positive", "negative", "positive", "positive"])
    assert r["per_class"]["neutral"]["recall"] == 0.0
    assert r["confusion_matrix"]["rows_true_cols_pred"][1] == [0, 0, 1]


# ------------------------------------------------------------------ sentiment dataset

def _reviews(rows):
    return pl.DataFrame(rows, schema=["text", "star_sentiment", "is_label_conflict", "language"], orient="row")


def test_split_is_deterministic_and_grouped_by_normalised_text():
    assert text_key("Great course!!") == text_key("great   COURSE") == "great course"
    assert split_for("great course") == split_for("great course")


def test_dataset_collapses_duplicates_excludes_conflicts_and_ties():
    ds, st = build_dataset(_reviews([
        ("Great course!", "positive", False, "en"),
        ("great course", "positive", False, "en"),
        ("Great course", "neutral", False, "en"),      # minority label in the group
        ("meh", "neutral", False, "und"),
        ("meh!", "negative", False, "und"),            # tie -> dropped
        ("Hard", "negative", True, "en"),              # label conflict -> excluded
        ("!!!", "positive", False, "und"),             # empty after normalisation
    ]))
    assert ds["key"].to_list() == ["great course"]
    assert ds["label"].item() == "positive" and ds["n_reviews"].item() == 3
    assert st["label_conflicts_excluded"] == 1 and st["groups_dropped_tie"] == 1
    assert st["empty_after_normalisation"] == 1


# ------------------------------------------------------------------ hybrid ranking

def sig(slug, **kw):
    return CourseSignals(slug=slug, title=slug.title(), **kw)


def test_quality_score_shrinks_small_samples():
    few = quality_score(sig("a", n_reviews=2, avg_stars=5.0), prior_mean=4.5)
    many = quality_score(sig("b", n_reviews=500, avg_stars=4.8), prior_mean=4.5)
    assert many > few
    assert quality_score(sig("c", rating=4.0), prior_mean=4.5) == pytest.approx(0.75)


def test_sentiment_and_level_scores():
    assert sentiment_score(sig("a")) == 0.5
    assert sentiment_score(sig("a", n_reviews=1000, share_positive=0.9, share_negative=0.05)) > 0.9
    assert level_score(1, 1) == 1.0 and level_score(1, 2) == 0.5 and level_score(1, 3) == 0.0
    assert level_score(None, 2) == 0.5


def test_off_topic_courses_are_dropped_even_if_highly_rated():
    signals = {"on": sig("on", rating=4.0), "off": sig("off", rating=5.0, n_reviews=900, avg_stars=5.0,
                                                       share_positive=0.99, share_negative=0.0)}
    out = rank([("on", 0.60), ("off", 0.10)], signals, query="python")
    assert [r.slug for r in out] == ["on"]


def test_matched_skills_ignores_generic_word_overlap():
    from ml.ranking import matched_skills, query_terms

    terms = query_terms("become a data scientist with python and statistics")
    skills = ("Big Data", "Missing Data", "Python Programming", "General Statistics", "Data Model")
    assert matched_skills(terms, skills) == ["Python Programming", "General Statistics"]
    assert matched_skills(query_terms("big data engineering"), skills) == ["Big Data"]


def test_rank_orders_by_combined_score_and_explains_with_data():
    signals = {
        "py-a": sig("py-a", rating=4.8, n_reviews=400, avg_stars=4.8, share_positive=0.95, share_negative=0.02,
                    difficulty="Beginner", difficulty_rank=1, skills=("Python Programming", "Data Analysis")),
        "py-b": sig("py-b", rating=3.9, n_reviews=30, avg_stars=3.5, share_positive=0.5, share_negative=0.3,
                    difficulty="Advanced", difficulty_rank=3, skills=("Python Programming",)),
    }
    out = rank([("py-b", 0.80), ("py-a", 0.78)], signals, query="learn python for data analysis", user_level=1)
    assert [r.slug for r in out] == ["py-a", "py-b"]
    top = out[0]
    assert top.matched_skills == ["Python Programming", "Data Analysis"]
    assert "Rated 4.8/5 on Coursera" in top.reasons
    assert "95% of 400 analysed learner reviews are positive" in top.reasons
    assert "Beginner level matches your selected level" in top.reasons


def test_rank_excludes_and_ignores_unknown_slugs():
    signals = {"a": sig("a"), "b": sig("b")}
    out = rank([("a", 1.0), ("b", 0.9), ("ghost", 0.95)], signals, exclude={"a"})
    assert [r.slug for r in out] == ["b"]
