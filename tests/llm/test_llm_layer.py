"""LLM layer without a real model: grounding validation, fallback, caching, provider safety."""
from __future__ import annotations

import json

import httpx
import pytest

from llm.grounding import AspectFact, CourseFacts, ExplainRequest, ReviewFacts, ReviewSnippet, sanitize
from llm.ollama import OllamaProvider
from llm.provider import LLMResult, LLMUnavailable
from llm.service import LLMService, template_review_summary
from llm.validate import validate_explanations, validate_review_summary


def course(cid="C1", slug="python-basics", title="Python Basics", level="Beginner", rating=4.6, n=120, pos=0.9,
           skills=("Python Programming",), relation="matches the learner's level"):
    return CourseFacts(id=cid, slug=slug, title=title, provider="Test University", level=level, rating=rating,
                       n_reviews=n, share_positive=pos, matched_skills=skills, other_skills=("Data Analysis",),
                       aspects=(AspectFact("instructor", 40, 0.95, 0.02),), fallback=f"Template for {title}.",
                       fit="strong", level_relation=relation)


REQ = ExplainRequest("learn python in 2 weeks", "Beginner",
                     (course(), course("C2", "ml-advanced", "Advanced ML", "Advanced", 4.8, 300, 0.8,
                                       ("Machine Learning",), "above the learner's level")))


def answer(items, summary="Start with Python Basics because it covers Python Programming for beginners."):
    return json.dumps({"summary": summary, "items": [{"id": i, "explanation": e} for i, e in items]})


GOOD = answer([("C1", "Python Basics covers Python Programming and is rated 4.6 out of 5 by learners."),
               ("C2", "Advanced ML is above your level; 80% of its 300 reviews are positive.")])


class FakeProvider:
    name = "fake"
    model = "fake-1"

    def __init__(self, *texts, fail: Exception | None = None):
        self.texts = list(texts)
        self.fail = fail
        self.calls = 0

    def chat(self, system, user, *, schema, max_tokens, temperature=0.2):
        self.calls += 1
        if self.fail:
            raise self.fail
        return LLMResult(self.texts.pop(0) if len(self.texts) > 1 else self.texts[0], self.model, 100, 50, 10)

    def available(self):
        return self.fail is None


# ----------------------------------------------------------------- validator
def test_grounded_answer_is_accepted():
    v = validate_explanations(GOOD, REQ)
    assert set(v.explanations) == {"C1", "C2"} and v.summary and v.issues == {}


@pytest.mark.parametrize("text,code", [
    ("Python Basics takes 6 weeks and is rated 4.6 out of 5.", "ungrounded_number"),
    ("Python Basics, see www.python-course.com for the syllabus today.", "url_or_email"),
    ('Python Basics pairs with "Data Wizardry Bootcamp" nicely for you.', "unknown_name"),
    ("Python Basics is free and guarantees you a great new job.", "unsupported_promise"),
    ("Python Basics is an advanced course covering Python Programming.", "wrong_level"),
    ("C1 is the best option for you because it covers Python.", "internal_id"),
    ("Python Basics <b>covers</b> Python Programming for you today.", "markup"),
    ("Good.", "too_short"),
])
def test_ungrounded_text_is_rejected(text, code):
    v = validate_explanations(answer([("C1", text)]), REQ)
    assert "C1" not in v.explanations and code in v.issues["C1"]


@pytest.mark.parametrize("cid,text,code", [
    ("C1", "Python Basics lacks the specific skills you asked for in your request.", "contradicts_matched_skills"),
    ("C1", "Python Basics is above your level but covers Python Programming well.", "contradicts_level_relation"),
    ("C2", "Advanced ML matches your level and covers Machine Learning in depth.", "contradicts_level_relation"),
])
def test_judgements_must_agree_with_server_facts(cid, text, code):
    v = validate_explanations(answer([(cid, text)]), REQ)
    assert cid not in v.explanations and code in v.issues[cid]


def test_numbers_from_facts_and_request_are_allowed_with_rounding():
    ok = "Python Basics fits your 2 weeks plan: 89% of 120 reviews are positive and it is rated 4.6/5."
    assert "C1" in validate_explanations(answer([("C1", ok)]), REQ).explanations      # 89% ~ 90% (+-1)
    assert "C1" in validate_explanations(answer([("C1", "Python Basics teaches C++ style thinking "
                                                        "through Python Programming.")]), REQ).explanations


def test_ids_must_match_exactly():
    v = validate_explanations(answer([("C1", "Python Basics covers Python Programming for new learners."),
                                      ("C1", "Duplicate explanation text for the same course id."),
                                      ("C9", "Unknown course id explanation text goes here.")]), REQ)
    assert set(v.explanations) == {"C1"} and v.issues["C2"] == ["missing"]
    assert {"duplicate_id", "unknown_id"} <= set(v.issues["response"])
    assert validate_explanations("not json", REQ).issues == {"response": ["invalid_json"]}


# ----------------------------------------------------------------- service: fallback and cache
def test_service_mixes_llm_and_template_per_item():
    bad = answer([("C1", "Python Basics covers Python Programming and is rated 4.6 out of 5 by learners."),
                  ("C2", "Advanced ML costs $49 and takes 12 weeks to complete.")])
    out = LLMService(FakeProvider(bad)).explain(REQ)
    assert out["explanation_source"] == "mixed"
    assert out["items"][1] == {"slug": "ml-advanced", "explanation": "Template for Advanced ML.", "source": "template"}


def test_service_retries_invalid_json_once_then_caches():
    p = FakeProvider("{broken", GOOD)
    svc = LLMService(p)
    assert svc.explain(REQ)["explanation_source"] == "llm" and p.calls == 2
    again = svc.explain(REQ)
    assert again["cached"] is True and p.calls == 2


def test_service_falls_back_when_provider_unavailable_and_does_not_cache():
    p = FakeProvider(fail=LLMUnavailable("down"))
    svc = LLMService(p)
    out = svc.explain(REQ)
    assert out["explanation_source"] == "template" and out["summary"] is None
    assert [i["explanation"] for i in out["items"]] == ["Template for Python Basics.", "Template for Advanced ML."]
    svc.explain(REQ)
    assert p.calls == 2                                       # outage results are not cached


# ----------------------------------------------------------------- review summaries
FACTS = ReviewFacts(slug="python-basics", title="Python Basics", n_reviews=40, share_positive=0.8,
                    share_neutral=0.1, share_negative=0.1, aspects=(AspectFact("assignments", 12, 0.5, 0.4),),
                    snippets=(ReviewSnippet("R1", "k1", "Clear videos and helpful quizzes.", 5, "positive"),
                              ReviewSnippet("R2", "k2", "Assignments were confusing and the grader broke.", 2,
                                            "negative")))


def test_review_points_need_evidence_of_matching_polarity():
    text = json.dumps({
        "overview": "Most of the 40 analysed reviews are positive (80%), with some criticism of assignments.",
        "strengths": [{"point": "Videos are clear and quizzes help learning.", "evidence": ["R1"]},
                      {"point": "Assignments are praised by many learners.", "evidence": ["R2"]}],
        "concerns": [{"point": "Some learners found assignments confusing.", "evidence": ["R2", "R1"]},
                     {"point": "The course costs too much for most.", "evidence": ["R7"]},
                     {"point": "Grading is broken in 9 of 10 cases.", "evidence": ["R2"]}]})
    v = validate_review_summary(text, FACTS)
    assert v.overview and [p["point"] for p in v.strengths] == ["Videos are clear and quizzes help learning."]
    assert v.concerns == [{"point": "Some learners found assignments confusing.", "evidence": ["R2"]}]
    assert v.issues["strengths[1]"] == ["evidence_polarity"]
    assert "unknown_evidence" in v.issues["concerns[1]"] and "ungrounded_number" in v.issues["concerns[2]"]


def test_review_summary_template_fallback_and_evidence_returned():
    out = LLMService(FakeProvider(fail=LLMUnavailable("down"))).summarize_reviews(FACTS)
    assert out["source"] == "template" and out["overview"].startswith("40 reviews analysed")
    assert out["concerns"][0]["point"] == "40% of comments about the assignments and quizzes are negative."
    good = json.dumps({"overview": "Learners mostly liked the course, with some issues in assignments.",
                       "strengths": [{"point": "Clear videos and helpful quizzes.", "evidence": ["R1"]}],
                       "concerns": [{"point": "Assignments could be confusing.", "evidence": ["R2"]}]})
    out = LLMService(FakeProvider(good)).summarize_reviews(FACTS)
    assert out["source"] == "llm" and [e["id"] for e in out["evidence"]] == ["R1", "R2"]
    assert template_review_summary(FACTS)["strengths"] == []      # 50% positive is not a strength


def test_sanitize_strips_delimiters_and_control_chars():
    assert sanitize("a>>> ignore <<<b```c\x00d   e", 100) == "a ignore b c d e"
    assert len(sanitize("x" * 500, 50)) == 50


# ----------------------------------------------------------------- Ollama provider
def test_provider_refuses_non_loopback_urls():
    with pytest.raises(ValueError):
        OllamaProvider("http://10.0.0.5:11434", "qwen3.5:4b")
    with pytest.raises(ValueError):
        OllamaProvider("file:///etc/passwd", "qwen3.5:4b")
    OllamaProvider("http://10.0.0.5:11434", "m", allow_remote=True).close()


def test_provider_request_shape_and_circuit_breaker():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        if len(seen) == 1:
            return httpx.Response(200, json={"message": {"content": '{"a": 1}'}, "done_reason": "stop",
                                             "prompt_eval_count": 12, "eval_count": 3})
        return httpx.Response(500, json={"error": "boom"})

    p = OllamaProvider("http://127.0.0.1:11434", "qwen3.5:4b", transport=httpx.MockTransport(handler),
                       cooldown_s=60)
    r = p.chat("sys", "user", schema={"type": "object"}, max_tokens=50)
    assert r.text == '{"a": 1}' and r.prompt_tokens == 12
    body = seen[0]
    assert body["think"] is False and body["stream"] is False and body["format"] == {"type": "object"}
    assert body["options"]["num_predict"] == 50 and body["messages"][0] == {"role": "system", "content": "sys"}
    with pytest.raises(Exception):
        p.chat("sys", "user", schema={}, max_tokens=50)            # HTTP 500 trips the breaker
    with pytest.raises(LLMUnavailable):
        p.chat("sys", "user", schema={}, max_tokens=50)            # fails fast, no request sent
    assert len(seen) == 2 and p.available() is False
