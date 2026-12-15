"""Security primitives: password hashing, session tokens, CSRF tokens, rate limiting."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time
from collections import deque

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

# ----------------------------------------------------------------- passwords
# Argon2id with the argon2-cffi defaults (RFC 9106 low-memory profile: t=3, m=64 MiB, p=4).
_hasher = PasswordHasher()
# Verified against when the e-mail is unknown, so a failed login costs the same
# time whether or not the account exists (no user enumeration through timing).
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))

MIN_PASSWORD = 10
MAX_PASSWORD = 128
_COMMON = {
    "password", "password1", "password12", "password123", "1234567890", "12345678910", "qwertyuiop",
    "qwerty1234", "iloveyou12", "letmein123", "welcome123", "admin12345", "administrator", "abc1234567",
    "passw0rd123", "football12", "baseball12", "1q2w3e4r5t", "zaq12wsxcde", "princess12", "sunshine12",
}


def password_problems(password: str, *, email: str = "", name: str = "") -> list[str]:
    problems = []
    if len(password) < MIN_PASSWORD:
        problems.append(f"must be at least {MIN_PASSWORD} characters")
    if len(password) > MAX_PASSWORD:
        problems.append(f"must be at most {MAX_PASSWORD} characters")
    low = password.casefold()
    if low in _COMMON or len(set(low)) < 4:
        problems.append("is too common or repetitive")
    local = email.split("@", 1)[0].casefold()
    if (len(local) >= 4 and local in low) or (name and len(name) >= 4 and name.casefold() in low):
        problems.append("must not contain your e-mail name or display name")
    return problems


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


# ----------------------------------------------------------------- sessions
def new_session_token() -> tuple[str, str]:
    """Return (token for the cookie, SHA-256 digest for the database)."""
    token = secrets.token_urlsafe(32)
    return token, token_digest(token)


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


# ----------------------------------------------------------------- CSRF (signed double-submit)
def new_csrf_token(secret: str) -> str:
    nonce = secrets.token_urlsafe(24)
    return f"{nonce}.{_sign(secret, nonce)}"


def csrf_valid(secret: str, cookie: str | None, header: str | None) -> bool:
    if not cookie or not header or len(header) > 200 or not hmac.compare_digest(cookie, header):
        return False
    nonce, _, sig = header.partition(".")
    return bool(nonce) and hmac.compare_digest(sig, _sign(secret, nonce))


def _sign(secret: str, value: str) -> str:
    return hmac.new(secret.encode(), b"csrf|" + value.encode(), hashlib.sha256).hexdigest()


# ----------------------------------------------------------------- rate limiting
class RateLimiter:
    """Sliding-window limiter kept in process memory.

    Sufficient for a single API process; a multi-process deployment would move
    the counters to a shared store (e.g. Redis) - see docs/BACKEND.md.
    """

    def __init__(self) -> None:
        self._hits: dict[tuple[str, str], deque[float]] = {}
        self._lock = threading.Lock()

    def hit(self, bucket: str, key: str, limit: int, window: int) -> int | None:
        """Record a request; return None if allowed, else seconds until a slot frees up."""
        now = time.monotonic()
        with self._lock:
            q = self._hits.setdefault((bucket, key), deque())
            while q and q[0] <= now - window:
                q.popleft()
            if len(q) >= limit:
                return max(1, int(q[0] + window - now) + 1)
            q.append(now)
            if len(self._hits) > 50_000:      # bound memory under address-spraying
                self._prune(now, window)
            return None

    def _prune(self, now: float, window: int) -> None:
        for k in [k for k, q in self._hits.items() if not q or q[-1] <= now - window]:
            del self._hits[k]

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()
