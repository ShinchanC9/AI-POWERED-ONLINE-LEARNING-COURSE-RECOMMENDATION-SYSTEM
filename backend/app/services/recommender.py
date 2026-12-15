"""Online recommendation service.

Retrieval (active artifact under artifacts/retrieval) produces candidates; the
hybrid ranker in ml.ranking orders them using measured signals from the
database. Nothing here is hard-coded: every result comes from the index and the
catalogue. If the retrieval artifact cannot be loaded, PostgreSQL full-text
search supplies candidates instead, so the feature degrades rather than fails.
"""
from __future__ import annotations

import logging
import os
import threading
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from sqlalchemy import Engine
from sqlalchemy.engine import Connection

from backend.app.db import rows, scalar
from ml.ranking import CourseSignals, Ranked, rank

log = logging.getLogger("course_api.recommender")

CANDIDATES = 100

SIGNALS_SQL = """
SELECT c.slug, c.title, c.rating::float AS rating, c.difficulty, c.difficulty_rank,
       coalesce(st.n_reviews, 0)::int AS n_reviews, st.avg_stars::float AS avg_stars,
       coalesce(cs.share_positive, st.share_positive)::float AS share_positive,
       coalesce(cs.share_negative, st.share_negative)::float AS share_negative,
       coalesce((SELECT array_agg(s.name ORDER BY k.position) FROM course_skills k
                 JOIN skills s ON s.id = k.skill_id WHERE k.course_id = c.id), '{}') AS skills
FROM courses c
LEFT JOIN course_review_stats st ON st.course_id = c.id
LEFT JOIN course_sentiment cs ON cs.course_id = c.id
WHERE c.is_active
"""

FULLTEXT_SQL = """
SELECT slug, ts_rank_cd(search_vector, q)::float AS score
FROM courses, websearch_to_tsquery('english', :q) q
WHERE is_active AND search_vector @@ q
ORDER BY score DESC, slug
LIMIT :n
"""


@dataclass
class Status:
    retrieval: str                 # active artifact version, or "fulltext_fallback"
    sentiment_source: str          # active sentiment model version, or "star_labels"
    courses: int
    error: str | None = None


class Recommender:
    def __init__(self, index=None, version: str | None = None, error: str | None = None) -> None:
        self.index = index
        self.version = version
        self.load_error = error
        self.signals: dict[str, CourseSignals] = {}
        self.prior_mean = 4.5
        self.sentiment_source = "star_labels"
        self._lock = threading.Lock()   # serialises the query encoder (not thread-safe on CPU)

    # ------------------------------------------------------------ loading
    @classmethod
    def from_artifacts(cls, artifacts_dir: Path, device: str = "cpu") -> "Recommender":
        active = artifacts_dir / "retrieval" / "ACTIVE"
        # Serve from the local model cache only: no network calls to the model hub at runtime.
        # (Must be set before huggingface_hub is first imported, which happens lazily below.)
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
        try:
            from ml.retrieval.index import CourseIndex

            version = active.read_text(encoding="utf-8").strip()
            index = CourseIndex.load(artifacts_dir / "retrieval" / version)
            if index.embeddings is not None:
                index.encoder(device)                 # load once at startup, not on first request
            log.info("retrieval index %s loaded (%d courses)", version, len(index.slugs))
            return cls(index, version)
        except Exception as exc:  # noqa: BLE001 - any load failure means "use the fallback"
            log.warning("retrieval index unavailable, using full-text fallback: %s", exc)
            return cls(error=type(exc).__name__)

    def refresh_signals(self, engine: Engine) -> None:
        with engine.connect() as conn:
            data = rows(conn, SIGNALS_SQL)
            self.prior_mean = float(scalar(conn, "SELECT avg(rating) FROM reviews WHERE course_id IS NOT NULL")
                                    or 4.5)
            self.sentiment_source = scalar(
                conn, "SELECT version FROM ml_models WHERE component = 'sentiment' AND is_active") or "star_labels"
        self.signals = {d["slug"]: CourseSignals(
            slug=d["slug"], title=d["title"], rating=d["rating"], n_reviews=d["n_reviews"],
            avg_stars=d["avg_stars"], share_positive=d["share_positive"], share_negative=d["share_negative"],
            difficulty=d["difficulty"], difficulty_rank=d["difficulty_rank"], skills=tuple(d["skills"]),
        ) for d in data}
        log.info("ranking signals loaded for %d courses", len(self.signals))

    def status(self) -> Status:
        return Status(self.version or "fulltext_fallback", self.sentiment_source, len(self.signals),
                      self.load_error)

    @property
    def retrieval_mode(self) -> str:
        return "index" if self.index is not None else "fulltext_fallback"

    # ------------------------------------------------------------ candidates
    def _top(self, scores: np.ndarray, n: int = CANDIDATES) -> list[tuple[str, float]]:
        n = min(n, len(scores))
        part = np.argpartition(-scores, n - 1)[:n]
        part = part[np.argsort(-scores[part])]
        return [(self.index.slugs[i], float(scores[i])) for i in part]

    def query_candidates(self, conn: Connection, query: str) -> list[tuple[str, float]]:
        if self.index is not None:
            with self._lock:
                scores = self.index.scores(query)
            return self._top(scores)
        return [(r["slug"], r["score"]) for r in rows(conn, FULLTEXT_SQL, q=query, n=CANDIDATES)]

    # ------------------------------------------------------------ public API
    def recommend(self, conn: Connection, query: str, *, level: int | None, k: int,
                  exclude: set[str] = frozenset()) -> list[Ranked]:
        return rank(self.query_candidates(conn, query), self.signals, query=query, user_level=level,
                    exclude=exclude, prior_mean=self.prior_mean, k=k)

    def rank_given(self, conn: Connection, query: str, slugs: list[str], *, level: int | None) -> list[Ranked]:
        """Score and order a given set of courses for a query (used to ground LLM explanations:
        the same ranker and template reasons the user saw, recomputed server-side)."""
        slugs = [s for s in dict.fromkeys(slugs) if s in self.signals]
        if not slugs:
            return []
        if self.index is not None:
            pos = {s: i for i, s in enumerate(self.index.slugs)}
            with self._lock:
                scores = self.index.scores(query)
            cands = [(s, max(float(scores[pos[s]]), 1e-6) if s in pos else 1e-6) for s in slugs]
        else:
            ft = {r["slug"]: r["score"] for r in rows(conn, FULLTEXT_SQL, q=query, n=CANDIDATES)}
            cands = [(s, max(ft.get(s, 0.0), 1e-6)) for s in slugs]
        return rank(cands, self.signals, query=query, user_level=level, prior_mean=self.prior_mean,
                    k=len(cands), min_relative_relevance=0.0)

    def similar(self, slug: str, *, k: int) -> list[Ranked] | None:
        """Courses similar to one course; None when no index is loaded or the slug is unknown."""
        if self.index is None or slug not in self.signals or slug not in self.index.slugs:
            return None
        cands = self._top(self.index.item_scores(slug), CANDIDATES + 1)
        sig = self.signals[slug]
        ranked = rank(cands, self.signals, query=" ".join(sig.skills), exclude={slug},
                      prior_mean=self.prior_mean, k=k)
        for r in ranked:
            r.reasons[0] = (f"Shares skills with {sig.title}: " + ", ".join(r.matched_skills[:4])
                            if r.matched_skills else f"Content is similar to {sig.title}")
        return ranked

    def personal(self, conn: Connection, *, saved: list[str], interests: list[str], level: int | None,
                 k: int) -> list[Ranked]:
        """Profile-based ranking from the user's saved courses and stated interests."""
        saved = [s for s in saved if s in self.signals]
        query = ", ".join(interests)
        if self.index is None:
            return self.recommend(conn, query, level=level, k=k, exclude=set(saved)) if query else []

        profile = np.zeros(len(self.index.slugs), dtype=np.float32)
        per_saved: dict[str, np.ndarray] = {}
        for s in saved[-20:]:
            if s in self.index.slugs:
                per_saved[s] = self.index.item_scores(s)
                profile += per_saved[s] / len(saved[-20:])
        if query:
            with self._lock:
                q = self.index.scores(query)
            profile = q if not per_saved else 0.5 * profile + 0.5 * q
        if not per_saved and not query:
            return []

        terms_query = query or " ".join(t for s in per_saved for t in self.signals[s].skills[:5])
        ranked = rank(self._top(profile), self.signals, query=terms_query, user_level=level,
                      exclude=set(saved), prior_mean=self.prior_mean, k=k)
        # Grounded "because you saved X": the saved course this result is closest to.
        idx = {s: i for i, s in enumerate(self.index.slugs)}
        for r in ranked:
            if per_saved and r.slug in idx:
                best = max(per_saved, key=lambda s: per_saved[s][idx[r.slug]])
                r.reasons.insert(0, f"Similar to {self.signals[best].title}, which you saved")
        return ranked
