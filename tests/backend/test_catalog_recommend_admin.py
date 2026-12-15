"""Course discovery, recommendations, learner dashboard, analytics and admin flows."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.app.main import create_app
from backend.app.services.recommender import Recommender
from backend.manage import create_admin
from tests.backend.conftest import PASSWORD, Api, make_settings

pytestmark = pytest.mark.db


# ----------------------------------------------------------------- discovery
def test_search_filters_and_pagination(api):
    r = api.get("/api/courses", params={"q": "python"})
    assert r.status_code == 200
    slugs = [c["slug"] for c in r.json()["items"]]
    assert set(slugs) == {"python-basics", "python-data-analysis"}
    assert api.get("/api/courses", params={"level": "Advanced"}).json()["total"] == 1
    assert api.get("/api/courses", params={"domain": "business"}).json()["items"][0]["slug"] == "leadership"
    assert api.get("/api/courses", params={"category": "data-analysis"}).json()["total"] == 2
    page = api.get("/api/courses", params={"page_size": 2, "page": 3, "sort": "title"}).json()
    assert page["total"] == 5 and len(page["items"]) == 1
    assert api.get("/api/courses", params={"page_size": 500}).status_code == 422
    assert api.get("/api/courses", params={"sort": "rating; DROP TABLE courses"}).status_code == 422


def test_search_treats_injection_payloads_as_text(api):
    for q in ["' OR 1=1 --", "python'); DROP TABLE courses; --", "%_\\", "<script>alert(1)</script>"]:
        r = api.get("/api/courses", params={"q": q})
        assert r.status_code == 200, q
    assert api.get("/api/courses").json()["total"] == 5               # table intact


def test_course_detail_reviews_and_validation(api):
    d = api.get("/api/courses/python-basics").json()
    assert d["title"] == "Python Basics" and "Python Programming" in d["skills"]
    assert d["reviews"]["n_reviews"] == 3 and d["saved"] is False
    revs = api.get("/api/courses/python-basics/reviews", params={"sentiment": "negative"}).json()
    assert revs["total"] == 1 and revs["items"][0]["rating"] == 2
    assert api.get("/api/courses/does-not-exist").status_code == 404
    assert api.get("/api/courses/BAD SLUG!").status_code == 422
    cats = api.get("/api/categories").json()
    assert {c["slug"] for c in cats} >= {"data-science", "business"}


# ----------------------------------------------------------------- recommendations
def test_recommendations_are_ranked_grounded_and_explained(api):
    r = api.post("/api/recommendations", json={"query": "python data analysis", "level": 1, "k": 3})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["items"][0]["course"]["slug"] in {"python-basics", "python-data-analysis"}
    assert "leadership" not in [i["course"]["slug"] for i in out["items"]]
    first = out["items"][0]
    assert first["reasons"] and set(first["components"]) == {"relevance", "quality", "sentiment", "level"}
    assert out["meta"]["explanation_source"] == "template" and out["meta"]["retrieval"] == "index"


def test_recommendation_input_validation(api):
    assert api.post("/api/recommendations", json={"query": "  a "}).status_code == 422
    assert api.post("/api/recommendations", json={"query": "python", "k": 99}).status_code == 422
    assert api.post("/api/recommendations", json={"query": "python", "weights": {"quality": 9}}).status_code == 422


def test_similar_courses(api):
    r = api.get("/api/courses/python-basics/similar", params={"k": 2}).json()
    slugs = [i["course"]["slug"] for i in r["items"]]
    assert "python-basics" not in slugs and slugs[0] == "python-data-analysis"


def test_fulltext_fallback_without_index(loaded_db):
    app = create_app(make_settings(loaded_db), recommender=Recommender(error="missing"))
    with TestClient(app) as c:
        api = Api(c)
        out = api.post("/api/recommendations", json={"query": "machine learning"}).json()
        assert out["meta"]["retrieval"] == "fulltext_fallback"
        assert out["items"][0]["course"]["slug"] == "ml-advanced"
        assert c.get("/api/health").json()["retrieval"] == "fulltext_fallback"


# ----------------------------------------------------------------- dashboard
def test_saved_courses_and_personal_recommendations(api, user):
    assert api.get("/api/me/recommendations").json()["items"] == []        # nothing known yet
    assert api.put("/api/me/saved/python-basics").status_code == 204
    assert api.put("/api/me/saved/python-basics").status_code == 204       # idempotent
    assert api.put("/api/me/saved/unknown-course").status_code == 404
    assert [c["slug"] for c in api.get("/api/me/saved").json()] == ["python-basics"]
    assert api.get("/api/courses/python-basics").json()["saved"] is True

    recs = api.get("/api/me/recommendations").json()["items"]
    assert recs and "python-basics" not in [r["course"]["slug"] for r in recs]
    assert recs[0]["reasons"][0] == "Similar to Python Basics, which you saved"
    # free-text recommendations skip courses the user already saved
    q = api.post("/api/recommendations", json={"query": "python programming"}).json()["items"]
    assert "python-basics" not in [i["course"]["slug"] for i in q]

    assert api.delete("/api/me/saved/python-basics").status_code == 204
    assert api.get("/api/me/saved").json() == []


def test_profile_update(api, user):
    r = api.patch("/api/me", json={"preferred_level": 2, "interests": ["SQL", "sql", " Machine  learning "]})
    assert r.status_code == 200
    assert r.json()["interests"] == ["SQL", "Machine learning"] and r.json()["preferred_level"] == 2
    assert api.patch("/api/me", json={"interests": None}).status_code == 422
    assert api.patch("/api/me", json={"role": "admin"}).status_code == 422
    api.patch("/api/me", json={"interests": ["SQL databases"]})
    recs = api.get("/api/me/recommendations").json()["items"]
    assert recs[0]["course"]["slug"] == "sql-intro"                       # from interests alone
    api.post("/api/auth/logout")
    assert api.patch("/api/me", json={"preferred_level": 1}).status_code == 401


def test_analytics(api):
    o = api.get("/api/analytics/overview").json()
    assert o["totals"]["courses"] == 5 and o["totals"]["reviews"] == 5
    assert sum(s["n"] for s in o["review_stars"]) == 5
    c = api.get("/api/analytics/courses/python-basics").json()
    assert c["stars"] == {"1": 0, "2": 1, "3": 1, "4": 0, "5": 1}


# ----------------------------------------------------------------- admin
@pytest.fixture
def admin_api(api, loaded_db):
    create_admin("admin@example.org", "Site Admin", "steady orbit lantern 42",
                 database_url=loaded_db.test_database_url)
    assert api.post("/api/auth/login", json={"email": "admin@example.org",
                                             "password": "steady orbit lantern 42"}).status_code == 200
    return api


def test_admin_views(admin_api):
    o = admin_api.get("/api/admin/overview").json()
    assert o["recommender"]["retrieval"] == "test-tfidf" and o["latest_run"]["status"] == "succeeded"
    runs = admin_api.get("/api/admin/pipeline/runs").json()
    run = admin_api.get(f"/api/admin/pipeline/runs/{runs[0]['run_id']}").json()
    assert len(run["stages"]) == 8 and run["quality"] and run["sources"]
    assert admin_api.get("/api/admin/pipeline/runs/not-a-run-id").status_code == 422
    assert isinstance(admin_api.get("/api/admin/models").json(), list)
    assert admin_api.post("/api/admin/recommender/reload").json()["courses"] == 5


def test_admin_user_management_is_audited(app, admin_api, loaded_db):
    with TestClient(app) as c:
        learner = Api(c)
        me = learner.post("/api/auth/register", json={"email": "managed@example.org", "password": PASSWORD,
                                                      "display_name": "Managed"}).json()
        users = admin_api.get("/api/admin/users", params={"q": "managed"}).json()
        assert [u["email"] for u in users] == ["managed@example.org"]
        assert "password_hash" not in str(users)

        r = admin_api.patch(f"/api/admin/users/{me['id']}", json={"is_active": False})
        assert r.status_code == 200 and r.json()["is_active"] is False
        assert learner.get("/api/auth/me").status_code == 401             # sessions revoked at once
        assert learner.post("/api/auth/login", json={"email": "managed@example.org",
                                                     "password": PASSWORD}).status_code == 401

    admin_id = admin_api.get("/api/auth/me").json()["id"]
    assert admin_api.patch(f"/api/admin/users/{admin_id}", json={"role": "learner"}).status_code == 409
    assert admin_api.patch("/api/admin/users/999999", json={"role": "admin"}).status_code == 404
    assert admin_api.patch(f"/api/admin/users/{me['id']}", json={"role": "superuser"}).status_code == 422
    events = [e["event"] for e in admin_api.get("/api/admin/audit").json()]
    assert "admin.user_updated" in events and "auth.login" in events
