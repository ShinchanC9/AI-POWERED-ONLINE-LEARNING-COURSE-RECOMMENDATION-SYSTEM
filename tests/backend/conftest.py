"""API test fixtures: a migrated coursedb_test loaded by the real pipeline from small
fixture zips, a TF-IDF-only retrieval index built from it, and a TestClient."""
from __future__ import annotations

from argparse import Namespace

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sklearn.feature_extraction.text import TfidfVectorizer
from sqlalchemy import create_engine, text

from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.services.recommender import Recommender
from ml.retrieval.index import CourseIndex
from pipeline.run import run_pipeline
from pipeline.settings import PROJECT_ROOT, PipelineSettings
from tests.conftest import COURSE_HEADER, REVIEW_HEADER, course_row, make_zip

SECRET = "test-secret-key-0123456789-abcdefghijklmnopqrstuvwxyz"
PASSWORD = "correct horse battery"

COURSES = [
    course_row("python-basics", "Python Basics", desc="Learn Python programming step by step.",
               skills="Python Programming  Data Analysis data-science machine-learning"),
    course_row("python-data-analysis", "Python Data Analysis", level="Intermediate",
               desc="Analyse data with Python, pandas and visualisation.",
               skills="Python Programming  Data Analysis  Pandas data-science data-analysis"),
    course_row("ml-advanced", "Advanced Machine Learning", level="Advanced", rating="4.8",
               desc="Deep learning and machine learning models.",
               skills="Machine Learning  Deep Learning data-science machine-learning"),
    course_row("leadership", "Leading Teams", level="Beginner", rating="3.9",
               desc="Lead teams and communicate as a manager.",
               skills="Leadership  Communication business leadership-and-management"),
    course_row("sql-intro", "SQL for Beginners", desc="Query relational databases with SQL.",
               skills="SQL  Databases data-science data-analysis"),
]
REVIEWS = [
    ["python-basics", "Great course, the instructor explains Python clearly.", "5"],
    ["python-basics", "Too fast for complete beginners, assignments were hard.", "2"],
    ["python-basics", "Okay course with useful exercises overall.", "3"],
    ["ml-advanced", "Excellent deep learning content and projects.", "5"],
    ["leadership", "Very practical advice for new managers.", "4"],
]


def _alembic(url: str) -> Config:
    cfg = Config(str(PROJECT_ROOT / "backend" / "alembic.ini"), cmd_opts=Namespace(x=[f"url={url}"]))
    cfg.set_main_option("script_location", str(PROJECT_ROOT / "backend" / "migrations"))
    return cfg


@pytest.fixture(scope="module")
def loaded_db(test_db, tmp_path_factory):
    if not test_db.test_database_url:
        pytest.skip("TEST_DATABASE_URL not configured")
    cfg = _alembic(test_db.test_owner_database_url)
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    tmp = tmp_path_factory.mktemp("api")
    cz = make_zip(tmp / "c.zip", {"Coursera.csv": [COURSE_HEADER, *COURSES]})
    rz = make_zip(tmp / "r.zip", {"reviews_by_course.csv": [REVIEW_HEADER, *REVIEWS]})
    ps = PipelineSettings(data_dir=tmp / "data", logs_dir=tmp / "logs",
                          owner_database_url=test_db.test_owner_database_url, min_course_rows=1, min_review_rows=1)
    res = run_pipeline(cz, rz, settings=ps, detect_language=False)
    assert res.status == "succeeded", res.error
    return test_db


def tfidf_index(app_url: str) -> CourseIndex:
    eng = create_engine(app_url)
    with eng.connect() as c:
        data = c.execute(text("SELECT slug, title || '. ' || description FROM courses ORDER BY slug")).all()
    eng.dispose()
    vec = TfidfVectorizer(min_df=1)
    mat = vec.fit_transform([d for _, d in data])
    return CourseIndex(slugs=[s for s, _ in data], tfidf=vec, tfidf_matrix=mat, embeddings=None)


def make_settings(db, **overrides) -> Settings:
    base = dict(_env_file=None, database_url=db.test_database_url, secret_key=SECRET, environment="test",
                load_recommender=False, rate_limit_auth="1000/60", rate_limit_recommend="1000/60",
                rate_limit_default="5000/60", rate_limit_llm="1000/60", lockout_threshold=3,
                llm_enabled=False)
    base.update(overrides)
    return Settings(**base)


class Api:
    """TestClient wrapper that performs the SPA's CSRF handshake."""

    def __init__(self, client: TestClient) -> None:
        self.c = client
        self.token = client.get("/api/auth/csrf").json()["csrf_token"]

    def refresh(self) -> None:
        self.token = self.c.cookies.get("csrf_token") or self.c.get("/api/auth/csrf").json()["csrf_token"]

    def get(self, url, **kw):
        return self.c.get(url, **kw)

    def _unsafe(self, method, url, **kw):
        headers = {"x-csrf-token": self.token, **kw.pop("headers", {})}
        r = self.c.request(method, url, headers=headers, **kw)
        self.refresh()
        return r

    def post(self, url, **kw):
        return self._unsafe("POST", url, **kw)

    def put(self, url, **kw):
        return self._unsafe("PUT", url, **kw)

    def patch(self, url, **kw):
        return self._unsafe("PATCH", url, **kw)

    def delete(self, url, **kw):
        return self._unsafe("DELETE", url, **kw)


@pytest.fixture(scope="module")
def app(loaded_db):
    rec = Recommender(tfidf_index(loaded_db.test_database_url), version="test-tfidf")
    return create_app(make_settings(loaded_db), recommender=rec)


@pytest.fixture
def api(app) -> Api:
    app.state.limiter.reset()
    with TestClient(app, raise_server_exceptions=False) as client:
        yield Api(client)


@pytest.fixture
def owner_conn(loaded_db):
    eng = create_engine(loaded_db.test_owner_database_url)
    with eng.begin() as conn:
        yield conn
    eng.dispose()


_counter = iter(range(10_000))


@pytest.fixture
def user(api):
    """A freshly registered learner, signed in on ``api``."""
    n = next(_counter)
    email = f"learner{n}@example.org"
    r = api.post("/api/auth/register", json={"email": email, "password": PASSWORD, "display_name": f"Learner {n}"})
    assert r.status_code == 201, r.text
    return {**r.json(), "password": PASSWORD}
