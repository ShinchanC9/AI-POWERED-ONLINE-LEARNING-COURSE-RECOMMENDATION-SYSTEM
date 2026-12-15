"""Turn ranked results into API responses (course cards + grounded template explanations)."""
from __future__ import annotations

import time

from sqlalchemy.engine import Connection

from backend.app.services.catalog import cards_by_slug
from ml.ranking import Ranked


def present(conn: Connection, rec, ranked: list[Ranked], t0: float) -> dict:
    cards = cards_by_slug(conn, [r.slug for r in ranked])
    items = [{"course": cards[r.slug], "score": r.score, "components": r.components,
              "reasons": r.reasons, "matched_skills": r.matched_skills}
             for r in ranked if r.slug in cards]
    return {"items": items, "meta": {
        "retrieval": rec.retrieval_mode,
        "retrieval_version": rec.version,
        "sentiment_source": rec.sentiment_source,
        "explanation_source": "template",
        "latency_ms": int((time.perf_counter() - t0) * 1000),
    }}
