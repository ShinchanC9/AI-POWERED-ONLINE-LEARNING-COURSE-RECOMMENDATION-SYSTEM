"""AI recommendations: free-text requests (public) and personal recommendations (signed-in)."""
from __future__ import annotations

import time

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.engine import Connection

from backend.app.db import rows
from backend.app.deps import CurrentUser, get_conn, optional_user, rate_limit, require_user
from backend.app.schemas import RecommendationsOut, RecommendIn
from backend.app.services.events import log_recommendation
from backend.app.services.present import present

router = APIRouter(prefix="/api", tags=["recommendations"])


def saved_slugs(conn: Connection, user_id: int) -> list[str]:
    return [r["slug"] for r in rows(conn, """
        SELECT c.slug FROM saved_courses s JOIN courses c ON c.id = s.course_id
        WHERE s.user_id = :u ORDER BY s.created_at""", u=user_id)]


@router.post("/recommendations", response_model=RecommendationsOut,
             dependencies=[Depends(rate_limit("recommend"))])
def recommend(body: RecommendIn, request: Request, conn: Connection = Depends(get_conn),
              user: CurrentUser | None = Depends(optional_user)) -> dict:
    rec = request.app.state.recommender
    t0 = time.perf_counter()
    level = body.level if body.level is not None else (user.preferred_level if user else None)
    exclude = set(saved_slugs(conn, user.id)) if user and body.exclude_saved else set()
    ranked = rec.recommend(conn, body.query, level=level, k=body.k, exclude=exclude)
    out = present(conn, rec, ranked, t0)
    log_recommendation(conn, user, "query", out)
    return out


@router.get("/me/recommendations", response_model=RecommendationsOut,
            dependencies=[Depends(rate_limit("recommend"))])
def personal(request: Request, k: int = Query(10, ge=1, le=20), conn: Connection = Depends(get_conn),
             user: CurrentUser = Depends(require_user)) -> dict:
    rec = request.app.state.recommender
    t0 = time.perf_counter()
    ranked = rec.personal(conn, saved=saved_slugs(conn, user.id), interests=user.interests,
                          level=user.preferred_level, k=k)
    out = present(conn, rec, ranked, t0)
    log_recommendation(conn, user, "personal", out)
    return out
