"""Integration tests against the local PostgreSQL test database (coursedb_test)."""
from argparse import Namespace

import psycopg
import pytest
from alembic import command
from alembic.config import Config

from pipeline.run import run_pipeline
from pipeline.settings import PROJECT_ROOT, psycopg_dsn
from tests.conftest import COURSE_HEADER, DEFAULT_COURSES, course_row, make_zip

pytestmark = pytest.mark.db


def _alembic(url: str) -> Config:
    cfg = Config(str(PROJECT_ROOT / "backend" / "alembic.ini"), cmd_opts=Namespace(x=[f"url={url}"]))
    cfg.set_main_option("script_location", str(PROJECT_ROOT / "backend" / "migrations"))
    return cfg


@pytest.fixture
def db(test_db, settings):
    cfg = _alembic(test_db.test_owner_database_url)
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    settings.owner_database_url = test_db.test_owner_database_url
    with psycopg.connect(psycopg_dsn(test_db.test_owner_database_url), autocommit=True) as conn:
        yield conn


def _one(conn, sql, *args):
    return conn.execute(sql, args).fetchone()


def test_publish_loads_catalogue_and_records_run(db, settings, courses_zip, reviews_zip):
    res = run_pipeline(courses_zip, reviews_zip, settings=settings, detect_language=False)
    assert res.status == "succeeded", res.error

    assert _one(db, "SELECT count(*) FROM courses WHERE is_active")[0] == 3
    assert _one(db, "SELECT count(*), count(course_id) FROM reviews") == (6, 5)
    assert _one(db, "SELECT n_reviews FROM course_review_stats s JOIN courses c ON c.id = s.course_id "
                    "WHERE c.slug = 'python-basics'")[0] == 3
    # category hierarchy: subdomain resolved under its domain
    assert _one(db, "SELECT p.slug, c.slug FROM courses x JOIN categories c ON c.id = x.category_id "
                    "JOIN categories p ON p.id = c.parent_id WHERE x.slug = 'python-basics'") == \
        ("data-science", "machine-learning")
    # full-text search works on the generated column
    assert _one(db, "SELECT slug FROM courses WHERE search_vector @@ plainto_tsquery('english', 'leading')")[0] \
        == "leadership"
    run = _one(db, "SELECT status, published FROM pipeline_runs WHERE run_id = %s", res.run_id)
    assert run == ("succeeded", True)
    assert _one(db, "SELECT count(*) FROM pipeline_stage_runs WHERE run_id = %s", res.run_id)[0] == 8
    assert _one(db, "SELECT count(*) FROM data_quality_results WHERE run_id = %s", res.run_id)[0] > 10
    assert _one(db, "SELECT count(*) FROM dataset_versions")[0] == 2


def test_republish_keeps_ids_and_deactivates_removed_courses(db, settings, tmp_path, courses_zip, reviews_zip):
    assert run_pipeline(courses_zip, reviews_zip, settings=settings, detect_language=False).status == "succeeded"
    ids_before = dict(db.execute("SELECT slug, id FROM courses").fetchall())

    # new catalogue version: 'leadership' removed, a new course added
    rows = [r for r in DEFAULT_COURSES if "leadership" not in r[4]] + [course_row("sql-intro", "SQL Intro")]
    v2 = make_zip(tmp_path / "courses_v2.zip", {"Coursera.csv": [COURSE_HEADER, *rows]})
    res = run_pipeline(v2, reviews_zip, settings=settings, detect_language=False)
    assert res.status == "succeeded", res.error

    ids_after = dict(db.execute("SELECT slug, id FROM courses").fetchall())
    assert ids_after["python-basics"] == ids_before["python-basics"]
    assert _one(db, "SELECT is_active FROM courses WHERE slug = 'leadership'")[0] is False
    assert _one(db, "SELECT is_active FROM courses WHERE slug = 'sql-intro'")[0] is True
    assert _one(db, "SELECT count(*) FROM dataset_versions")[0] == 3


def test_failed_run_is_recorded_and_publishes_nothing(db, settings, tmp_path, courses_zip):
    bad = make_zip(tmp_path / "bad.zip", {"reviews_by_course.csv": [["CourseId", "Review", "Label"],
                                                                    ["python-basics", "x", "9"]]})
    res = run_pipeline(courses_zip, bad, settings=settings, detect_language=False)
    assert res.status == "failed"
    assert _one(db, "SELECT status, published FROM pipeline_runs WHERE run_id = %s", res.run_id) == \
        ("failed", False)
    assert _one(db, "SELECT count(*) FROM courses")[0] == 0
    assert _one(db, "SELECT count(*) FROM data_quality_results WHERE run_id = %s AND NOT passed",
                res.run_id)[0] >= 1


def test_api_role_cannot_modify_catalogue(db, settings, test_db, courses_zip, reviews_zip):
    assert run_pipeline(courses_zip, reviews_zip, settings=settings, detect_language=False).status == "succeeded"
    with psycopg.connect(psycopg_dsn(test_db.test_database_url), autocommit=True) as app:
        assert app.execute("SELECT count(*) FROM courses").fetchone()[0] == 3
        for stmt in ("UPDATE courses SET rating = 5", "DELETE FROM reviews",
                     "INSERT INTO pipeline_runs (run_id, status, started_at) VALUES ('x', 'running', now())",
                     "CREATE TABLE evil (id int)"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                app.execute(stmt)
