"""Course discovery: search/filter, detail, reviews, similar courses, categories."""
from __future__ import annotations

import time
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from sqlalchemy.engine import Connection

from backend.app.db import scalar
from backend.app.deps import CurrentUser, get_conn, optional_user, rate_limit
from backend.app.schemas import SLUG_PATTERN
from backend.app.services import catalog
from backend.app.services.events import log_recommendation
from backend.app.services.present import present

router = APIRouter(prefix="/api", tags=["courses"], dependencies=[Depends(rate_limit("default"))])

CAT_PATTERN = r"^[a-z]+(-[a-z]+)*$"


def _slug_path():
    return Path(pattern=SLUG_PATTERN)   # a fresh FieldInfo per parameter (FastAPI must not share them)


@router.get("/courses")
def list_courses(conn: Connection = Depends(get_conn),
                 q: str | None = Query(None, min_length=1, max_length=200),
                 domain: str | None = Query(None, pattern=CAT_PATTERN, max_length=80),
                 category: str | None = Query(None, pattern=CAT_PATTERN, max_length=80),
                 level: Literal["Beginner", "Intermediate", "Advanced", "Conversant"] | None = None,
                 min_rating: float | None = Query(None, ge=1, le=5),
                 sort: Literal["relevance", "rating", "reviews", "title"] = "relevance",
                 page: int = Query(1, ge=1, le=500), page_size: int = Query(20, ge=1, le=50)) -> dict:
    q = q.strip() if q else None
    return catalog.search_courses(conn, q=q or None, domain=domain, category=category, level=level,
                                  min_rating=min_rating, sort=sort, page=page, page_size=page_size)


@router.get("/categories")
def list_categories(conn: Connection = Depends(get_conn)) -> list[dict]:
    return catalog.categories(conn)


@router.get("/courses/{slug}")
def get_course(slug: str = _slug_path(), conn: Connection = Depends(get_conn),
               user: CurrentUser | None = Depends(optional_user)) -> dict:
    c = catalog.course_detail(conn, slug)
    if c is None:
        raise HTTPException(404, "Course not found")
    c["saved"] = user is not None and scalar(
        conn, "SELECT count(*) FROM saved_courses s JOIN courses c ON c.id = s.course_id "
              "WHERE s.user_id = :u AND c.slug = :s", u=user.id, s=slug) > 0
    return c


@router.get("/courses/{slug}/reviews")
def get_reviews(slug: str = _slug_path(), conn: Connection = Depends(get_conn),
                sentiment: Literal["negative", "neutral", "positive"] | None = None,
                page: int = Query(1, ge=1, le=1000), page_size: int = Query(10, ge=1, le=50)) -> dict:
    if catalog.cards_by_slug(conn, [slug]) == {}:
        raise HTTPException(404, "Course not found")
    return catalog.course_reviews(conn, slug, sentiment=sentiment, page=page, page_size=page_size)


@router.get("/courses/{slug}/similar")
def similar(request: Request, slug: str = _slug_path(), k: int = Query(6, ge=1, le=20),
            conn: Connection = Depends(get_conn), user: CurrentUser | None = Depends(optional_user)) -> dict:
    rec = request.app.state.recommender
    t0 = time.perf_counter()
    ranked = rec.similar(slug, k=k)
    if ranked is None:
        if not catalog.cards_by_slug(conn, [slug]):
            raise HTTPException(404, "Course not found")
        ranked = []
    out = present(conn, rec, ranked, t0)
    log_recommendation(conn, user, "similar", out)
    return out
