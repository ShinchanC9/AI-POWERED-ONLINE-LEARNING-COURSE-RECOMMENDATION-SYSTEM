import polars as pl
import pytest

from pipeline.clean_courses import category_name, clean_courses, parse_skills
from pipeline.clean_reviews import clean_reviews, review_key
from tests.conftest import COURSE_HEADER, DEFAULT_COURSES, DEFAULT_REVIEWS, REVIEW_HEADER


def _df(header, rows):
    return pl.DataFrame([dict(zip(header, r)) for r in rows])


# ------------------------------------------------------------ skills parsing

@pytest.mark.parametrize("raw, skills, domain, sub", [
    ("Drama  Comedy  unix shells arts-and-humanities music-and-art",
     ["Drama", "Comedy", "unix shells"], "arts-and-humanities", "music-and-art"),
    ("Regression  analytics business leadership-and-management",
     ["Regression", "analytics"], "business", "leadership-and-management"),
    ("hashing  proof-of-work system computer-science algorithms",
     ["hashing", "proof-of-work system"], "computer-science", "algorithms"),
    ("Statistics  Python computer-science", ["Statistics", "Python"], "computer-science", None),
    ("Python  python  SQL", ["Python", "SQL"], None, None),     # case-insensitive dedupe, no category
    ("", [], None, None),
])
def test_parse_skills(raw, skills, domain, sub):
    p = parse_skills(raw)
    assert (p.skills, p.domain, p.subdomain) == (skills, domain, sub)


def test_category_name():
    assert category_name("physical-science-and-engineering") == "Physical Science and Engineering"


# ------------------------------------------------------------ courses

@pytest.fixture
def cleaned():
    return clean_courses(_df(COURSE_HEADER, DEFAULT_COURSES))


def test_exact_duplicates_removed(cleaned):
    assert cleaned.stats["exact_duplicates_removed"] == 1
    assert cleaned.courses["slug"].to_list() == ["python-basics", "ml-advanced", "leadership"]


def test_not_calibrated_rating_becomes_null(cleaned):
    row = cleaned.courses.filter(pl.col("slug") == "ml-advanced").row(0, named=True)
    assert row["rating"] is None and row["rating_status"] == "not_calibrated"


def test_difficulty_rank_only_for_ordered_levels(cleaned):
    ranks = dict(cleaned.courses.select("slug", "difficulty_rank").iter_rows())
    assert ranks == {"python-basics": 1, "ml-advanced": 3, "leadership": None}


def test_encoding_repairs(cleaned):
    py = cleaned.courses.filter(pl.col("slug") == "python-basics").row(0, named=True)
    assert py["description"] == "You'll learn Python – step by step."
    assert py["encoding_loss_chars"] == 0
    ml = cleaned.courses.filter(pl.col("slug") == "ml-advanced").row(0, named=True)
    assert ml["provider"] == "Technische Universität München (TUM)"


def test_categories_and_skills(cleaned):
    cats = dict(cleaned.courses.select("slug", "domain").iter_rows())
    assert cats["leadership"] == "business"
    keys = cleaned.skills.filter(pl.col("slug") == "python-basics")["skill_key"].to_list()
    assert keys == ["python", "data analysis"]


def test_slug_is_lowercased_and_url_canonical():
    rows = [r[:] for r in DEFAULT_COURSES[:1]]
    rows[0][4] = "https://www.coursera.org/learn/Python-Basics?utm=x"
    out = clean_courses(_df(COURSE_HEADER, rows)).courses.row(0, named=True)
    assert out["slug"] == "python-basics"
    assert out["url"] == "https://www.coursera.org/learn/python-basics"


# ------------------------------------------------------------ reviews

@pytest.fixture
def reviews():
    return clean_reviews(_df(REVIEW_HEADER, DEFAULT_REVIEWS), detect_language=False)


def test_review_duplicates_and_flags(reviews):
    df, st = reviews.reviews, reviews.stats
    assert st["exact_duplicates_removed"] == 1
    assert df.height == len(DEFAULT_REVIEWS) - 1
    conflict = df.filter(pl.col("text") == "Hard but worth it")["is_label_conflict"].to_list()
    assert conflict == [True, True]
    assert df.filter(pl.col("text") == "ok")["is_short"].item() is True


def test_star_sentiment_mapping(reviews):
    m = dict(reviews.reviews.select("rating", "star_sentiment").unique().iter_rows())
    assert m == {5: "positive", 4: "positive", 3: "neutral", 2: "negative", 1: "negative"}


def test_review_key_is_stable_and_content_based():
    assert review_key("a", "text", 5) == review_key("a", "text", 5)
    assert review_key("a", "text", 5) != review_key("a", "text", 4)


def test_invalid_reviews_removed():
    rows = DEFAULT_REVIEWS + [["python-basics", "   ", "5"], ["python-basics", "fine", "9"]]
    out = clean_reviews(_df(REVIEW_HEADER, rows), detect_language=False)
    assert out.stats["invalid_rows_removed"] == 2


def test_language_detection_marks_short_text_undetermined():
    from pipeline.language import detect_languages
    langs = detect_languages(["good", "This course explained statistics very clearly and was useful.",
                              "El curso fue excelente y muy bien explicado por el profesor."])
    assert langs == ["und", "en", "es"]
