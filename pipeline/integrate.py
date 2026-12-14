"""Integrate cleaned sources into the processed (load-ready) model.

Reviews are linked to catalogue courses by slug. Only exact matches and
human-approved aliases (mappings/course_slug_aliases.csv) are applied.
Fuzzy candidates are written out for review, never applied automatically.
"""
from __future__ import annotations

import difflib
from dataclasses import dataclass, field

import polars as pl

from . import quality as q
from .clean_courses import CleanCourses, category_name
from .text import load_mapping

FUZZY_CUTOFF = 0.85


@dataclass
class Processed:
    tables: dict[str, pl.DataFrame]
    match_candidates: pl.DataFrame
    stats: dict = field(default_factory=dict)
    quality: list[q.QualityResult] = field(default_factory=list)


def build_categories(courses: pl.DataFrame) -> pl.DataFrame:
    domains = courses.select(slug=pl.col("domain")).drop_nulls().unique().with_columns(parent_slug=pl.lit(None, pl.String))
    subs = (courses.select(slug=pl.col("subdomain"), parent_slug=pl.col("domain"))
            .drop_nulls().unique())
    cats = pl.concat([domains, subs]).sort("parent_slug", "slug", nulls_last=False)
    return cats.with_columns(name=pl.col("slug").map_elements(category_name, return_dtype=pl.String))


def fuzzy_candidates(unmatched: list[str], catalog: list[str]) -> pl.DataFrame:
    rows = []
    for rid in sorted(unmatched):
        best = difflib.get_close_matches(rid, catalog, n=1, cutoff=FUZZY_CUTOFF)
        if best:
            score = difflib.SequenceMatcher(None, rid, best[0]).ratio()
            rows.append({"review_course_id": rid, "candidate_slug": best[0], "similarity": round(score, 3)})
    return pl.DataFrame(rows, schema={"review_course_id": pl.String, "candidate_slug": pl.String,
                                      "similarity": pl.Float64})


def integrate(cc: CleanCourses, reviews: pl.DataFrame) -> Processed:
    stats: dict = {}
    courses = cc.courses
    catalog = set(courses["slug"].to_list())
    aliases = load_mapping("course_slug_aliases.csv", "review_course_id", "catalog_slug")
    bad_aliases = {k: v for k, v in aliases.items() if v not in catalog}
    aliases = {k: v for k, v in aliases.items() if v in catalog}

    reviews = reviews.with_columns(
        course_slug=pl.when(pl.col("course_id").is_in(list(catalog))).then(pl.col("course_id"))
        .otherwise(pl.col("course_id").replace_strict(aliases, default=None, return_dtype=pl.String)),
    ).with_columns(
        match_method=pl.when(pl.col("course_id").is_in(list(catalog))).then(pl.lit("exact"))
        .when(pl.col("course_slug").is_not_null()).then(pl.lit("alias"))
        .otherwise(None),
    ).rename({"course_id": "source_course_id"})

    unmatched_ids = reviews.filter(pl.col("course_slug").is_null())["source_course_id"].unique().to_list()
    candidates = fuzzy_candidates(unmatched_ids, sorted(catalog))

    matched = reviews.filter(pl.col("course_slug").is_not_null())
    stats.update({
        "review_course_ids": reviews["source_course_id"].n_unique(),
        "matched_course_ids": matched["source_course_id"].n_unique(),
        "reviews_total": reviews.height,
        "reviews_matched": matched.height,
        "reviews_matched_by_alias": int((reviews["match_method"] == "alias").sum()),
        "catalog_courses_with_reviews": matched["course_slug"].n_unique(),
        "fuzzy_candidates_for_review": candidates.height,
        "invalid_aliases_ignored": len(bad_aliases),
    })

    categories = build_categories(courses)
    tables = {
        "courses": courses,
        "course_skills": cc.skills,
        "categories": categories,
        "reviews": reviews,
    }

    s, d = "integrate", "reviews"
    match_share = matched.height / max(reviews.height, 1)
    checks = [
        q.bounded("review_match_share", match_share, min_value=0.5, stage=s, dataset=d,
                  column="course_slug", details={"matched": matched.height, "total": reviews.height}),
        q.share_matching(matched, "course_slug", pl.col("course_slug").is_in(list(catalog)), 1.0,
                         check="referential_integrity", stage=s, dataset=d),
        q.share_matching(cc.skills, "slug", pl.col("slug").is_in(list(catalog)), 1.0,
                         check="referential_integrity", stage=s, dataset="course_skills"),
        q.unique(categories, ["parent_slug", "slug"], stage=s, dataset="categories"),
        q.metric("fuzzy_candidates_for_review", candidates.height, stage=s, dataset=d),
    ]
    return Processed(tables, candidates, stats, checks)
