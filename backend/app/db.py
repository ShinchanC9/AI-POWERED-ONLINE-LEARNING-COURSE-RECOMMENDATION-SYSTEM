"""Database access: SQLAlchemy Core with bound parameters only (no string-built SQL)."""
from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import Connection


def make_engine(url: str) -> Engine:
    return create_engine(url, pool_size=5, max_overflow=5, pool_pre_ping=True, pool_recycle=1800,
                         connect_args={"connect_timeout": 5, "application_name": "course-api"})


def rows(conn: Connection, sql: str, **params) -> list[dict]:
    return [dict(r._mapping) for r in conn.execute(text(sql), params)]


def one(conn: Connection, sql: str, **params) -> dict | None:
    r = conn.execute(text(sql), params).first()
    return dict(r._mapping) if r is not None else None


def scalar(conn: Connection, sql: str, **params):
    return conn.execute(text(sql), params).scalar()


def connection(engine: Engine) -> Iterator[Connection]:
    """One transaction per request: committed on success, rolled back on any error."""
    with engine.begin() as conn:
        yield conn
