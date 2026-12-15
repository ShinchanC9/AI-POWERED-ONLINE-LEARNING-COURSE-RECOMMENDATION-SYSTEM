"""Liveness/readiness probe. Reports component state without internal details."""
from __future__ import annotations

from fastapi import APIRouter, Request, Response
from sqlalchemy import text

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health")
def health(request: Request, response: Response) -> dict:
    try:
        with request.app.state.engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        db = "ok"
    except Exception:  # noqa: BLE001
        db = "unavailable"
        response.status_code = 503
    rec = request.app.state.recommender
    return {"status": "ok" if db == "ok" else "degraded", "database": db,
            "retrieval": rec.retrieval_mode, "courses_indexed": len(rec.signals),
            "llm": "available" if request.app.state.llm.provider.available() else "unavailable",
            "explanations": "llm_with_template_fallback"}
