"""Request dependencies: DB connection, authentication, authorisation, CSRF and rate limits."""
from __future__ import annotations

import ipaddress

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import text
from sqlalchemy.engine import Connection

from backend.app.config import Settings, parse_rate
from backend.app.db import one
from backend.app.security import csrf_valid, token_digest

SESSION_COOKIE = "session"
CSRF_COOKIE = "csrf_token"
CSRF_HEADER = "x-csrf-token"
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


@dataclass(frozen=True)
class CurrentUser:
    id: int
    email: str
    display_name: str
    role: str
    preferred_level: int | None
    interests: list[str]

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


def get_settings_dep(request: Request) -> Settings:
    return request.app.state.settings


def get_conn(request: Request) -> Iterator[Connection]:
    with request.app.state.engine.begin() as conn:
        yield conn


def client_ip(request: Request) -> str:
    if request.app.state.settings.trust_proxy_headers:
        # Only the entries our own proxies appended are trustworthy: count proxy_hops from the right.
        parts = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",")]
        hops = request.app.state.settings.proxy_hops
        if len(parts) >= hops and parts[-hops] and len(parts[-hops]) <= 64:
            try:
                return str(ipaddress.ip_address(parts[-hops]))
            except ValueError:
                pass
    return request.client.host if request.client else "unknown"


# ----------------------------------------------------------------- authentication
def optional_user(request: Request, conn: Connection = Depends(get_conn)) -> CurrentUser | None:
    token = request.cookies.get(SESSION_COOKIE)
    if not token or len(token) > 128:
        return None
    s: Settings = request.app.state.settings
    now = datetime.now(UTC)
    row = one(conn, """
        SELECT u.id, u.email, u.display_name, u.role, u.preferred_level, u.interests, s.last_seen_at
        FROM user_sessions s JOIN users u ON u.id = s.user_id
        WHERE s.token_hash = :h AND s.expires_at > :now AND s.last_seen_at > :idle AND u.is_active""",
              h=token_digest(token), now=now, idle=now - timedelta(hours=s.session_idle_hours))
    if row is None:
        return None
    if now - row["last_seen_at"] > timedelta(minutes=5):      # sliding idle timeout, cheap
        conn.execute(text("UPDATE user_sessions SET last_seen_at = :now WHERE token_hash = :h"),
                     {"now": now, "h": token_digest(token)})
    return CurrentUser(row["id"], row["email"], row["display_name"], row["role"], row["preferred_level"],
                       list(row["interests"]))


def require_user(user: CurrentUser | None = Depends(optional_user)) -> CurrentUser:
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Authentication required")
    return user


def require_admin(user: CurrentUser = Depends(require_user)) -> CurrentUser:
    if not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Administrator role required")
    return user


# ----------------------------------------------------------------- CSRF
def csrf_protect(request: Request) -> None:
    """Applied to every route: unsafe methods need a matching, signed CSRF token
    (double-submit cookie) and, when the browser sends one, an allowed Origin."""
    if request.method not in UNSAFE_METHODS:
        return
    s: Settings = request.app.state.settings
    origin = request.headers.get("origin")
    if origin is not None and origin not in s.cors_origins and origin != _self_origin(request):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Origin not allowed")
    if not csrf_valid(s.secret_key.get_secret_value(), request.cookies.get(CSRF_COOKIE),
                      request.headers.get(CSRF_HEADER)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Missing or invalid CSRF token")


def _self_origin(request: Request) -> str:
    return f"{request.url.scheme}://{request.url.netloc}"


# ----------------------------------------------------------------- rate limiting
def rate_limit(bucket: str):
    def dep(request: Request) -> None:
        s: Settings = request.app.state.settings
        limit, window = parse_rate(getattr(s, f"rate_limit_{bucket}"))
        retry = request.app.state.limiter.hit(bucket, client_ip(request), limit, window)
        if retry is not None:
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many requests, slow down",
                                headers={"Retry-After": str(retry)})
    return dep
