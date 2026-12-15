"""LLM endpoints with a fake provider: facts come from the server, outputs are validated,
and every failure mode degrades to template text."""
from __future__ import annotations

import json
import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from backend.app.main import create_app
from backend.app.services import llm_facts
from backend.app.services.recommender import Recommender
from llm.provider import LLMResult, LLMUnavailable
from llm.service import LLMService
from tests.backend.conftest import Api, make_settings, tfidf_index

pytestmark = pytest.mark.db


class PromptAwareFake:
    """Answers from the prompt it receives, like a well-behaved model; can be told to hallucinate."""
    name = "fake"
    model = "fake-qwen"

    def __init__(self, hallucinate: bool = False, down: bool = False):
        self.hallucinate, self.down, self.prompts = hallucinate, down, []

    def available(self):
        return not self.down

    def chat(self, system, user, *, schema, max_tokens, temperature=0.2):
        if self.down:
            raise LLMUnavailable("down")
        self.prompts.append(user)
        if "Review excerpts" in user:
            pos = re.findall(r"(R\d+) \[positive", user)
            neg = re.findall(r"(R\d+) \[(?:negative|neutral)", user)
            body = {"overview": "Learners mostly liked the clear explanations, with some concerns about pace.",
                    "strengths": [{"point": "The instructor explains Python clearly.", "evidence": pos[:1]}],
                    "concerns": [{"point": "Some found it too fast for beginners.", "evidence": neg[:1]}]}
        else:
            courses = re.findall(r'^(C\d+): title "([^"]+)"', user, re.M)
            body = {"summary": f"Start with {courses[0][1]} because it fits your request best.",
                    "items": [{"id": cid, "explanation": (f"{title} takes 7 weeks and costs $20." if self.hallucinate
                                                         else f"{title} covers material related to your request.")}
                              for cid, title in courses]}
        return LLMResult(json.dumps(body), self.model, 100, 40, 5)


@pytest.fixture(scope="module")
def with_sentiment(loaded_db):
    """Publish model sentiment for the fixture reviews (as the ML step would) in the test database."""
    from sqlalchemy import create_engine

    eng = create_engine(loaded_db.test_owner_database_url)
    with eng.begin() as c:
        run = c.execute(text("SELECT run_id FROM pipeline_runs ORDER BY started_at DESC LIMIT 1")).scalar()
        c.execute(text("INSERT INTO ml_models (version, component, approach, data_run_id, artifact_path, is_active) "
                       "VALUES ('test-sent', 'sentiment', 'test', :r, 'x', true) ON CONFLICT DO NOTHING"), {"r": run})
        c.execute(text("UPDATE reviews SET language = 'en'"))
        c.execute(text("""INSERT INTO review_sentiment
            SELECT review_key, 'test-sent', star_sentiment,
                   (star_sentiment = 'negative')::int, (star_sentiment = 'neutral')::int,
                   (star_sentiment = 'positive')::int FROM reviews ON CONFLICT DO NOTHING"""))
        c.execute(text("REFRESH MATERIALIZED VIEW course_sentiment"))
    eng.dispose()
    return loaded_db


def client_for(db, provider) -> TestClient:
    app = create_app(make_settings(db), recommender=Recommender(tfidf_index(db.test_database_url), version="t"),
                     llm_service=LLMService(provider))
    return TestClient(app)


def test_explain_uses_server_side_facts_and_validates(with_sentiment):
    fake = PromptAwareFake()
    with client_for(with_sentiment, fake) as c:
        api = Api(c)
        r = api.post("/api/recommendations/explain",
                     json={"query": "python data analysis", "level": 1,
                           "slugs": ["python-data-analysis", "python-basics", "no-such-course"]})
        assert r.status_code == 200, r.text
        out = r.json()
        assert out["meta"]["explanation_source"] == "llm" and out["meta"]["model"] == "fake-qwen"
        assert [i["slug"] for i in out["items"]][0] in {"python-basics", "python-data-analysis"}
        assert len(out["items"]) == 2 and out["summary"].startswith("Start with")
        # the prompt holds database facts (rating from the catalogue), never client-supplied text beyond the query
        assert 'title "Python Basics"' in fake.prompts[0] and "catalogue rating 4.5 out of 5" in fake.prompts[0]
        assert api.post("/api/recommendations/explain", json={"query": "python", "slugs": ["nope"]}
                        ).status_code == 404
        assert api.post("/api/recommendations/explain",
                        json={"query": "python", "slugs": ["python-basics"], "facts": {"rating": 5}}
                        ).status_code == 422
        assert c.post("/api/recommendations/explain", json={"query": "python", "slugs": ["python-basics"]}
                      ).status_code == 403                                   # CSRF required


def test_hallucinated_output_falls_back_to_templates(with_sentiment):
    with client_for(with_sentiment, PromptAwareFake(hallucinate=True)) as c:
        out = Api(c).post("/api/recommendations/explain",
                          json={"query": "python", "slugs": ["python-basics"]}).json()
        assert out["meta"]["explanation_source"] == "template"
        assert "ungrounded_number" in out["meta"]["validation"]["codes"]
        assert "7 weeks" not in json.dumps(out) and "$20" not in json.dumps(out)
        assert out["items"][0]["explanation"].startswith("Covers skills you asked about")


def test_llm_down_keeps_features_working(with_sentiment, monkeypatch):
    monkeypatch.setattr(llm_facts, "MIN_REVIEWS_FOR_SUMMARY", 2)
    monkeypatch.setattr(llm_facts, "EXCERPT_CHARS", (10, 700))
    with client_for(with_sentiment, PromptAwareFake(down=True)) as c:
        api = Api(c)
        assert c.get("/api/health").json()["llm"] == "unavailable"
        assert c.get("/api/llm/status").json() == {"available": False, "model": None, "fallback": "template"}
        out = api.post("/api/recommendations/explain", json={"query": "python", "slugs": ["python-basics"]}).json()
        assert out["meta"]["explanation_source"] == "template" and out["summary"] is None
        rs = c.get("/api/courses/python-basics/review-summary").json()
        assert rs["available"] is True and rs["meta"]["source"] == "template"


def test_review_summary_cites_real_excerpts(with_sentiment, monkeypatch):
    monkeypatch.setattr(llm_facts, "MIN_REVIEWS_FOR_SUMMARY", 2)
    monkeypatch.setattr(llm_facts, "EXCERPT_CHARS", (10, 700))
    with client_for(with_sentiment, PromptAwareFake()) as c:
        r = c.get("/api/courses/python-basics/review-summary").json()
        assert r["available"] is True and r["meta"]["source"] == "llm"
        texts = {e["id"]: e["text"] for e in r["evidence"]}
        assert r["strengths"][0]["evidence"] and texts[r["strengths"][0]["evidence"][0]].startswith("Great course")
        concern_ev = r["concerns"][0]["evidence"][0]           # a real non-positive review of this course
        assert texts[concern_ev] in {"Too fast for complete beginners, assignments were hard.",
                                     "Okay course with useful exercises overall."}
        assert next(e for e in r["evidence"] if e["id"] == concern_ev)["sentiment"] in {"negative", "neutral"}
        assert c.get("/api/courses/leadership/review-summary").json()["available"] is False   # 1 review
        assert c.get("/api/courses/unknown-course/review-summary").status_code == 404


def test_llm_requests_are_logged_without_text(with_sentiment):
    from sqlalchemy import create_engine

    with client_for(with_sentiment, PromptAwareFake()) as c:
        Api(c).post("/api/recommendations/explain", json={"query": "secret personal goal", "slugs": ["python-basics"]})
    eng = create_engine(with_sentiment.test_owner_database_url)
    with eng.connect() as conn:
        row = conn.execute(text("SELECT * FROM recommendation_events WHERE kind = 'explain' ORDER BY id DESC LIMIT 1")
                           ).mappings().one()
    eng.dispose()
    assert row["explanation_source"] == "llm" and "secret" not in json.dumps(dict(row), default=str)
