import json

import polars as pl

from pipeline.clean_courses import clean_courses
from pipeline.clean_reviews import clean_reviews
from pipeline.integrate import fuzzy_candidates, integrate
from pipeline.run import run_pipeline
from pipeline.storage import read_layer
from tests.conftest import (COURSE_HEADER, DEFAULT_COURSES, DEFAULT_REVIEWS, REVIEW_HEADER, make_zip)


def _df(header, rows):
    return pl.DataFrame([dict(zip(header, r)) for r in rows])


def test_integration_links_exact_slugs_only():
    cc = clean_courses(_df(COURSE_HEADER, DEFAULT_COURSES))
    cr = clean_reviews(_df(REVIEW_HEADER, DEFAULT_REVIEWS), detect_language=False)
    p = integrate(cc, cr.reviews)
    r = p.tables["reviews"]
    assert r.filter(pl.col("source_course_id") == "retired-course")["course_slug"].item() is None
    assert set(r["match_method"].drop_nulls()) == {"exact"}
    assert p.stats["reviews_matched"] == r.height - 1
    cats = p.tables["categories"]
    assert {"data-science", "machine-learning", "business"} <= set(cats["slug"])
    assert all(c.passed for c in p.quality if c.severity == "error")


def test_fuzzy_candidates_are_reported_not_applied():
    cand = fuzzy_candidates(["machine-learnin"], ["machine-learning", "python-basics"])
    assert cand.row(0, named=True)["candidate_slug"] == "machine-learning"


def test_end_to_end_without_database(courses_zip, reviews_zip, settings):
    res = run_pipeline(courses_zip, reviews_zip, settings=settings, do_load=False, detect_language=False)
    assert res.status == "succeeded", res.error
    tables, manifest = read_layer(res.processed_path)
    assert tables["courses"].height == 3
    assert manifest["inputs"].keys() == {"coursera_courses_2021", "coursera_reviews_100k"}
    assert (settings.clean_dir / res.run_id / "manifest.json").exists()
    events = [json.loads(line)["event"] for line in
              (settings.logs_dir / f"{res.run_id}.jsonl").read_text(encoding="utf-8").splitlines()]
    assert events[0] == "run_started" and events[-1] == "run_finished"


def test_quality_gate_blocks_bad_data(tmp_path, courses_zip, settings):
    bad = make_zip(tmp_path / "bad_reviews.zip", {
        "reviews_by_course.csv": [REVIEW_HEADER, ["python-basics", "x", "7"]]})
    res = run_pipeline(courses_zip, bad, settings=settings, do_load=False, detect_language=False)
    assert res.status == "failed"
    assert "label_in_1_5" in res.error
    assert res.processed_path is None
    assert not settings.processed_dir.exists() or not any(settings.processed_dir.iterdir())
