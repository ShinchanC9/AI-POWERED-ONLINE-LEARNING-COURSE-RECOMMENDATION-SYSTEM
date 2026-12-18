"""GET /api/analytics/bigdata: published Hive/Spark reports, with and without the report tables."""
import pytest
from sqlalchemy import create_engine, text

from backend.app.routers.analytics import BIGDATA_TABLES

pytestmark = pytest.mark.db

RUN = "spark-20261218T062819Z"


@pytest.fixture(autouse=True)
def fresh_cache(app):
    if hasattr(app.state, "bigdata_cache"):
        del app.state.bigdata_cache


def test_not_published_is_available_false(api):
    r = api.get("/api/analytics/bigdata")
    assert r.status_code == 200
    assert r.json() == {"available": False}


@pytest.fixture
def published(loaded_db):
    eng = create_engine(loaded_db.test_owner_database_url)
    c = eng.connect()                                   # commits explicitly: the API reads from its own connection
    c.execute(text("""CREATE TABLE analytics.domain_sentiment (domain_slug text, domain text, courses bigint,
        courses_with_reviews bigint, reviews bigint, avg_stars double precision, star_positive_share numeric,
        model_positive_share numeric, label_agreement numeric)"""))
    c.execute(text("""CREATE TABLE analytics.provider_summary (provider text, courses bigint, rated_courses bigint,
        avg_course_rating double precision, domains bigint, courses_with_reviews bigint, reviews bigint,
        avg_stars double precision, star_positive_share double precision)"""))
    c.execute(text("""CREATE TABLE analytics.skill_summary (skill_key text, skill text, courses bigint, domains bigint,
        providers bigint, avg_course_rating double precision, reviews bigint)"""))
    c.execute(text("""CREATE TABLE analytics.domain_difficulty (domain_slug text, domain text, difficulty text,
        difficulty_rank smallint, courses bigint, rated_courses bigint, avg_course_rating double precision)"""))
    c.execute(text("""CREATE TABLE analytics.review_length_by_star (stars integer, reviews bigint,
        avg_chars double precision, median_chars double precision, short_share numeric, english_share numeric,
        label_conflict_share numeric)"""))
    c.execute(text("""INSERT INTO analytics.domain_sentiment VALUES
        ('data-science', 'Data Science', 3, 2, 4, 4.123456, 0.75, 0.5, 0.625),
        (NULL, NULL, 1, 1, 1, 4.0, 1, 1, 1)"""))
    c.execute(text("""INSERT INTO analytics.provider_summary VALUES
        ('Big Provider', 5, 5, 4.5, 2, 3, 10, 4.2, 0.8), ('Tiny Provider', 1, 1, 4.9, 1, 1, 99, 4.9, 1)"""))
    c.execute(text("""INSERT INTO analytics.skill_summary VALUES
        ('python', 'Python', 3, 1, 2, 4.6, 7), ('sql', 'SQL', 1, 1, 1, 4.0, 1)"""))
    c.execute(text("INSERT INTO analytics.domain_difficulty VALUES ('data-science','Data Science','Beginner',1,2,2,4.5)"))
    c.execute(text("INSERT INTO analytics.review_length_by_star VALUES (5, 10, 120.55, 90, 0.3, 0.9, 0.01), (1, 2, 80, 70, 0.4, 0.8, 0.5)"))
    for t, n in [("domain_sentiment", 2), ("provider_summary", 2), ("skill_summary", 2), ("domain_difficulty", 1),
                 ("review_length_by_star", 2)]:
        c.execute(text("INSERT INTO analytics.publish_log (spark_run_id, table_name, row_count, engine) "
                       "VALUES (:r, :t, :n, 'hive-tez + spark-jdbc')"), {"r": RUN, "t": t, "n": n})
    c.commit()
    c.close()
    yield
    with eng.begin() as c:
        for t in BIGDATA_TABLES:
            c.execute(text(f"DROP TABLE IF EXISTS analytics.{t}"))      # fixed names from a module constant
        c.execute(text("DELETE FROM analytics.publish_log WHERE spark_run_id = :r"), {"r": RUN})
    eng.dispose()


def test_published_reports_are_returned(api, published):
    r = api.get("/api/analytics/bigdata")
    assert r.status_code == 200
    d = r.json()
    assert d["available"] is True
    assert d["run"]["spark_run_id"] == RUN and d["run"]["published_at"]
    assert {t["table_name"]: t["rows"] for t in d["run"]["tables"]}["skill_summary"] == 2
    assert [x["domain_slug"] for x in d["domain_sentiment"]] == ["data-science", None]
    assert d["domain_sentiment"][0]["star_positive_share"] == 0.75
    assert d["domain_sentiment"][0]["avg_stars"] == 4.12
    assert [x["provider"] for x in d["top_providers"]] == ["Big Provider"]      # courses >= 3 only
    assert [x["skill"] for x in d["top_skills"]] == ["Python", "SQL"]
    assert [x["stars"] for x in d["review_length_by_star"]] == [1, 5]
    assert d["domain_difficulty"][0]["difficulty"] == "Beginner"
