"""Operator commands (run on the server, not exposed over HTTP).

    python -m backend.manage create-admin --email admin@example.org --name "Site Admin"

The password is read interactively (getpass) or from the ADMIN_PASSWORD
environment variable - never from a command-line argument, which would end up
in shell history and process listings. No default administrator exists.
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import sys

from sqlalchemy import text

from backend.app.config import get_settings
from backend.app.db import make_engine, one
from backend.app.schemas import RegisterIn
from backend.app.security import hash_password, password_problems


def create_admin(email: str, name: str, password: str, database_url: str | None = None) -> int:
    body = RegisterIn(email=email, display_name=name, password=password)
    problems = password_problems(password, email=body.email, name=body.display_name)
    if problems:
        raise SystemExit("password " + "; ".join(problems))
    engine = make_engine(database_url or get_settings().database_url.get_secret_value())
    with engine.begin() as conn:
        row = one(conn, """
            INSERT INTO users (email, display_name, password_hash, role) VALUES (:e, :n, :p, 'admin')
            ON CONFLICT (email) DO UPDATE SET role = 'admin', password_hash = EXCLUDED.password_hash,
                is_active = true, failed_logins = 0, locked_until = NULL
            RETURNING id""", e=body.email, n=body.display_name, p=hash_password(password))
        conn.execute(text("DELETE FROM user_sessions WHERE user_id = :id"), {"id": row["id"]})
        conn.execute(text("INSERT INTO audit_log (event, target_id, details) VALUES "
                          "('cli.admin_created', :id, CAST(:d AS jsonb))"),
                     {"id": row["id"], "d": json.dumps({"email": body.email})})
    engine.dispose()
    return row["id"]


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="python -m backend.manage")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create-admin", help="create or promote an administrator account")
    c.add_argument("--email", required=True)
    c.add_argument("--name", required=True)
    args = p.parse_args(argv)

    if args.cmd == "create-admin":
        pw = os.environ.get("ADMIN_PASSWORD")
        if not pw:
            if not sys.stdin.isatty():
                raise SystemExit("set ADMIN_PASSWORD or run interactively")
            pw = getpass.getpass("Password: ")
            if pw != getpass.getpass("Repeat password: "):
                raise SystemExit("passwords do not match")
        uid = create_admin(args.email, args.name, pw)
        print(f"administrator ready (user id {uid})")


if __name__ == "__main__":
    main()
