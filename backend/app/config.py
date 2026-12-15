"""API settings. Secrets come only from the environment / .env (never from code)."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=PROJECT_ROOT / ".env", extra="ignore")

    environment: str = Field("development", pattern="^(development|test|production)$")
    # Runtime role with DML-only privileges (see scripts/sql/bootstrap_roles.sql).
    database_url: SecretStr
    # Signs CSRF tokens. Must be long and random; the app refuses to start without it.
    secret_key: SecretStr = Field(min_length=32)

    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    cookie_secure: bool = False           # True behind HTTPS (forced on in production)
    session_ttl_hours: int = Field(24 * 7, ge=1, le=24 * 30)
    session_idle_hours: int = Field(24, ge=1, le=24 * 7)
    max_body_bytes: int = 64 * 1024

    # Rate limits: "<requests>/<seconds>" per client IP and bucket.
    rate_limit_auth: str = "10/60"
    rate_limit_recommend: str = "30/60"
    rate_limit_default: str = "240/60"
    trust_proxy_headers: bool = False     # only behind a known reverse proxy

    # Account lockout after repeated failed logins.
    lockout_threshold: int = 8
    lockout_minutes: int = 15

    artifacts_dir: Path = PROJECT_ROOT / "artifacts"
    embedding_device: str = "cpu"         # keep the GPU free for the local LLM
    load_recommender: bool = True

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split(cls, v):
        if isinstance(v, str) and not v.strip().startswith("["):
            return [o.strip() for o in v.split(",") if o.strip()]
        return v

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def secure_cookies(self) -> bool:
        return self.cookie_secure or self.is_production


@lru_cache
def get_settings() -> Settings:
    return Settings()


def parse_rate(spec: str) -> tuple[int, int]:
    n, _, window = spec.partition("/")
    return int(n), int(window)
