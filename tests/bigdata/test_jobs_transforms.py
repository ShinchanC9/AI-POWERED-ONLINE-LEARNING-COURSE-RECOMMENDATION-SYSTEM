"""The rules restated for Spark workers (bigdata/jobs/transforms.py) equal the pipeline's own."""
import importlib.util
from pathlib import Path

import polars as pl
import pytest

from pipeline import clean_courses as cc
from pipeline import clean_reviews as cr
from pipeline import language, text

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("transforms", ROOT / "bigdata" / "jobs" / "transforms.py")
T = importlib.util.module_from_spec(spec)
spec.loader.exec_module(T)


def _raw_skills() -> list[str | None]:
    files = sorted((ROOT / "data" / "raw" / "coursera_courses_2021").glob("*/Coursera.csv"))
    if not files:
        pytest.skip("raw data is local only")
    return pl.read_csv(files[-1], infer_schema=False)["Skills"].to_list()


def test_constants_match_pipeline():
    assert T.DOMAINS == cc.DOMAINS
    assert T.DIFFICULTY_RANK == cc.DIFFICULTY_RANK
    assert T.STAR_SENTIMENT == cr.STAR_SENTIMENT
    assert T.SHORT_REVIEW_MAX_CHARS == cr.SHORT_REVIEW_MAX_CHARS
    assert T.LANGUAGE_MIN_CHARS == language.MIN_CHARS
    assert T.REPLACEMENT_CHAR == text.REPLACEMENT_CHAR
    assert len(T.REPAIR_RULES_JAVA) == len(text.REPAIR_RULES)


def test_parse_skills_identical_on_every_real_value():
    values = _raw_skills()
    for raw in values:
        p = cc.parse_skills(raw)
        assert T.parse_skills(raw) == (p.skills, p.domain, p.subdomain), raw
    assert len(values) > 3000


def test_category_name_identical():
    slugs = {d for d in cc.DOMAINS} | {"machine-learning", "history-of-the-arts", "math-and-logic"}
    for s in slugs:
        assert T.category_name(s) == cc.category_name(s)


def test_language_detection_identical():
    sample = ["This class is very helpful to me and well organised",
              "Excelente curso, muy recomendable para todos", "good", "", None,
              "Muito bom, aprendi bastante com este curso"]
    assert T.detect_languages(sample) == language.detect_languages([s or "" for s in sample])
