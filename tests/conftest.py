"""Shared fixtures. Fixture rows are small hand-written test inputs that mimic
the defects found when profiling the real datasets; they are never loaded into
the application database."""
from __future__ import annotations

import csv
import io
import os
import zipfile
from pathlib import Path

import pytest
from pydantic_settings import BaseSettings, SettingsConfigDict

from pipeline.settings import PROJECT_ROOT, PipelineSettings

COURSE_HEADER = ["Course Name", "University", "Difficulty Level", "Course Rating", "Course URL",
                 "Course Description", "Skills"]
REVIEW_HEADER = ["CourseId", "Review", "Label"]


def course_row(slug, name="Intro Course", uni="Test University", level="Beginner", rating="4.5",
               desc="Learn the basics of things.", skills="Python  Data Analysis data-science machine-learning"):
    return [name, uni, level, rating, f"https://www.coursera.org/learn/{slug}", desc, skills]


DEFAULT_COURSES = [
    course_row("python-basics", "Python Basics", desc="You�ll learn Python � step by step."),
    course_row("python-basics", "Python Basics", desc="You�ll learn Python � step by step."),  # exact dup
    course_row("ml-advanced", "Advanced ML", uni="Technische Universit�t M�nchen (TUM)",
               level="Advanced", rating="Not Calibrated",
               skills="Machine Learning  Statistics computer-science"),
    course_row("leadership", "Leading Teams", level="Conversant", rating="3.9",
               skills="Leadership  Communication business leadership-and-management"),
]
DEFAULT_REVIEWS = [
    ["python-basics", "Great course!", "5"],
    ["python-basics", "Great course!", "5"],          # exact duplicate
    ["python-basics", "Too fast for beginners", "2"],
    ["python-basics", "ok", "3"],                      # short
    ["ml-advanced", "Hard but worth it", "4"],
    ["ml-advanced", "Hard but worth it", "2"],         # label conflict
    ["retired-course", "Course no longer offered", "1"],  # not in catalogue
]


def make_zip(path: Path, members: dict[str, list[list[str]] | bytes]) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, rows in members.items():
            if isinstance(rows, bytes):
                zf.writestr(name, rows)
                continue
            buf = io.StringIO()
            csv.writer(buf, lineterminator="\n").writerows(rows)
            zf.writestr(name, buf.getvalue().encode("utf-8"))
    return path


@pytest.fixture
def courses_zip(tmp_path) -> Path:
    return make_zip(tmp_path / "courses.zip", {"Coursera.csv": [COURSE_HEADER, *DEFAULT_COURSES]})


@pytest.fixture
def reviews_zip(tmp_path) -> Path:
    rows = [REVIEW_HEADER, *DEFAULT_REVIEWS]
    return make_zip(tmp_path / "reviews.zip", {"reviews_by_course.csv": rows,
                                               "reviews.csv": [["Id", "Review", "Label"], ["0", "x", "5"]]})


class _TestDb(BaseSettings):
    model_config = SettingsConfigDict(env_file=PROJECT_ROOT / ".env", extra="ignore")
    test_owner_database_url: str | None = None
    test_database_url: str | None = None

    def __repr__(self) -> str:        # pytest prints fixture values on failure: never show credentials
        return "_TestDb(<credentials redacted>)"

    __str__ = __repr__


@pytest.fixture(scope="session")
def test_db() -> _TestDb:
    cfg = _TestDb()
    if not cfg.test_owner_database_url:
        pytest.skip("TEST_OWNER_DATABASE_URL not configured")
    if "coursedb_test" not in cfg.test_owner_database_url:
        pytest.exit("refusing to run DB tests against a non-test database", returncode=2)
    return cfg


@pytest.fixture
def settings(tmp_path) -> PipelineSettings:
    return PipelineSettings(data_dir=tmp_path / "data", logs_dir=tmp_path / "logs",
                            owner_database_url=None, min_course_rows=1, min_review_rows=1)


@pytest.fixture(autouse=True)
def _no_real_env_db(monkeypatch):
    # Make sure no test accidentally uses the application database URL.
    monkeypatch.delenv("OWNER_DATABASE_URL", raising=False)
    os.environ.pop("DATABASE_URL", None)
