import polars as pl

from pipeline import contracts
from tests.conftest import COURSE_HEADER, DEFAULT_COURSES, DEFAULT_REVIEWS, REVIEW_HEADER


def _df(header, rows):
    return pl.DataFrame([dict(zip(header, r)) for r in rows])


def _failed(results):
    return {(r.check, r.column) for r in results if not r.passed and r.severity == "error"}


def test_valid_courses_pass():
    df = _df(COURSE_HEADER, DEFAULT_COURSES * 30)
    assert _failed(contracts.validate_courses_raw(df)) == set()


def test_missing_column_is_blocking():
    df = _df(COURSE_HEADER, DEFAULT_COURSES * 30).drop("Skills")
    res = contracts.validate_courses_raw(df)
    assert ("required_columns", None) in _failed(res)


def test_bad_rating_and_url_are_blocking():
    rows = [r[:] for r in DEFAULT_COURSES * 30]
    rows[0][3] = "five stars"
    for r in rows[:5]:
        r[4] = "javascript:alert(1)"
    failed = _failed(contracts.validate_courses_raw(_df(COURSE_HEADER, rows)))
    assert ("rating_parseable", "Course Rating") in failed


def test_review_label_out_of_range_is_blocking():
    rows = DEFAULT_REVIEWS * 200 + [["python-basics", "meh", "6"]]
    failed = _failed(contracts.validate_reviews_raw(_df(REVIEW_HEADER, rows)))
    assert ("label_in_1_5", "Label") in failed
