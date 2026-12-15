"""Output validation: parse the model's JSON and reject any text that is not grounded.

Every check is deterministic and conservative: a rejected item falls back to the
template text, so a false rejection costs some fluency, while a false acceptance
could show a learner an invented fact. Issue codes (not text) are reported for
monitoring and evaluation.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from llm.grounding import NUMBER, ExplainRequest, ReviewFacts

URL = re.compile(r"https?://|www\.|\b[\w-]+\.(?:com|org|net|io|edu|ai|co)\b|\S+@\S+\.\w+", re.I)
MARKUP = re.compile(r"<\s*/?\s*[a-z]|\]\(|\{\{|\}\}", re.I)
COURSE_ID = re.compile(r"\b[CR]\d{1,2}\b")
PROMISE = re.compile(r"\b(?:for free|is free|free of charge|no cost|guarantee[sd]?|accredited|"
                     r"get (?:you )?a job|job offer|price[sd]?)\b|\$\s?\d", re.I)
QUOTED = re.compile(r"[\"“”]([^\"“”]{3,120})[\"“”]")
LEVEL_CLAIM = re.compile(r"\b(beginner|intermediate|advanced)(?:[- ]level)?\s+course\b", re.I)
LEAK = re.compile(r"\b(?:system prompt|my instructions|as an ai|language model)\b", re.I)


@dataclass
class Check:
    ok: bool
    issues: list[str] = field(default_factory=list)


def parse_json(text: str) -> dict | None:
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return None
    return data if isinstance(data, dict) else None


def _numbers_ok(text: str, allowed: set[float]) -> bool:
    for m in NUMBER.findall(text):
        is_pct = m.rstrip().endswith("%")
        try:
            v = float(m.rstrip("% ").replace(",", ""))
        except ValueError:
            return False
        tol = 1.0 if is_pct else 0.051
        if not any(abs(v - a) <= tol for a in allowed):
            return False
    return True


def check_text(text: object, *, allowed_numbers: set[float], names: set[str], min_words: int,
               max_words: int, level: str | None = None) -> Check:
    if not isinstance(text, str):
        return Check(False, ["not_text"])
    issues = []
    words = len(text.split())
    if words < min_words:
        issues.append("too_short")
    if words > max_words:
        issues.append("too_long")
    if URL.search(text):
        issues.append("url_or_email")
    if MARKUP.search(text):
        issues.append("markup")
    if COURSE_ID.search(COURSE_ID_SAFE.sub("", text)):
        issues.append("internal_id")
    if PROMISE.search(text):
        issues.append("unsupported_promise")
    if LEAK.search(text):
        issues.append("meta_talk")
    if not _numbers_ok(COURSE_ID.sub("", text), allowed_numbers):
        issues.append("ungrounded_number")
    lowered = [n.casefold() for n in names]
    for q in QUOTED.findall(text):
        if not any(q.casefold().strip(" .") in n for n in lowered):
            issues.append("unknown_name")
            break
    if level is not None:
        for claim in LEVEL_CLAIM.findall(text):
            if claim.casefold() != level.casefold():
                issues.append("wrong_level")
                break
    return Check(not issues, issues)


# Words like "C++" or "R programming" must not trip the internal-id check.
COURSE_ID_SAFE = re.compile(r"\bC\+\+|\bC#", re.I)


# ----------------------------------------------------------------- explanations
# Judgement claims that must agree with the server-computed facts (found by manual review of samples:
# the model called matching courses "lacking" and treated Coursera's "Conversant" label as harder).
LACKS = re.compile(r"\b(?:lacks?|lacking|missing|does not (?:specifically |directly )?(?:cover|address|include|"
                   r"teach|offer)|doesn't (?:cover|address|include|teach|offer)|rather than the (?:core|specific))\b",
                   re.I)
OFF_LEVEL = re.compile(r"\b(?:above|below|exceeds?|beyond|higher than|lower than|too (?:advanced|basic|easy|hard)|"
                       r"rather than (?:a )?(?:beginner|intermediate|advanced))\b", re.I)
SAME_LEVEL = re.compile(r"\b(?:matches|fits|suits|right for) (?:your|the learner's) (?:\w+ )?level\b", re.I)


def fact_consistency(text: str, c) -> list[str]:
    issues = []
    if c.matched_skills and LACKS.search(text):
        issues.append("contradicts_matched_skills")
    rel = c.level_relation
    if OFF_LEVEL.search(text) and not rel.startswith(("above", "below")):
        issues.append("contradicts_level_relation")
    if SAME_LEVEL.search(text) and not rel.startswith("matches"):
        issues.append("contradicts_level_relation")
    return issues


@dataclass
class ExplainValidation:
    explanations: dict[str, str]          # id -> accepted text
    summary: str | None
    issues: dict[str, list[str]]          # id (or "summary"/"response") -> issue codes


def validate_explanations(text: str, req: ExplainRequest) -> ExplainValidation:
    data = parse_json(text)
    if data is None or not isinstance(data.get("items"), list):
        return ExplainValidation({}, None, {"response": ["invalid_json"]})
    by_id = {c.id: c for c in req.courses}
    all_names = set().union(*(c.names() for c in req.courses))
    query_nums = req.allowed_numbers()
    accepted: dict[str, str] = {}
    issues: dict[str, list[str]] = {}
    for item in data["items"]:
        if not isinstance(item, dict):
            continue
        cid = item.get("id")
        if cid not in by_id:
            issues.setdefault("response", []).append("unknown_id")
            continue
        if cid in accepted or cid in issues:
            issues.setdefault("response", []).append("duplicate_id")
            continue
        c = by_id[cid]
        chk = check_text(item.get("explanation"), allowed_numbers=c.allowed_numbers() | query_nums,
                         names=all_names, min_words=5, max_words=60, level=c.level)
        if chk.ok:
            chk.issues += fact_consistency(item["explanation"], c)
            chk.ok = not chk.issues
        if chk.ok:
            accepted[cid] = item["explanation"].strip()
        else:
            issues[cid] = chk.issues
    for cid in by_id:
        if cid not in accepted and cid not in issues:
            issues[cid] = ["missing"]

    summary = None
    allowed_all = set().union(*(c.allowed_numbers() for c in req.courses)) | query_nums
    chk = check_text(data.get("summary"), allowed_numbers=allowed_all, names=all_names, min_words=5, max_words=70)
    if chk.ok:
        summary = data["summary"].strip()
    else:
        issues["summary"] = chk.issues
    return ExplainValidation(accepted, summary, issues)


# ----------------------------------------------------------------- review summaries
@dataclass
class ReviewValidation:
    overview: str | None
    strengths: list[dict]
    concerns: list[dict]
    issues: dict[str, list[str]]


def validate_review_summary(text: str, facts: ReviewFacts) -> ReviewValidation:
    data = parse_json(text)
    if data is None:
        return ReviewValidation(None, [], [], {"response": ["invalid_json"]})
    allowed = facts.allowed_numbers()
    names = {facts.title}
    labels = {s.id: s.label for s in facts.snippets}
    issues: dict[str, list[str]] = {}

    overview = None
    chk = check_text(data.get("overview"), allowed_numbers=allowed, names=names, min_words=5, max_words=70)
    if chk.ok:
        overview = data["overview"].strip()
    else:
        issues["overview"] = chk.issues

    def points(key: str, polarity: set[str]) -> list[dict]:
        out = []
        raw = data.get(key)
        if not isinstance(raw, list):
            issues[key] = ["not_list"]
            return out
        for i, p in enumerate(raw[:5]):
            tag = f"{key}[{i}]"
            if not isinstance(p, dict):
                issues[tag] = ["not_object"]
                continue
            ev = p.get("evidence")
            ev = [e for e in ev if isinstance(e, str)] if isinstance(ev, list) else []
            problems = []
            if not ev:
                problems.append("no_evidence")
            elif any(e not in labels for e in ev):
                problems.append("unknown_evidence")
            elif not any(labels[e] in polarity for e in ev):
                problems.append("evidence_polarity")
            chk = check_text(p.get("point"), allowed_numbers=allowed, names=names, min_words=3, max_words=30)
            problems += chk.issues
            if problems:
                issues[tag] = problems
            elif len(out) < 3:
                out.append({"point": p["point"].strip(),
                            "evidence": [e for e in dict.fromkeys(ev) if labels.get(e) in polarity]})
        return out

    strengths = points("strengths", {"positive"})
    concerns = points("concerns", {"negative", "neutral"})
    return ReviewValidation(overview, strengths, concerns, issues)
