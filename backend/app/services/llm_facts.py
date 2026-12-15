"""Build LLM grounding facts from the database (retrieval step of the RAG flow).

Only server-side data enters a prompt: catalogue fields, ranker outputs, aggregate
review statistics and a deterministic sample of real review excerpts.
"""
from __future__ import annotations

from sqlalchemy.engine import Connection

from backend.app.db import one, rows
from llm.grounding import AspectFact, CourseFacts, ExplainRequest, ReviewFacts, ReviewSnippet, sanitize
from ml.ranking import LEVEL_NAMES

ASPECTS_SQL = """
SELECT c.slug, a.aspect, a.mentions, a.share_positive::float AS share_positive,
       a.share_negative::float AS share_negative
FROM course_aspects a JOIN courses c ON c.id = a.course_id
JOIN ml_models m ON m.version = a.model_version AND m.is_active AND m.component = 'themes'
WHERE c.slug = ANY(:slugs) AND a.mentions >= :min_mentions
ORDER BY c.slug, a.mentions DESC
"""

MIN_REVIEWS_FOR_SUMMARY = 5
EXCERPT_CHARS = (60, 700)          # long enough to carry an opinion, short enough for the context window


def _aspects(conn: Connection, slugs: list[str], per_course: int, min_mentions: int) -> dict[str, list[AspectFact]]:
    out: dict[str, list[AspectFact]] = {}
    for r in rows(conn, ASPECTS_SQL, slugs=slugs, min_mentions=min_mentions):
        lst = out.setdefault(r["slug"], [])
        if len(lst) < per_course:
            lst.append(AspectFact(r["aspect"], r["mentions"], r["share_positive"], r["share_negative"]))
    return out


def fit_label(relevance: float, has_matched_skills: bool) -> str:
    """Fit strength from the ranker's relative relevance (1.0 = best candidate for this request)."""
    if relevance >= 0.85 and has_matched_skills:
        return "strong (covers skills named in the request)"
    if relevance >= 0.7 or has_matched_skills:
        return "good"
    return "related (partial match)"


def level_relation(course_rank: int | None, course_level: str | None, user_level: int | None) -> str:
    if user_level is None:
        return "learner gave no level"
    if course_rank is None:
        return ("Coursera label 'Conversant' is not ranked against Beginner/Intermediate/Advanced; do not "
                "call it above or below the learner's level") if course_level == "Conversant" else "level not stated"
    if course_rank == user_level:
        return "matches the learner's level"
    return "above the learner's level" if course_rank > user_level else "below the learner's level"


def explain_request(conn: Connection, rec, query: str, level: int | None, slugs: list[str]) -> ExplainRequest:
    ranked = rec.rank_given(conn, query, slugs, level=level)
    aspects = _aspects(conn, [r.slug for r in ranked], per_course=3, min_mentions=10)
    courses = []
    for i, r in enumerate(ranked, start=1):
        sig = rec.signals[r.slug]
        provider = one(conn, "SELECT provider FROM courses WHERE slug = :s", s=r.slug)["provider"]
        courses.append(CourseFacts(
            id=f"C{i}", slug=r.slug, title=sig.title, provider=provider, level=sig.difficulty,
            rating=sig.rating, n_reviews=sig.n_reviews, share_positive=sig.share_positive,
            matched_skills=tuple(r.matched_skills),
            other_skills=tuple(s for s in sig.skills if s not in r.matched_skills)[:6],
            aspects=tuple(aspects.get(r.slug, [])),
            fallback=". ".join(r.reasons) + ".",
            fit=fit_label(r.components["relevance"], bool(r.matched_skills)),
            level_relation=level_relation(sig.difficulty_rank, sig.difficulty, level)))
    return ExplainRequest(query=query, level=LEVEL_NAMES.get(level) if level else None, courses=tuple(courses))


SNIPPETS_SQL = """
WITH pool AS (
    SELECT r.review_key, r.text, r.rating, s.label,
           row_number() OVER (PARTITION BY s.label = 'positive' ORDER BY md5(r.review_key)) AS n
    FROM reviews r
    JOIN courses c ON c.id = r.course_id
    JOIN review_sentiment s ON s.review_key = r.review_key
    JOIN ml_models m ON m.version = s.model_version AND m.is_active AND m.component = 'sentiment'
    WHERE c.slug = :slug AND r.language = 'en' AND NOT r.is_label_conflict AND NOT r.has_markup
      AND r.char_len BETWEEN :min_chars AND :max_chars
)
SELECT review_key, text, rating, label FROM pool WHERE n <= :per_side
ORDER BY label = 'positive' DESC, n
"""


def review_facts(conn: Connection, slug: str, per_side: int = 6) -> ReviewFacts | None:
    """Statistics plus a deterministic sample (hash order) of positive and non-positive excerpts."""
    st = one(conn, """
        SELECT c.title, cs.n_reviews::int AS n_reviews, cs.share_positive::float AS share_positive,
               cs.share_neutral::float AS share_neutral, cs.share_negative::float AS share_negative
        FROM courses c JOIN course_sentiment cs ON cs.course_id = c.id WHERE c.slug = :s""", s=slug)
    if st is None or st["n_reviews"] < MIN_REVIEWS_FOR_SUMMARY:
        return None
    data = rows(conn, SNIPPETS_SQL, slug=slug, per_side=per_side, min_chars=EXCERPT_CHARS[0],
                max_chars=EXCERPT_CHARS[1])
    snippets = tuple(ReviewSnippet(id=f"R{i}", review_key=d["review_key"], text=sanitize(d["text"], 400),
                                   stars=d["rating"], label=d["label"]) for i, d in enumerate(data, start=1))
    if not snippets:
        return None
    return ReviewFacts(slug=slug, title=st["title"], n_reviews=st["n_reviews"], share_positive=st["share_positive"],
                       share_neutral=st["share_neutral"], share_negative=st["share_negative"],
                       aspects=tuple(_aspects(conn, [slug], per_course=5, min_mentions=5).get(slug, [])),
                       snippets=snippets)
