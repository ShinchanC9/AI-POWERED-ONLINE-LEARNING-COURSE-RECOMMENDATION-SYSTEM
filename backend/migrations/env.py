"""Alembic environment. Connects as the schema-owner role (OWNER_DATABASE_URL).

Override the target database with:  alembic -x url=postgresql+psycopg://...  upgrade head
"""
from __future__ import annotations

from pathlib import Path

from alembic import context
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import create_engine, pool

ROOT = Path(__file__).resolve().parents[2]


class _MigrationSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")
    owner_database_url: str | None = None


def _url() -> str:
    url = context.get_x_argument(as_dictionary=True).get("url") or _MigrationSettings().owner_database_url
    if not url:
        raise RuntimeError("OWNER_DATABASE_URL is not set (environment or .env)")
    return url


def run_migrations_offline() -> None:
    context.configure(url=_url(), literal_binds=True, target_metadata=None)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(_url(), poolclass=pool.NullPool)
    with engine.connect() as conn:
        context.configure(connection=conn, target_metadata=None, transaction_per_migration=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
