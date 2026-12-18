"""Review and catalogue analytics (aggregates only; cached because they scan all reviews)."""
from __future__ import annotations

import threading
import time

from fastapi import APIRouter, Depends, HTTPException, Path, Request
from sqlalchemy.engine import Connection

from backend.app.db import one, rows
from backend.app.deps import get_conn, rate_limit
from backend.app.schemas import SLUG_PATTERN
from backend.app.services.catalog import review_summary

router = APIRouter(prefix="/api/analytics", tags=["analytics"], dependencies=[Depends(rate_limit("default"))])

CACHE_SECONDS = 600
_lock = threading.Lock()

BIGDATA_TABLES = ("domain_sentiment", "provider_summary", "skill_summary", "domain_difficulty", "review_length_by_star")
TOP_PROVIDERS = 15
MIN_PROVIDER_COURSES = 3
TOP_SKILLS = 20


def overview_data(conn: Connection) -> dict:
    totals = one(conn, """
        SELECT (SELECT count(*) FROM courses WHERE is_active)                    AS courses,
               (SELECT count(DISTINCT provider) FROM courses WHERE is_active)    AS providers,
               (SELECT count(*) FROM reviews)                                    AS reviews,
               (SELECT count(*) FROM reviews WHERE course_id IS NOT NULL)        AS linked_reviews,
               (SELECT count(*) FROM course_review_stats)                        AS courses_with_reviews,
               (SELECT count(*) FROM skills)                                     AS skills""")
    stars = rows(conn, "SELECT rating AS stars, count(*)::int AS n FROM reviews GROUP BY 1 ORDER BY 1")
    star_sent = rows(conn, "SELECT star_sentiment AS label, count(*)::int AS n FROM reviews GROUP BY 1 ORDER BY 1")
    model = one(conn, "SELECT version, metrics FROM ml_models WHERE component = 'sentiment' AND is_active")
    model_sent = rows(conn, """
        SELECT s.label, count(*)::int AS n FROM review_sentiment s
        JOIN ml_models m ON m.version = s.model_version AND m.is_active AND m.component = 'sentiment'
        GROUP BY 1 ORDER BY 1""")
    agreement = one(conn, """
        SELECT avg((s.label = r.star_sentiment)::int)::float AS agreement FROM review_sentiment s
        JOIN ml_models m ON m.version = s.model_version AND m.is_active AND m.component = 'sentiment'
        JOIN reviews r ON r.review_key = s.review_key""")
    aspects = rows(conn, """
        SELECT a.aspect, sum(a.mentions)::int AS mentions, count(*)::int AS courses,
               (sum(a.share_positive * a.mentions) / sum(a.mentions))::float AS share_positive,
               (sum(a.share_negative * a.mentions) / sum(a.mentions))::float AS share_negative
        FROM course_aspects a
        JOIN ml_models m ON m.version = a.model_version AND m.is_active AND m.component = 'themes'
        GROUP BY 1 ORDER BY mentions DESC""")
    domains = rows(conn, """
        SELECT d.slug, d.name, count(c.id)::int AS courses, round(avg(c.rating), 2)::float AS avg_rating,
               coalesce(sum(st.n_reviews), 0)::int AS reviews
        FROM categories d JOIN categories k ON k.parent_id = d.id
        JOIN courses c ON c.category_id = k.id AND c.is_active
        LEFT JOIN course_review_stats st ON st.course_id = c.id
        GROUP BY d.slug, d.name ORDER BY courses DESC""")
    levels = rows(conn, """SELECT coalesce(difficulty, 'Not specified') AS level, count(*)::int AS n,
                                  round(avg(rating), 2)::float AS avg_rating
                           FROM courses WHERE is_active GROUP BY 1 ORDER BY n DESC""")
    languages = rows(conn, "SELECT language, count(*)::int AS n FROM reviews GROUP BY 1 ORDER BY n DESC LIMIT 8")
    top_rated = rows(conn, """
        SELECT c.slug, c.title, c.provider, st.n_reviews::int AS n_reviews,
               st.avg_stars::float AS avg_stars, cs.share_positive::float AS share_positive
        FROM courses c JOIN course_review_stats st ON st.course_id = c.id
        LEFT JOIN course_sentiment cs ON cs.course_id = c.id
        WHERE c.is_active AND st.n_reviews >= 200
        ORDER BY cs.share_positive DESC NULLS LAST, st.n_reviews DESC LIMIT 10""")
    metrics = (model or {}).get("metrics") or {}
    return {
        "totals": totals, "review_stars": stars, "star_sentiment": star_sent,
        "model_sentiment": {"version": model["version"] if model else None, "distribution": model_sent,
                            "agreement_with_stars": agreement["agreement"] if agreement else None,
                            "test_macro_f1": metrics.get("macro_f1")},
        "aspects": aspects, "domains": domains, "levels": levels, "languages": languages,
        "most_positive_courses": top_rated,
    }


@router.get("/overview")
def overview(request: Request, conn: Connection = Depends(get_conn)) -> dict:
    st = request.app.state
    with _lock:
        cached = getattr(st, "analytics_cache", None)
        if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
            return cached[1]
    data = overview_data(conn)
    with _lock:
        st.analytics_cache = (time.monotonic(), data)
    return data


def bigdata_data(conn: Connection) -> dict:
    """Reports published by the Hive/Spark pipeline into the analytics schema (read-only)."""
    present = one(conn, "SELECT bool_and(to_regclass('analytics.' || t) IS NOT NULL) AS ok FROM unnest(CAST(:t AS text[])) AS t",
                  t=list(BIGDATA_TABLES))
    latest = one(conn, "SELECT spark_run_id, max(published_at) AS published_at FROM analytics.publish_log "
                       "GROUP BY spark_run_id ORDER BY max(published_at) DESC LIMIT 1")
    if not (present and present["ok"]) or latest is None:
        return {"available": False}
    tables = rows(conn, "SELECT table_name, row_count::int AS rows, engine FROM analytics.publish_log "
                        "WHERE spark_run_id = :r ORDER BY table_name", r=latest["spark_run_id"])
    domains = rows(conn, """
        SELECT domain_slug, domain, courses::int AS courses, courses_with_reviews::int AS courses_with_reviews,
               reviews::int AS reviews, round(avg_stars::numeric, 2)::float AS avg_stars,
               round(star_positive_share, 4)::float AS star_positive_share,
               round(model_positive_share, 4)::float AS model_positive_share,
               round(label_agreement, 4)::float AS label_agreement
        FROM analytics.domain_sentiment ORDER BY reviews DESC, domain_slug""")
    difficulty = rows(conn, """
        SELECT domain_slug, domain, difficulty, difficulty_rank::int AS difficulty_rank, courses::int AS courses,
               rated_courses::int AS rated_courses, round(avg_course_rating::numeric, 2)::float AS avg_course_rating
        FROM analytics.domain_difficulty ORDER BY domain, difficulty_rank""")
    lengths = rows(conn, """
        SELECT stars, reviews::int AS reviews, round(avg_chars::numeric, 1)::float AS avg_chars,
               round(median_chars::numeric, 1)::float AS median_chars, round(short_share, 4)::float AS short_share,
               round(english_share, 4)::float AS english_share,
               round(label_conflict_share, 4)::float AS label_conflict_share
        FROM analytics.review_length_by_star ORDER BY stars""")
    providers = rows(conn, """
        SELECT provider, courses::int AS courses, domains::int AS domains, reviews::int AS reviews,
               round(avg_course_rating::numeric, 2)::float AS avg_course_rating,
               round(avg_stars::numeric, 2)::float AS avg_stars,
               round(star_positive_share::numeric, 4)::float AS star_positive_share
        FROM analytics.provider_summary WHERE courses >= :m ORDER BY reviews DESC, provider LIMIT :n""",
                     m=MIN_PROVIDER_COURSES, n=TOP_PROVIDERS)
    skills = rows(conn, """
        SELECT skill, courses::int AS courses, domains::int AS domains, providers::int AS providers,
               round(avg_course_rating::numeric, 2)::float AS avg_course_rating, reviews::int AS reviews
        FROM analytics.skill_summary ORDER BY courses DESC, skill LIMIT :n""", n=TOP_SKILLS)
    return {"available": True, "run": {"spark_run_id": latest["spark_run_id"], "published_at": latest["published_at"],
                                       "tables": tables},
            "min_provider_courses": MIN_PROVIDER_COURSES,
            "domain_sentiment": domains, "domain_difficulty": difficulty, "review_length_by_star": lengths,
            "top_providers": providers, "top_skills": skills}


@router.get("/bigdata")
def bigdata(request: Request, conn: Connection = Depends(get_conn)) -> dict:
    st = request.app.state
    with _lock:
        cached = getattr(st, "bigdata_cache", None)
        if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
            return cached[1]
    data = bigdata_data(conn)
    if data["available"]:                      # an unpublished state is cheap and must show up as soon as it changes
        with _lock:
            st.bigdata_cache = (time.monotonic(), data)
    return data


@router.get("/courses/{slug}")
def course_analytics(slug: str = Path(pattern=SLUG_PATTERN), conn: Connection = Depends(get_conn)) -> dict:
    if one(conn, "SELECT 1 AS x FROM courses WHERE slug = :s", s=slug) is None:
        raise HTTPException(404, "Course not found")
    return review_summary(conn, slug)
