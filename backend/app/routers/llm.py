"""LLM-backed features: grounded recommendation explanations and review summaries.

The database transaction that gathers facts is closed before the (slow) model
call, so a queued LLM request never holds a database connection.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Path, Request

from backend.app.db import one
from backend.app.deps import CurrentUser, optional_user, rate_limit
from backend.app.schemas import SLUG_PATTERN, ExplainIn
from backend.app.services.events import log_event
from backend.app.services.llm_facts import explain_request, review_facts

router = APIRouter(prefix="/api", tags=["llm"])


def _validation(issues: dict) -> dict:
    """Issue codes only (never model text) - shown for transparency and monitoring."""
    return {"rejected": sorted(k for k in issues if k not in ("response",)),
            "codes": sorted({c for v in issues.values() for c in v})}


@router.get("/llm/status")
def llm_status(request: Request) -> dict:
    s = request.app.state.llm.status()
    return {"available": s["available"], "model": s["model"] if s["available"] else None,
            "fallback": "template"}


@router.post("/recommendations/explain", dependencies=[Depends(rate_limit("llm"))])
def explain(body: ExplainIn, request: Request, user: CurrentUser | None = Depends(optional_user)) -> dict:
    st = request.app.state
    level = body.level if body.level is not None else (user.preferred_level if user else None)
    with st.engine.begin() as conn:
        req = explain_request(conn, st.recommender, body.query, level, body.slugs)
    if not req.courses:
        raise HTTPException(404, "None of the given courses exist")
    out = st.llm.explain(req)
    meta = {"explanation_source": out["explanation_source"], "model": out["llm"]["model"],
            "latency_ms": out["latency_ms"], "cached": out["cached"], "validation": _validation(out["issues"])}
    with st.engine.begin() as conn:
        log_event(conn, user, "explain", retrieval=st.recommender.retrieval_mode,
                  explanation_source=out["explanation_source"], n_results=len(out["items"]),
                  latency_ms=out["latency_ms"])
    return {"summary": out["summary"], "items": out["items"], "meta": meta}


@router.get("/courses/{slug}/review-summary", dependencies=[Depends(rate_limit("llm"))])
def review_summary(request: Request, slug: str = Path(pattern=SLUG_PATTERN),
                   user: CurrentUser | None = Depends(optional_user)) -> dict:
    st = request.app.state
    with st.engine.begin() as conn:
        if one(conn, "SELECT 1 AS x FROM courses WHERE slug = :s", s=slug) is None:
            raise HTTPException(404, "Course not found")
        facts = review_facts(conn, slug)
    if facts is None:
        return {"available": False, "reason": "Not enough analysed reviews for this course"}
    out = st.llm.summarize_reviews(facts)
    with st.engine.begin() as conn:
        log_event(conn, user, "review_summary", retrieval="reviews", explanation_source=out["source"],
                  n_results=len(out["strengths"]) + len(out["concerns"]), latency_ms=out["latency_ms"])
    return {"available": True, "overview": out["overview"], "strengths": out["strengths"],
            "concerns": out["concerns"], "evidence": out["evidence"],
            "meta": {"source": out["source"], "model": out["llm"]["model"], "latency_ms": out["latency_ms"],
                     "cached": out["cached"], "n_reviews": out["n_reviews"], "excerpts_considered": len(facts.snippets),
                     "validation": _validation(out["issues"])}}
