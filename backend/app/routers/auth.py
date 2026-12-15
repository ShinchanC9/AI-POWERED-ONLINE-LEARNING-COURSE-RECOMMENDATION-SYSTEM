"""Registration, login/logout, CSRF bootstrap and password change."""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import IntegrityError

from backend.app.config import Settings
from backend.app.db import one
from backend.app.deps import (CSRF_COOKIE, SESSION_COOKIE, CurrentUser, get_conn, get_settings_dep,
                              optional_user, rate_limit, require_user)
from backend.app.schemas import ChangePasswordIn, LoginIn, RegisterIn, UserOut
from backend.app.security import (csrf_valid, hash_password, needs_rehash, new_csrf_token, new_session_token,
                                  password_problems, token_digest, verify_password)

router = APIRouter(prefix="/api/auth", tags=["auth"])

INVALID_LOGIN = "Invalid e-mail or password, or the account is temporarily locked"


def audit(conn: Connection, event: str, actor_id: int | None, target_id: int | None = None, **details) -> None:
    conn.execute(text("INSERT INTO audit_log (actor_id, event, target_id, details) "
                      "VALUES (:a, :e, :t, CAST(:d AS jsonb))"),
                 {"a": actor_id, "e": event, "t": target_id, "d": json.dumps(details)})


def _user_out(row) -> UserOut:
    return UserOut(id=row["id"], email=row["email"], display_name=row["display_name"], role=row["role"],
                   preferred_level=row["preferred_level"], interests=list(row["interests"]))


def set_csrf_cookie(response: Response, s: Settings) -> str:
    token = new_csrf_token(s.secret_key.get_secret_value())
    response.set_cookie(CSRF_COOKIE, token, httponly=False, secure=s.secure_cookies, samesite="strict",
                        path="/", max_age=s.session_ttl_hours * 3600)
    return token


def _start_session(conn: Connection, response: Response, s: Settings, user_id: int) -> None:
    token, digest = new_session_token()
    now = datetime.now(UTC)
    conn.execute(text("DELETE FROM user_sessions WHERE user_id = :u AND expires_at <= :now"),
                 {"u": user_id, "now": now})
    conn.execute(text("INSERT INTO user_sessions (token_hash, user_id, expires_at) VALUES (:h, :u, :exp)"),
                 {"h": digest, "u": user_id, "exp": now + timedelta(hours=s.session_ttl_hours)})
    response.set_cookie(SESSION_COOKIE, token, httponly=True, secure=s.secure_cookies, samesite="lax",
                        path="/", max_age=s.session_ttl_hours * 3600)
    set_csrf_cookie(response, s)          # rotate the CSRF token with the session


def _password_or_422(password: str, email: str, name: str) -> None:
    problems = password_problems(password, email=email, name=name)
    if problems:
        raise HTTPException(422,
                            [{"loc": ["body", "password"], "msg": "Password " + p, "type": "value_error"}
                             for p in problems])


@router.get("/csrf")
def csrf(request: Request, response: Response, s: Settings = Depends(get_settings_dep)) -> dict:
    """Issue (or confirm) the CSRF cookie; the SPA echoes it in the X-CSRF-Token header."""
    current = request.cookies.get(CSRF_COOKIE)
    if current and csrf_valid(s.secret_key.get_secret_value(), current, current):
        return {"csrf_token": current}
    return {"csrf_token": set_csrf_cookie(response, s)}


@router.post("/register", status_code=201, response_model=UserOut, dependencies=[Depends(rate_limit("auth"))])
def register(body: RegisterIn, response: Response, conn: Connection = Depends(get_conn),
             s: Settings = Depends(get_settings_dep)) -> UserOut:
    _password_or_422(body.password, body.email, body.display_name)
    try:
        with conn.begin_nested():
            row = one(conn, """
                INSERT INTO users (email, display_name, password_hash) VALUES (:e, :n, :p)
                RETURNING id, email, display_name, role, preferred_level, interests""",
                      e=body.email, n=body.display_name, p=hash_password(body.password))
    except IntegrityError:
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this e-mail already exists") from None
    audit(conn, "auth.register", row["id"], row["id"])
    _start_session(conn, response, s, row["id"])
    return _user_out(row)


@router.post("/login", response_model=UserOut, dependencies=[Depends(rate_limit("auth"))])
def login(body: LoginIn, request: Request, response: Response, conn: Connection = Depends(get_conn),
          s: Settings = Depends(get_settings_dep)) -> UserOut:
    now = datetime.now(UTC)
    row = one(conn, """SELECT id, email, display_name, role, preferred_level, interests, password_hash,
                              is_active, locked_until FROM users WHERE email = :e""", e=body.email)
    locked = bool(row and row["locked_until"] and row["locked_until"] > now)
    # Always verify (against a dummy hash for unknown e-mails) so timing does not reveal accounts.
    ok = verify_password(row["password_hash"] if row else None, body.password)
    if not ok or locked or not row["is_active"]:
        if row is not None:
            # Separate transaction: the failure must be recorded even though this request errors.
            with request.app.state.engine.begin() as c2:
                c2.execute(text("""
                    UPDATE users SET failed_logins = CASE WHEN :ok THEN failed_logins ELSE failed_logins + 1 END,
                           locked_until = CASE WHEN NOT :ok AND failed_logins + 1 >= :th
                                               THEN :until ELSE locked_until END
                    WHERE id = :id"""), {"ok": ok, "th": s.lockout_threshold, "id": row["id"],
                                         "until": now + timedelta(minutes=s.lockout_minutes)})
                audit(c2, "auth.login_failed", None, row["id"],
                      reason="locked" if locked else "inactive" if ok else "bad_password")
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, INVALID_LOGIN)

    params = {"id": row["id"], "now": now}
    sql = "UPDATE users SET failed_logins = 0, locked_until = NULL, last_login_at = :now"
    if needs_rehash(row["password_hash"]):
        sql += ", password_hash = :p"
        params["p"] = hash_password(body.password)
    conn.execute(text(sql + " WHERE id = :id"), params)
    audit(conn, "auth.login", row["id"], row["id"])
    _start_session(conn, response, s, row["id"])
    return _user_out(row)


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response, conn: Connection = Depends(get_conn),
           s: Settings = Depends(get_settings_dep)) -> Response:
    token = request.cookies.get(SESSION_COOKIE)
    if token and len(token) <= 128:
        conn.execute(text("DELETE FROM user_sessions WHERE token_hash = :h"), {"h": token_digest(token)})
    response.status_code = 204
    response.delete_cookie(SESSION_COOKIE, path="/", secure=s.secure_cookies, httponly=True, samesite="lax")
    response.delete_cookie(CSRF_COOKIE, path="/", secure=s.secure_cookies, samesite="strict")
    return response


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser = Depends(require_user)) -> UserOut:
    return UserOut(id=user.id, email=user.email, display_name=user.display_name, role=user.role,
                   preferred_level=user.preferred_level, interests=user.interests)


@router.get("/session")
def session_state(user: CurrentUser | None = Depends(optional_user)) -> dict:
    """Non-failing session probe for the SPA (avoids 401 noise on page load)."""
    if user is None:
        return {"authenticated": False, "user": None}
    return {"authenticated": True, "user": UserOut(
        id=user.id, email=user.email, display_name=user.display_name, role=user.role,
        preferred_level=user.preferred_level, interests=user.interests)}


@router.post("/change-password", status_code=204, dependencies=[Depends(rate_limit("auth"))])
def change_password(body: ChangePasswordIn, request: Request, response: Response,
                    user: CurrentUser = Depends(require_user), conn: Connection = Depends(get_conn),
                    s: Settings = Depends(get_settings_dep)) -> Response:
    row = one(conn, "SELECT password_hash FROM users WHERE id = :id", id=user.id)
    if not verify_password(row["password_hash"], body.current_password):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Current password is incorrect")
    _password_or_422(body.new_password, user.email, user.display_name)
    conn.execute(text("UPDATE users SET password_hash = :p WHERE id = :id"),
                 {"p": hash_password(body.new_password), "id": user.id})
    # Sign out every other session, then issue a fresh one for this browser.
    conn.execute(text("DELETE FROM user_sessions WHERE user_id = :id"), {"id": user.id})
    audit(conn, "auth.password_changed", user.id, user.id)
    _start_session(conn, response, s, user.id)
    response.status_code = 204
    return response
