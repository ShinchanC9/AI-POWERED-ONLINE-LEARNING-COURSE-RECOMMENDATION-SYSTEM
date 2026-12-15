"""Usage metrics for recommendations and LLM features: counts and latency only, never the query text."""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Connection


def log_event(conn: Connection, user, kind: str, *, retrieval: str, explanation_source: str, n_results: int,
              latency_ms: int) -> None:
    conn.execute(text("""
        INSERT INTO recommendation_events (user_id, kind, retrieval, explanation_source, n_results, latency_ms)
        VALUES (:u, :k, :r, :e, :n, :l)"""),
                 {"u": user.id if user else None, "k": kind, "r": retrieval, "e": explanation_source,
                  "n": n_results, "l": latency_ms})


def log_recommendation(conn: Connection, user, kind: str, out: dict) -> None:
    m = out["meta"]
    log_event(conn, user, kind, retrieval=m["retrieval"], explanation_source=m["explanation_source"],
              n_results=len(out["items"]), latency_ms=m["latency_ms"])
