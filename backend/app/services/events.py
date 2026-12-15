"""Usage metrics for recommendations: counts and latency only, never the query text."""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Connection


def log_recommendation(conn: Connection, user, kind: str, out: dict) -> None:
    m = out["meta"]
    conn.execute(text("""
        INSERT INTO recommendation_events (user_id, kind, retrieval, explanation_source, n_results, latency_ms)
        VALUES (:u, :k, :r, :e, :n, :l)"""),
                 {"u": user.id if user else None, "k": kind, "r": m["retrieval"],
                  "e": m["explanation_source"], "n": len(out["items"]), "l": m["latency_ms"]})
