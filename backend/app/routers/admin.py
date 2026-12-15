"""Administration (admin role only): data pipeline runs and quality, models, users, audit log."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from sqlalchemy import text
from sqlalchemy.engine import Connection

from backend.app.db import one, rows, scalar
from backend.app.deps import CurrentUser, get_conn, rate_limit, require_admin
from backend.app.routers.auth import audit
from backend.app.schemas import AdminUserOut, AdminUserPatch

router = APIRouter(prefix="/api/admin", tags=["admin"],
                   dependencies=[Depends(require_admin), Depends(rate_limit("default"))])

RUN_ID = r"^[0-9]{8}T[0-9]{6}Z-[0-9a-f]{4}$"


@router.get("/overview")
def overview(request: Request, conn: Connection = Depends(get_conn)) -> dict:
    since = datetime.now(UTC) - timedelta(days=7)
    st = request.app.state.recommender.status()
    return {
        "users": rows(conn, "SELECT role, is_active, count(*)::int AS n FROM users GROUP BY 1, 2 ORDER BY 1, 2"),
        "active_sessions": scalar(conn, "SELECT count(*) FROM user_sessions WHERE expires_at > now()"),
        "saved_courses": scalar(conn, "SELECT count(*) FROM saved_courses"),
        "recommendations_7d": rows(conn, """
            SELECT kind, retrieval, explanation_source, count(*)::int AS n,
                   round(avg(latency_ms))::int AS avg_latency_ms,
                   percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms)::int AS p95_latency_ms
            FROM recommendation_events WHERE at >= :since GROUP BY 1, 2, 3 ORDER BY n DESC""", since=since),
        "latest_run": one(conn, """SELECT run_id, status, started_at, finished_at, published, stats
                                   FROM pipeline_runs ORDER BY started_at DESC LIMIT 1"""),
        "recommender": {"retrieval": st.retrieval, "sentiment_source": st.sentiment_source,
                        "courses": st.courses, "load_error": st.error},
        "llm": request.app.state.llm.status(),
    }


@router.get("/pipeline/runs")
def pipeline_runs(conn: Connection = Depends(get_conn), limit: int = Query(20, ge=1, le=100)) -> list[dict]:
    return rows(conn, """
        SELECT r.run_id, r.status, r.started_at, r.finished_at, r.code_version, r.published, r.error,
               r.stats,
               (SELECT count(*) FROM data_quality_results q WHERE q.run_id = r.run_id AND NOT q.passed
                  AND q.severity = 'error')::int AS failed_errors,
               (SELECT count(*) FROM data_quality_results q WHERE q.run_id = r.run_id AND NOT q.passed
                  AND q.severity = 'warning')::int AS warnings
        FROM pipeline_runs r ORDER BY r.started_at DESC LIMIT :n""", n=limit)


@router.get("/pipeline/runs/{run_id}")
def pipeline_run(run_id: str = Path(pattern=RUN_ID), conn: Connection = Depends(get_conn)) -> dict:
    run = one(conn, "SELECT * FROM pipeline_runs WHERE run_id = :r", r=run_id)
    if run is None:
        raise HTTPException(404, "Run not found")
    run["stages"] = rows(conn, """SELECT stage, status, started_at, finished_at, duration_ms, rows_in, rows_out,
                                         rows_rejected, details, error
                                  FROM pipeline_stage_runs WHERE run_id = :r ORDER BY id""", r=run_id)
    run["quality"] = rows(conn, """SELECT stage, dataset, check_name, column_name, metric, threshold, passed,
                                          severity, details
                                   FROM data_quality_results WHERE run_id = :r
                                   ORDER BY passed, severity, stage, dataset, check_name""", r=run_id)
    run["sources"] = rows(conn, """SELECT s.key, s.title, s.license, s.url, v.sha256, v.archive_bytes, v.ingested_at
                                   FROM dataset_versions v JOIN dataset_sources s ON s.id = v.source_id
                                   ORDER BY v.ingested_at DESC""")
    return run


@router.get("/models")
def models(conn: Connection = Depends(get_conn)) -> list[dict]:
    return rows(conn, """SELECT version, component, approach, data_run_id, metrics, params, is_active,
                                created_at, published_at
                         FROM ml_models ORDER BY component, published_at DESC""")


@router.get("/users", response_model=list[AdminUserOut])
def users(conn: Connection = Depends(get_conn), q: str | None = Query(None, max_length=100),
          page: int = Query(1, ge=1, le=1000), page_size: int = Query(25, ge=1, le=100)) -> list[dict]:
    pattern = "%" + (q or "").replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_").lower() + "%"
    return rows(conn, """
        SELECT u.id, u.email, u.display_name, u.role, u.is_active, u.created_at, u.last_login_at,
               (SELECT count(*) FROM saved_courses s WHERE s.user_id = u.id)::int AS saved_courses
        FROM users u WHERE u.email LIKE :p OR lower(u.display_name) LIKE :p
        ORDER BY u.created_at DESC LIMIT :lim OFFSET :off""",
                p=pattern, lim=page_size, off=(page - 1) * page_size)


@router.patch("/users/{user_id}", response_model=AdminUserOut)
def update_user(body: AdminUserPatch, user_id: int = Path(ge=1), conn: Connection = Depends(get_conn),
                admin: CurrentUser = Depends(require_admin)) -> dict:
    if user_id == admin.id:
        raise HTTPException(409, "Administrators cannot change their own role or status")
    target = one(conn, "SELECT id, role, is_active FROM users WHERE id = :id FOR UPDATE", id=user_id)
    if target is None:
        raise HTTPException(404, "User not found")
    changes = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None}
    if changes:
        sets = ", ".join(f"{k} = :{k}" for k in changes)          # keys from a fixed two-field model
        conn.execute(text(f"UPDATE users SET {sets} WHERE id = :id"), {**changes, "id": user_id})
        if changes.get("is_active") is False or "role" in changes:
            # Privilege changes take effect immediately: end the user's sessions.
            conn.execute(text("DELETE FROM user_sessions WHERE user_id = :id"), {"id": user_id})
        audit(conn, "admin.user_updated", admin.id, user_id,
              before={k: target[k] for k in changes}, after=changes)
    return one(conn, """
        SELECT u.id, u.email, u.display_name, u.role, u.is_active, u.created_at, u.last_login_at,
               (SELECT count(*) FROM saved_courses s WHERE s.user_id = u.id)::int AS saved_courses
        FROM users u WHERE u.id = :id""", id=user_id)


@router.get("/audit")
def audit_log(conn: Connection = Depends(get_conn), page: int = Query(1, ge=1, le=1000),
              page_size: int = Query(50, ge=1, le=200)) -> list[dict]:
    return rows(conn, """
        SELECT a.id, a.at, a.event, a.actor_id, actor.email AS actor_email, a.target_id, a.details
        FROM audit_log a LEFT JOIN users actor ON actor.id = a.actor_id
        ORDER BY a.at DESC, a.id DESC LIMIT :lim OFFSET :off""", lim=page_size, off=(page - 1) * page_size)


@router.post("/recommender/reload")
def reload_recommender(request: Request, conn: Connection = Depends(get_conn),
                       admin: CurrentUser = Depends(require_admin)) -> dict:
    """Re-read ranking signals after the pipeline or a model publish (no restart needed)."""
    rec = request.app.state.recommender
    rec.refresh_signals(request.app.state.engine)
    request.app.state.analytics_cache = None
    audit(conn, "admin.recommender_reloaded", admin.id)
    st = rec.status()
    return {"retrieval": st.retrieval, "sentiment_source": st.sentiment_source, "courses": st.courses}
