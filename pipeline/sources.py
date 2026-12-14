"""Registry of external datasets: provenance, licence and expected files.

Licence information was read from the Kaggle dataset metadata API on 2026-12-15.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class DatasetSource:
    key: str
    title: str
    kaggle_ref: str
    url: str
    license: str
    collected: str
    members: tuple[str, ...]
    # Members kept in the raw layer for provenance but not used downstream.
    archived_members: tuple[str, ...] = field(default_factory=tuple)
    notes: str = ""


COURSES = DatasetSource(
    key="coursera_courses_2021",
    title="Coursera Courses Dataset 2021",
    kaggle_ref="khusheekapoor/coursera-courses-dataset-2021",
    url="https://www.kaggle.com/datasets/khusheekapoor/coursera-courses-dataset-2021",
    license="Unknown (not stated by the author); scraped from public Coursera pages",
    collected="2021-09",
    members=("Coursera.csv",),
    notes="Author: Khushee Kapoor. Use: academic, non-commercial; attribute; do not redistribute raw files.",
)

REVIEWS = DatasetSource(
    key="coursera_reviews_100k",
    title="100K Coursera's Course Reviews Dataset",
    kaggle_ref="septa97/100k-courseras-course-reviews-dataset",
    url="https://www.kaggle.com/datasets/septa97/100k-courseras-course-reviews-dataset",
    license="ODbL 1.0 (database) + DbCL 1.0 (contents)",
    collected="2017-05",
    members=("reviews_by_course.csv",),
    archived_members=("reviews.csv",),
    notes=(
        "Author: Jan Charles Maghirang Adona. reviews.csv is a strict subset of "
        "reviews_by_course.csv without course ids; archived, not ingested."
    ),
)

SOURCES: dict[str, DatasetSource] = {s.key: s for s in (COURSES, REVIEWS)}
