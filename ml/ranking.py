"""Hybrid ranking: content relevance + course quality + review sentiment + level match.

No collaborative signal is used: the datasets contain no user-course interactions
(see docs/DATA_PROFILE.md). All inputs are measured values from the processed
data; explanations only state facts present in those inputs, so they are safe to
show when the LLM is unavailable and can be checked against the database.
"""
from __future__ import annotations

from dataclasses import dataclass, field

LEVEL_NAMES = {1: "Beginner", 2: "Intermediate", 3: "Advanced"}


@dataclass(frozen=True)
class Weights:
    relevance: float = 0.70
    quality: float = 0.15
    sentiment: float = 0.10
    level: float = 0.05


@dataclass(frozen=True)
class CourseSignals:
    slug: str
    title: str
    rating: float | None = None            # catalogue rating (1-5), None if not calibrated
    n_reviews: int = 0
    avg_stars: float | None = None         # mean star label of linked reviews
    share_positive: float | None = None    # from the active sentiment model (or star labels)
    share_negative: float | None = None
    difficulty: str | None = None
    difficulty_rank: int | None = None
    skills: tuple[str, ...] = ()


@dataclass
class Ranked:
    slug: str
    score: float
    components: dict
    reasons: list[str] = field(default_factory=list)
    matched_skills: list[str] = field(default_factory=list)


# ------------------------------------------------------------------ component scores (0..1)

def quality_score(sig: CourseSignals, prior_mean: float, prior_weight: float = 20.0) -> float:
    """Bayesian-adjusted star average, falling back to the catalogue rating.

    Few reviews -> pulled towards the global mean, so a course with two 5-star
    reviews does not outrank a course with 500 reviews averaging 4.8.
    """
    if sig.n_reviews and sig.avg_stars is not None:
        stars = (sig.n_reviews * sig.avg_stars + prior_weight * prior_mean) / (sig.n_reviews + prior_weight)
    elif sig.rating is not None:
        stars = sig.rating
    else:
        stars = prior_mean
    return min(max((stars - 1.0) / 4.0, 0.0), 1.0)


def sentiment_score(sig: CourseSignals, prior_weight: float = 20.0) -> float:
    """Net sentiment (positive - negative share), shrunk to neutral for few reviews; mapped to 0..1."""
    if not sig.n_reviews or sig.share_positive is None or sig.share_negative is None:
        return 0.5
    net = (sig.share_positive - sig.share_negative) * sig.n_reviews / (sig.n_reviews + prior_weight)
    return (net + 1.0) / 2.0


def level_score(course_rank: int | None, user_level: int | None) -> float:
    if user_level is None or course_rank is None:
        return 0.5
    return {0: 1.0, 1: 0.5}.get(abs(course_rank - user_level), 0.0)


# Words too common in this catalogue's skill names to justify a "covers what you asked" claim on their own
# ("data" alone would match "Big Data", "Missing Data", "Data Model" for any data-related request).
GENERIC_SKILL_WORDS = {"data", "analysis", "management", "development", "design", "science", "skills",
                       "general", "basic", "basics", "introduction", "advanced", "applied", "theory", "systems"}


def matched_skills(query_terms: set[str], skills: tuple[str, ...], limit: int = 5) -> list[str]:
    """Course skills the user's request mentions (case-insensitive): either every word of the
    skill appears in the request, or they share at least one specific (non-generic) word."""
    out = []
    for s in skills:
        words = {w for w in s.casefold().replace("-", " ").split() if len(w) > 2}
        shared = words & query_terms
        if words and (words <= query_terms or shared - GENERIC_SKILL_WORDS):
            out.append(s)
        if len(out) >= limit:
            break
    return out


def query_terms(text: str) -> set[str]:
    import re
    stop = {"the", "and", "for", "with", "want", "learn", "learning", "course", "courses", "about", "how",
            "into", "from", "that", "this", "like", "would", "need", "get", "better", "become", "skills"}
    return {w for w in re.findall(r"[a-z0-9+#]+", text.casefold()) if len(w) > 2 and w not in stop}


# ------------------------------------------------------------------ ranking

def rank(candidates: list[tuple[str, float]], signals: dict[str, CourseSignals], *, query: str = "",
         user_level: int | None = None, exclude: set[str] | frozenset = frozenset(),
         weights: Weights = Weights(), prior_mean: float = 4.5, k: int = 10,
         min_relative_relevance: float = 0.5) -> list[Ranked]:
    """Re-rank retrieval candidates.

    candidates: (slug, raw relevance) from the retrieval index, best first.
    Candidates below ``min_relative_relevance`` x best relevance are dropped, so a
    highly rated but off-topic course can never be recommended.
    """
    cands = [(s, r) for s, r in candidates if s in signals and s not in exclude]
    if not cands:
        return []
    top = max(r for _, r in cands)
    if top <= 0:
        return []
    terms = query_terms(query)
    out: list[Ranked] = []
    for slug, raw in cands:
        rel = raw / top
        if rel < min_relative_relevance:
            continue
        sig = signals[slug]
        comp = {"relevance": round(rel, 4), "quality": round(quality_score(sig, prior_mean), 4),
                "sentiment": round(sentiment_score(sig), 4), "level": round(level_score(sig.difficulty_rank, user_level), 4)}
        score = (weights.relevance * comp["relevance"] + weights.quality * comp["quality"]
                 + weights.sentiment * comp["sentiment"] + weights.level * comp["level"])
        skills = matched_skills(terms, sig.skills)
        out.append(Ranked(slug, round(score, 4), comp, explain(sig, comp, skills, user_level), skills))
    out.sort(key=lambda r: (-r.score, r.slug))
    return out[:k]


def explain(sig: CourseSignals, comp: dict, skills: list[str], user_level: int | None) -> list[str]:
    """Factual, template-based reasons (used directly when the LLM is unavailable)."""
    reasons = []
    if skills:
        reasons.append("Covers skills you asked about: " + ", ".join(skills[:4]))
    elif comp["relevance"] >= 0.9:
        reasons.append("One of the closest matches to your request by course content")
    else:
        reasons.append("Course content is related to your request")
    if sig.rating is not None:
        reasons.append(f"Rated {sig.rating:.1f}/5 on Coursera")
    if sig.n_reviews >= 10 and sig.share_positive is not None:
        reasons.append(f"{sig.share_positive:.0%} of {sig.n_reviews} analysed learner reviews are positive")
    if user_level is not None and sig.difficulty_rank is not None:
        if sig.difficulty_rank == user_level:
            reasons.append(f"{sig.difficulty} level matches your selected level")
        elif sig.difficulty_rank > user_level:
            reasons.append(f"{sig.difficulty} level - above your selected level")
    return reasons
