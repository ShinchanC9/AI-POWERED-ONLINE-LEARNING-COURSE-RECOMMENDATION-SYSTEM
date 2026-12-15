"""Grounding facts: the only information the LLM receives.

Facts are built server-side from the database and the ranker (never from the
client). Each fact set also yields the numbers and names an answer may mention,
which ``llm.validate`` uses to reject invented details.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

ASPECT_NAMES = {
    "instructor": "instructor",
    "explanations": "clarity of explanations",
    "content": "course content",
    "assignments": "assignments and quizzes",
    "pace_difficulty": "pace and difficulty",
    "practical_value": "practical value",
    "platform_technical": "platform and technical issues",
    "certificate_cost": "certificate and cost",
    "workload": "workload",
}

_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_DELIMS = re.compile(r"<<<|>>>|```")
NUMBER = re.compile(r"(?<![A-Za-z])\d+(?:[.,]\d+)*(?:\s?%)?")


def sanitize(text: str, limit: int) -> str:
    """Untrusted text (learner request, review excerpts): strip control characters and our
    prompt delimiters, collapse whitespace, cap the length."""
    text = _DELIMS.sub(" ", _CONTROL.sub(" ", text))
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def pct(x: float | None) -> int | None:
    return None if x is None else int(round(100 * x))


def numbers_in(text: str) -> set[float]:
    out = set()
    for m in NUMBER.findall(text):
        try:
            out.add(float(m.rstrip("% ").replace(",", "")))
        except ValueError:
            pass
    return out


@dataclass(frozen=True)
class AspectFact:
    aspect: str
    mentions: int
    share_positive: float
    share_negative: float

    @property
    def label(self) -> str:
        return ASPECT_NAMES.get(self.aspect, self.aspect.replace("_", " "))

    def render(self) -> str:
        return f"{self.label} ({pct(self.share_positive)}% positive, {pct(self.share_negative)}% negative)"

    def numbers(self) -> set[float]:
        return {float(pct(self.share_positive)), float(pct(self.share_negative))}


# ----------------------------------------------------------------- recommendation explanations
@dataclass(frozen=True)
class CourseFacts:
    id: str                         # "C1", "C2", ... in ranked order
    slug: str
    title: str
    provider: str
    level: str | None
    rating: float | None
    n_reviews: int
    share_positive: float | None
    matched_skills: tuple[str, ...]
    other_skills: tuple[str, ...]
    aspects: tuple[AspectFact, ...]
    fallback: str                   # template explanation used when the LLM output is rejected
    fit: str = "related"            # server-computed from the ranker: "strong" | "good" | "related"
    level_relation: str = "not compared"   # "matches your level" | "above your level" | ...

    def render(self) -> str:
        parts = [f'{self.id}: title "{self.title}"', f"provider {self.provider}",
                 f"fit with the request: {self.fit}",
                 f"level {self.level or 'not specified'} ({self.level_relation})"]
        if self.rating is not None:
            parts.append(f"catalogue rating {self.rating:.1f} out of 5")
        if self.n_reviews >= 10 and self.share_positive is not None:
            parts.append(f"{self.n_reviews} learner reviews analysed, {pct(self.share_positive)}% positive")
        else:
            parts.append("too few learner reviews to analyse")
        parts.append("skills matching the request: " + (", ".join(self.matched_skills) or "none listed"))
        if self.other_skills:
            parts.append("other listed skills: " + ", ".join(self.other_skills))
        if self.aspects:
            parts.append("review themes: " + "; ".join(a.render() for a in self.aspects))
        return "; ".join(parts)

    def allowed_numbers(self) -> set[float]:
        nums = {5.0}
        if self.rating is not None:
            nums.add(round(self.rating, 1))
        if self.n_reviews >= 10 and self.share_positive is not None:
            nums |= {float(self.n_reviews), float(pct(self.share_positive))}
        for a in self.aspects:
            nums |= a.numbers()
        for s in (self.title, self.provider, *self.matched_skills, *self.other_skills):
            nums |= numbers_in(s)
        return nums

    def names(self) -> set[str]:
        return {self.title, self.provider, *self.matched_skills, *self.other_skills}


@dataclass(frozen=True)
class ExplainRequest:
    query: str
    level: str | None
    courses: tuple[CourseFacts, ...]

    def allowed_numbers(self) -> set[float]:
        return numbers_in(self.query)


# ----------------------------------------------------------------- review summaries
@dataclass(frozen=True)
class ReviewSnippet:
    id: str                         # "R1", ...
    review_key: str
    text: str
    stars: int
    label: str                      # active sentiment model label


@dataclass(frozen=True)
class ReviewFacts:
    slug: str
    title: str
    n_reviews: int
    share_positive: float | None
    share_neutral: float | None
    share_negative: float | None
    aspects: tuple[AspectFact, ...]
    snippets: tuple[ReviewSnippet, ...] = field(default_factory=tuple)

    def stats_line(self) -> str:
        s = f"{self.n_reviews} reviews analysed"
        if self.share_positive is not None:
            s += (f": {pct(self.share_positive)}% positive, {pct(self.share_neutral)}% neutral, "
                  f"{pct(self.share_negative)}% negative (sentiment model)")
        return s

    def allowed_numbers(self) -> set[float]:
        nums = {5.0, float(self.n_reviews)}
        for x in (self.share_positive, self.share_neutral, self.share_negative):
            if x is not None:
                nums.add(float(pct(x)))
        for a in self.aspects:
            nums |= a.numbers()
        return nums | numbers_in(self.title)
