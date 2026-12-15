"""Learner dashboard data: profile preferences and saved courses."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Path, Response
from sqlalchemy import text
from sqlalchemy.engine import Connection

from backend.app.db import one, rows
from backend.app.deps import CurrentUser, get_conn, rate_limit, require_user
from backend.app.schemas import SLUG_PATTERN, ProfileIn, UserOut
from backend.app.services.catalog import CARD_COLUMNS, CARD_JOINS

router = APIRouter(prefix="/api/me", tags=["me"], dependencies=[Depends(rate_limit("default"))])

MAX_SAVED = 200


@router.patch("", response_model=UserOut)
def update_profile(body: ProfileIn, user: CurrentUser = Depends(require_user),
                   conn: Connection = Depends(get_conn)) -> dict:
    changes = body.model_dump(exclude_unset=True)
    for field in ("display_name", "interests"):          # NOT NULL columns; only preferred_level may be cleared
        if field in changes and changes[field] in (None, ""):
            raise HTTPException(422, f"{field} must not be null or empty")
    # Column names come from the validated model's fixed field set, never from the client.
    allowed = {"display_name", "preferred_level", "interests"}
    sets = [f"{k} = :{k}" for k in changes if k in allowed]
    if sets:
        conn.execute(text(f"UPDATE users SET {', '.join(sets)} WHERE id = :id"), {**changes, "id": user.id})
    return one(conn, "SELECT id, email, display_name, role, preferred_level, interests FROM users WHERE id = :id",
               id=user.id)


@router.get("/saved")
def list_saved(user: CurrentUser = Depends(require_user), conn: Connection = Depends(get_conn)) -> list[dict]:
    return rows(conn, f"""
        SELECT {CARD_COLUMNS}, s.created_at AS saved_at
        FROM saved_courses s JOIN courses c ON c.id = s.course_id {CARD_JOINS}
        WHERE s.user_id = :u ORDER BY s.created_at DESC""", u=user.id)


@router.put("/saved/{slug}", status_code=204)
def save(slug: str = Path(pattern=SLUG_PATTERN), user: CurrentUser = Depends(require_user),
         conn: Connection = Depends(get_conn)) -> Response:
    course = one(conn, "SELECT id FROM courses WHERE slug = :s AND is_active", s=slug)
    if course is None:
        raise HTTPException(404, "Course not found")
    n = conn.execute(text("SELECT count(*) FROM saved_courses WHERE user_id = :u"), {"u": user.id}).scalar()
    if n >= MAX_SAVED:
        raise HTTPException(409, f"You can save at most {MAX_SAVED} courses")
    conn.execute(text("INSERT INTO saved_courses (user_id, course_id) VALUES (:u, :c) ON CONFLICT DO NOTHING"),
                 {"u": user.id, "c": course["id"]})
    return Response(status_code=204)


@router.delete("/saved/{slug}", status_code=204)
def unsave(slug: str = Path(pattern=SLUG_PATTERN), user: CurrentUser = Depends(require_user),
           conn: Connection = Depends(get_conn)) -> Response:
    conn.execute(text("DELETE FROM saved_courses s USING courses c "
                      "WHERE c.id = s.course_id AND s.user_id = :u AND c.slug = :s"), {"u": user.id, "s": slug})
    return Response(status_code=204)
