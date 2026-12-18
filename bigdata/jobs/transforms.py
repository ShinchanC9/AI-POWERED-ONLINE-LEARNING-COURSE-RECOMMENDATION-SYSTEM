"""Row-level rules of the existing pipeline, for Spark workers (standard library only).

These are the parts of pipeline/clean_courses.py, clean_reviews.py and language.py that are
not plain column expressions. The YARN workers do not have the Windows project environment
(Polars), so the rules are restated here; tests/bigdata/test_jobs_transforms.py runs both
versions on every real input value and requires identical results.
"""
from __future__ import annotations

import re

REPLACEMENT_CHAR = "�"

# Java regular expressions used by Spark's regexp_replace. (?U) makes \s and \b follow Unicode,
# as the Rust regex engine behind Polars does by default.
INVISIBLE_RE = r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200d\u2060\ufeff]"
WHITESPACE_RUN_RE = r"(?U)\s+"
EDGE_WHITESPACE_RE = r"(?U)^\s+|\s+$"
REPAIR_RULES_JAVA: list[tuple[str, str]] = [
    (r"(?U)([A-Za-z])\x{FFFD}(s|ll|re|ve|t|d|m)\b", "$1'$2"),   # you�ll -> you'll
    (r" \x{FFFD} ", " – "),                                     # "Part 2 � China" -> en dash
]
SLUG_FROM_URL_RE = r"/learn/([^/?#]+)"
MARKUP_RE = r"<[A-Za-z/][^>]*>"
INTEGER_RE = r"^-?[0-9]+$"

# Same constants as the pipeline (see the docstrings there for where they come from).
DOMAINS = frozenset({
    "arts-and-humanities", "business", "computer-science", "data-science", "health",
    "information-technology", "language-learning", "life-sciences", "math-and-logic",
    "personal-development", "physical-science-and-engineering", "social-sciences",
})
DIFFICULTY_RANK = {"Beginner": 1, "Intermediate": 2, "Advanced": 3}
NOT_CALIBRATED = "Not Calibrated"
STAR_SENTIMENT = {1: "negative", 2: "negative", 3: "neutral", 4: "positive", 5: "positive"}
SHORT_REVIEW_MAX_CHARS = 3
LANGUAGE_MIN_CHARS = 15
COURSE_URL_PREFIX = "https://www.coursera.org/learn/"

_SLUG_TOKEN = re.compile(r"^[a-z]+(?:-[a-z]+)*$")
_SMALL_WORDS = {"and", "of", "the", "for", "in"}


def parse_skills(raw: str | None) -> tuple[list[str], str | None, str | None]:
    """Skills (2+ spaces apart) and the trailing '<domain> [<subdomain>]' slugs."""
    if not raw or not raw.strip():
        return [], None, None
    segments = [s.strip() for s in re.split(r"\s{2,}", raw.strip()) if s.strip()]
    tokens = segments[-1].split(" ")
    domain = subdomain = None
    if len(tokens) >= 2 and tokens[-2] in DOMAINS and _SLUG_TOKEN.match(tokens[-1]):
        domain, subdomain, rest = tokens[-2], tokens[-1], tokens[:-2]
    elif tokens[-1] in DOMAINS:
        domain, rest = tokens[-1], tokens[:-1]
    else:
        rest = tokens
    segments[-1] = " ".join(rest).strip()
    skills: list[str] = []
    seen: set[str] = set()
    for seg in segments:
        key = seg.casefold()
        if seg and key not in seen:
            seen.add(key)
            skills.append(seg)
    return skills, domain, subdomain


def skill_rows(raw: str | None) -> list[tuple[str, int]]:
    """(skill, position) as the pipeline writes them, before the empty/duplicate filter."""
    skills, _, _ = parse_skills(raw)
    return [(s.replace(REPLACEMENT_CHAR, "").strip(), i) for i, s in enumerate(skills)]


def category_name(slug: str) -> str:
    words = slug.split("-")
    return " ".join(w if (i and w in _SMALL_WORDS) else w.capitalize() for i, w in enumerate(words))


_detector = None


def detect_languages(texts: list[str | None]) -> list[str]:
    """ISO 639-1 code per text, or 'und' for short/uncertain text (same settings as the pipeline)."""
    global _detector
    out = ["und"] * len(texts)
    idx = [i for i, t in enumerate(texts) if t and len(t) >= LANGUAGE_MIN_CHARS]
    if not idx:
        return out
    if _detector is None:   # built once per Python worker
        from lingua import LanguageDetectorBuilder
        _detector = (LanguageDetectorBuilder.from_all_languages().with_low_accuracy_mode()
                     .with_minimum_relative_distance(0.1).build())
    for i, lang in zip(idx, _detector.detect_languages_in_parallel_of([texts[i] for i in idx])):
        if lang is not None:
            out[i] = lang.iso_code_639_1.name.lower()
    return out
