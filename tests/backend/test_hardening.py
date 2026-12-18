"""Production hardening: config checks, host allow-list, proxy-aware client IP, SPA serving.
No database is touched: apps are built with lazy engines and never started."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend.app import config as config_mod
from backend.app.config import ConfigError, Settings, get_settings
from backend.app.deps import client_ip
from backend.app.main import create_app

GOOD_KEY = "k7Qp2Zx9Lm4Vb8Nc3Rt6Yh1Wd5Fs0Jg-aXeUiOo"
DB = "postgresql+psycopg://course_app:s3cretPw@localhost:5433/coursedb"
PROD = dict(environment="production", secret_key=GOOD_KEY, database_url=DB, allowed_hosts=["example.org"],
            cors_origins=["https://example.org"])


def make(**kw) -> Settings:
    base = dict(secret_key=GOOD_KEY, database_url=DB, load_recommender=False, llm_enabled=False)
    return Settings(_env_file=None, **{**base, **kw})


# ------------------------------------------------------------------ production checks
def test_production_good_config_has_no_problems():
    assert make(**PROD).production_problems() == []


@pytest.mark.parametrize("override, fragment", [
    ({"secret_key": "CHANGE_ME_TO_A_LONG_RANDOM_VALUE"}, "SECRET_KEY"),
    ({"database_url": "postgresql+psycopg://u:CHANGE_ME@h/db"}, "DATABASE_URL"),
    ({"allowed_hosts": ["*"]}, "ALLOWED_HOSTS"),
    ({"cors_origins": ["http://example.org"]}, "CORS_ORIGINS"),
    ({"llm_allow_remote": True, "ollama_base_url": "http://gpu.example.org:11434"}, "Ollama"),
])
def test_production_problems_detected(override, fragment):
    problems = make(**{**PROD, **override}).production_problems()
    assert any(fragment in p for p in problems)


def test_development_allows_defaults():
    assert make(allowed_hosts="*").production_problems() == []


def test_create_app_refuses_unsafe_production():
    with pytest.raises(ConfigError, match="ALLOWED_HOSTS"):
        create_app(make(**{**PROD, "allowed_hosts": ["*"]}))


def test_get_settings_error_hides_values(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "short-but-secret")
    monkeypatch.setenv("DATABASE_URL", DB)
    monkeypatch.setattr(config_mod, "Settings", lambda: Settings(_env_file=None))
    get_settings.cache_clear()
    try:
        with pytest.raises(ConfigError) as ei:
            get_settings()
    finally:
        get_settings.cache_clear()
    msg = str(ei.value)
    assert "secret_key" in msg
    assert "short-but-secret" not in msg and "s3cretPw" not in msg


# ------------------------------------------------------------------ host allow-list
def test_trusted_host_rejects_unknown_host():
    client = TestClient(create_app(make(allowed_hosts="api.example.org")))
    assert client.get("/api/openapi.json", headers={"host": "evil.test"}).status_code == 400
    assert client.get("/api/openapi.json", headers={"host": "api.example.org"}).status_code == 200


def test_wildcard_hosts_accept_any_host():
    client = TestClient(create_app(make()))
    assert client.get("/api/openapi.json", headers={"host": "anything.test"}).status_code == 200


# ------------------------------------------------------------------ client IP
def _req(settings: Settings, xff: str | None, peer="10.0.0.9"):
    headers = {"x-forwarded-for": xff} if xff is not None else {}
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(settings=settings)),
                           headers=headers, client=SimpleNamespace(host=peer))


def test_client_ip_one_hop_uses_rightmost():
    s = make(trust_proxy_headers=True, proxy_hops=1)
    assert client_ip(_req(s, "6.6.6.6, 203.0.113.7")) == "203.0.113.7"


def test_client_ip_two_hops_and_spoofed_left_entries_ignored():
    s = make(trust_proxy_headers=True, proxy_hops=2)
    assert client_ip(_req(s, "1.1.1.1, 2.2.2.2, 203.0.113.7, 198.51.100.2")) == "203.0.113.7"


def test_client_ip_falls_back_to_peer():
    s = make(trust_proxy_headers=True, proxy_hops=2)
    assert client_ip(_req(s, "203.0.113.7")) == "10.0.0.9"        # fewer entries than hops
    assert client_ip(_req(s, None)) == "10.0.0.9"                 # header missing
    assert client_ip(_req(make(trust_proxy_headers=True), "not-an-ip")) == "10.0.0.9"   # malformed


def test_client_ip_ignores_header_when_trust_off():
    assert client_ip(_req(make(trust_proxy_headers=False), "203.0.113.7")) == "10.0.0.9"


# ------------------------------------------------------------------ SPA serving
@pytest.fixture
def dist(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<html>SPA-INDEX</html>")
    (tmp_path / "assets" / "app.js").write_text("console.log(1)")
    return tmp_path


def test_spa_serves_index_for_client_routes_and_assets(dist):
    c = TestClient(create_app(make(serve_frontend=True, frontend_dist=dist)))
    r = c.get("/courses/123")
    assert r.status_code == 200 and "SPA-INDEX" in r.text
    assert r.headers["x-content-type-options"] == "nosniff"          # security headers still applied
    assert "default-src 'self'" in r.headers["content-security-policy"]
    assert c.get("/assets/app.js").status_code == 200
    assert c.get("/assets/missing.js").status_code == 404            # missing asset is not index.html


def test_spa_never_shadows_api(dist):
    c = TestClient(create_app(make(serve_frontend=True, frontend_dist=dist)))
    assert c.get("/api/openapi.json").json()["info"]["title"] == "Course Recommendation API"
    r = c.get("/api/does-not-exist")
    assert r.status_code == 404 and "SPA-INDEX" not in r.text
    assert c.get("/api").status_code == 404


def test_spa_off_by_default(dist):
    assert TestClient(create_app(make())).get("/courses/123").status_code == 404


def test_spa_missing_dist_is_config_error(tmp_path):
    with pytest.raises(ConfigError, match="SERVE_FRONTEND"):
        create_app(make(serve_frontend=True, frontend_dist=tmp_path / "nope"))
    (tmp_path / "empty").mkdir()
    with pytest.raises(ConfigError, match="SERVE_FRONTEND"):
        create_app(make(serve_frontend=True, frontend_dist=tmp_path / "empty"))
