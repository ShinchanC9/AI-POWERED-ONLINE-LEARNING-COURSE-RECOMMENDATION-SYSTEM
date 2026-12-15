"""Authentication, sessions, CSRF, headers, validation and abuse limits."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from backend.app.main import create_app
from backend.app.services.recommender import Recommender
from tests.backend.conftest import PASSWORD, Api, make_settings

pytestmark = pytest.mark.db


def test_health_and_security_headers(api):
    r = api.get("/api/health")
    assert r.status_code == 200 and r.json()["database"] == "ok"
    h = r.headers
    assert h["x-content-type-options"] == "nosniff"
    assert h["x-frame-options"] == "DENY"
    assert "default-src 'none'" in h["content-security-policy"]
    assert h["cache-control"] == "no-store"
    assert "server" not in h
    assert len(h["x-request-id"]) == 16


def test_register_hashes_password_and_sets_secure_cookies(api, owner_conn):
    r = api.post("/api/auth/register", json={"email": "  New.User@Example.org ", "password": PASSWORD,
                                              "display_name": "New <b>User</b>"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["email"] == "new.user@example.org" and body["role"] == "learner"
    assert "password" not in r.text and "hash" not in r.text
    stored = owner_conn.execute(text("SELECT password_hash FROM users WHERE email = 'new.user@example.org'")).scalar()
    assert stored.startswith("$argon2id$") and PASSWORD not in stored
    cookie = next(c for c in r.headers.get_list("set-cookie") if c.startswith("session="))
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie
    # only a digest of the session token is stored
    token = api.c.cookies.get("session")
    assert owner_conn.execute(text("SELECT count(*) FROM user_sessions WHERE token_hash = :t"),
                              {"t": token}).scalar() == 0


def test_register_rejects_weak_password_without_echoing_it(api):
    r = api.post("/api/auth/register", json={"email": "weak@example.org", "password": "password123",
                                              "display_name": "Weak"})
    assert r.status_code == 422
    assert "password123" not in r.text
    r = api.post("/api/auth/register", json={"email": "short@example.org", "password": "x",
                                              "display_name": "S", "is_admin": True})
    assert r.status_code == 422 and "is_admin" in r.text          # unknown fields are rejected


def test_register_duplicate_email(api, user):
    r = api.post("/api/auth/register", json={"email": user["email"].upper(), "password": PASSWORD,
                                              "display_name": "Again"})
    assert r.status_code == 409


def test_csrf_and_origin_enforced(api):
    payload = {"email": "a@example.org", "password": "irrelevant-pass"}
    assert api.c.post("/api/auth/login", json=payload).status_code == 403                    # no header
    assert api.c.post("/api/auth/login", json=payload, headers={"x-csrf-token": "forged.sig"}).status_code == 403
    r = api.post("/api/auth/login", json=payload, headers={"origin": "https://evil.example"})
    assert r.status_code == 403 and r.json()["detail"] == "Origin not allowed"
    r = api.post("/api/auth/login", json=payload, headers={"origin": "http://localhost:5173"})
    assert r.status_code == 401                                                              # passed CSRF


def test_login_logout_and_generic_errors(api, user):
    api.post("/api/auth/logout")
    assert api.get("/api/auth/me").status_code == 401
    unknown = api.post("/api/auth/login", json={"email": "nobody@example.org", "password": PASSWORD})
    wrong = api.post("/api/auth/login", json={"email": user["email"], "password": "wrong password!!"})
    assert unknown.status_code == wrong.status_code == 401
    assert unknown.json()["detail"] == wrong.json()["detail"]                 # no account enumeration
    ok = api.post("/api/auth/login", json={"email": user["email"], "password": PASSWORD})
    assert ok.status_code == 200 and ok.json()["id"] == user["id"]
    assert api.get("/api/auth/me").json()["email"] == user["email"]
    assert api.get("/api/auth/session").json()["authenticated"] is True
    assert api.post("/api/auth/logout").status_code == 204
    assert api.get("/api/auth/me").status_code == 401
    assert api.get("/api/auth/session").json() == {"authenticated": False, "user": None}


def test_account_locks_after_repeated_failures(api, user, owner_conn):
    api.post("/api/auth/logout")
    for _ in range(3):                                   # lockout_threshold=3 in tests
        assert api.post("/api/auth/login", json={"email": user["email"], "password": "bad password 1"}
                        ).status_code == 401
    r = api.post("/api/auth/login", json={"email": user["email"], "password": PASSWORD})
    assert r.status_code == 401                          # correct password refused while locked
    events = owner_conn.execute(text("SELECT details->>'reason' FROM audit_log WHERE target_id = :id "
                                     "AND event = 'auth.login_failed' ORDER BY id"), {"id": user["id"]}).scalars().all()
    assert events[-1] == "locked" and events.count("bad_password") == 3


def test_change_password_revokes_other_sessions(app, api, user):
    with TestClient(app) as other_client:
        other = Api(other_client)
        assert other.post("/api/auth/login", json={"email": user["email"], "password": PASSWORD}).status_code == 200
        r = api.post("/api/auth/change-password",
                     json={"current_password": PASSWORD, "new_password": "a brand new passphrase"})
        assert r.status_code == 204
        assert other.get("/api/auth/me").status_code == 401                  # other session ended
        assert api.get("/api/auth/me").status_code == 200                    # this one re-issued
    assert api.post("/api/auth/change-password", json={"current_password": "wrong", "new_password": "x" * 12}
                    ).status_code == 401


def test_rate_limit_returns_429(loaded_db):
    application = create_app(make_settings(loaded_db, rate_limit_auth="2/60"), recommender=Recommender())
    with TestClient(application) as c:
        api = Api(c)
        codes = [api.post("/api/auth/login", json={"email": "x@example.org", "password": "whatever-pass"}).status_code
                 for _ in range(3)]
        assert codes == [401, 401, 429]
        assert int(api.post("/api/auth/login", json={"email": "x@example.org", "password": "p"}).headers[
            "retry-after"]) >= 1


def test_body_size_limit(api):
    r = api.post("/api/recommendations", content=b"{" + b" " * 70_000 + b"}",
                 headers={"content-type": "application/json"})
    assert r.status_code == 413


def test_roles_protect_admin_routes(api, user):
    assert api.get("/api/admin/overview").status_code == 403          # learner
    api.post("/api/auth/logout")
    assert api.get("/api/admin/overview").status_code == 401          # anonymous


def test_app_role_cannot_modify_catalogue_or_audit(loaded_db):
    from sqlalchemy import create_engine
    from sqlalchemy.exc import ProgrammingError

    eng = create_engine(loaded_db.test_database_url)
    for sql in ("UPDATE courses SET title = 'x'", "DELETE FROM reviews", "DELETE FROM audit_log",
                "UPDATE audit_log SET event = 'x'", "DELETE FROM users"):
        with pytest.raises(ProgrammingError, match="permission denied"):
            with eng.begin() as c:
                c.execute(text(sql))
    eng.dispose()
