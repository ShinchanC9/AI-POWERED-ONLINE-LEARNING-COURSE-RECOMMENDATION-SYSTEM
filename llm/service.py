"""LLM orchestration with validation, caching and template fallback.

The service never fails a user request because of the LLM: provider errors,
timeouts, invalid JSON and rejected text all degrade to the deterministic
template output, and the response says which source each text came from.
"""
from __future__ import annotations

import hashlib
import logging
import threading
import time
from collections import OrderedDict

from llm.grounding import ExplainRequest, ReviewFacts, pct
from llm.prompts import (EXPLAIN_SCHEMA, EXPLAIN_SYSTEM, PROMPT_VERSION, REVIEW_SCHEMA, REVIEW_SYSTEM,
                         explain_user, review_user)
from llm.provider import LLMError, LLMProvider
from llm.validate import validate_explanations, validate_review_summary

log = logging.getLogger("llm.service")


class _LRU:
    def __init__(self, size: int) -> None:
        self.size = size
        self._d: OrderedDict[str, dict] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: str) -> dict | None:
        with self._lock:
            if key in self._d:
                self._d.move_to_end(key)
                return self._d[key]
        return None

    def put(self, key: str, value: dict) -> None:
        with self._lock:
            self._d[key] = value
            self._d.move_to_end(key)
            while len(self._d) > self.size:
                self._d.popitem(last=False)


def _key(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()


class LLMService:
    def __init__(self, provider: LLMProvider, cache_size: int = 256, retries: int = 1) -> None:
        self.provider = provider
        self.retries = retries
        self._cache = _LRU(cache_size)

    def status(self) -> dict:
        return {"provider": self.provider.name, "model": self.provider.model,
                "available": self.provider.available(), "prompt_version": PROMPT_VERSION}

    def _generate(self, system: str, user: str, schema: dict, max_tokens: int, validate):
        """Call the model (with one retry on unusable output); return (validation, meta)."""
        meta = {"model": self.provider.model, "attempts": 0, "latency_ms": 0, "prompt_tokens": 0,
                "output_tokens": 0, "error": None}
        result = None
        for attempt in range(1 + self.retries):
            meta["attempts"] = attempt + 1
            try:
                r = self.provider.chat(system, user, schema=schema, max_tokens=max_tokens)
            except LLMError as exc:
                meta["error"] = type(exc).__name__
                return None, meta
            meta["latency_ms"] += r.latency_ms
            meta["prompt_tokens"] += r.prompt_tokens
            meta["output_tokens"] += r.output_tokens
            result = validate(r.text)
            if "invalid_json" not in result.issues.get("response", []):
                break
        return result, meta

    # ------------------------------------------------------------ recommendation explanations
    def explain(self, req: ExplainRequest, *, use_cache: bool = True) -> dict:
        user = explain_user(req)
        key = _key("explain", PROMPT_VERSION, self.provider.model, user)
        if use_cache and (hit := self._cache.get(key)):
            return {**hit, "cached": True}
        t0 = time.perf_counter()
        v, meta = self._generate(EXPLAIN_SYSTEM, user, EXPLAIN_SCHEMA, 120 + 90 * len(req.courses),
                                 lambda text: validate_explanations(text, req))
        items, n_llm = [], 0
        for c in req.courses:
            text = v.explanations.get(c.id) if v else None
            n_llm += text is not None
            items.append({"slug": c.slug, "explanation": text or c.fallback,
                          "source": "llm" if text else "template"})
        source = "template" if n_llm == 0 else "llm" if n_llm == len(req.courses) else "mixed"
        out = {"summary": v.summary if v else None, "items": items, "explanation_source": source,
               "issues": v.issues if v else {"response": [meta["error"] or "unavailable"]},
               "llm": meta, "latency_ms": int((time.perf_counter() - t0) * 1000), "cached": False}
        if v is not None and meta["error"] is None:      # never cache outages
            self._cache.put(key, out)
        log.info("explain source=%s accepted=%d/%d latency=%dms issues=%s", source, n_llm, len(req.courses),
                 out["latency_ms"], {k: v for k, v in out["issues"].items()})
        return out

    # ------------------------------------------------------------ review summaries
    def summarize_reviews(self, facts: ReviewFacts, *, use_cache: bool = True) -> dict:
        user = review_user(facts)
        key = _key("reviews", PROMPT_VERSION, self.provider.model, user)
        if use_cache and (hit := self._cache.get(key)):
            return {**hit, "cached": True}
        t0 = time.perf_counter()
        v, meta = self._generate(REVIEW_SYSTEM, user, REVIEW_SCHEMA, 450,
                                 lambda text: validate_review_summary(text, facts))
        fallback = template_review_summary(facts)
        if v is None or (v.overview is None and not v.strengths and not v.concerns):
            out = {**fallback, "source": "template",
                   "issues": v.issues if v else {"response": [meta["error"] or "unavailable"]}}
        else:
            out = {"overview": v.overview or fallback["overview"], "strengths": v.strengths,
                   "concerns": v.concerns,
                   "source": "llm" if v.overview else "mixed", "issues": v.issues}
        used = {e for p in out["strengths"] + out["concerns"] for e in p.get("evidence", [])}
        out["evidence"] = [{"id": s.id, "text": s.text, "stars": s.stars, "sentiment": s.label}
                           for s in facts.snippets if s.id in used]
        out.update(llm=meta, latency_ms=int((time.perf_counter() - t0) * 1000), cached=False,
                   n_reviews=facts.n_reviews)
        if v is not None and meta["error"] is None:
            self._cache.put(key, out)
        log.info("review summary %s source=%s latency=%dms", facts.slug, out["source"], out["latency_ms"])
        return out


def template_review_summary(f: ReviewFacts) -> dict:
    """Deterministic summary from the aggregate statistics (no LLM)."""
    overview = f.stats_line() + "."
    ranked = sorted(f.aspects, key=lambda a: -a.mentions)
    good = [a for a in ranked if a.share_positive >= 0.8][:2]
    bad = sorted((a for a in ranked if a.share_negative >= 0.1), key=lambda a: -a.share_negative)[:2]
    if good:
        overview += " Most-discussed positive themes: " + ", ".join(a.label for a in good) + "."
    strengths = [{"point": f"{pct(a.share_positive)}% of comments about the {a.label} are positive.",
                  "evidence": []} for a in good]
    concerns = [{"point": f"{pct(a.share_negative)}% of comments about the {a.label} are negative.",
                 "evidence": []} for a in bad]
    return {"overview": overview, "strengths": strengths, "concerns": concerns}
