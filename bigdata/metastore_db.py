"""Create (or re-key) the Hive Metastore's PostgreSQL role and database. Idempotent.

    wsl -d BigData -u hadoop -- cat ~/.secrets/hive_ms.pw | python -m bigdata.metastore_db

The hive_ms password is read from stdin, never from argv or the environment. It is
turned into a SCRAM-SHA-256 verifier here, so the plaintext never reaches the server
(or its logs). The role gets a database it owns and nothing else: PUBLIC is revoked on
hive_metastore, and coursedb already admits only the course roles.
"""
import base64
import hashlib
import hmac
import os
import sys
from pathlib import Path

import psycopg
from psycopg import sql

ROLE, DATABASE = "hive_ms", "hive_metastore"
ROOT = Path(__file__).resolve().parents[1]
ITERATIONS = 4096  # PostgreSQL's default scram_iterations


def scram_verifier(password: str, salt: bytes | None = None, iterations: int = ITERATIONS) -> str:
    """The value PostgreSQL stores for a SCRAM-SHA-256 password (RFC 5802 / 7677)."""
    salt = salt or os.urandom(16)
    salted = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    client_key = hmac.new(salted, b"Client Key", hashlib.sha256).digest()
    stored_key = hashlib.sha256(client_key).digest()
    server_key = hmac.new(salted, b"Server Key", hashlib.sha256).digest()
    b64 = lambda b: base64.b64encode(b).decode()  # noqa: E731
    return f"SCRAM-SHA-256${iterations}:{b64(salt)}${b64(stored_key)}:{b64(server_key)}"


def bootstrap(password: str, superuser_password: str, host: str = "127.0.0.1", port: int = 5433) -> None:
    if len(password) < 32:
        raise ValueError("hive_ms password must be at least 32 characters")
    verifier = scram_verifier(password)
    with psycopg.connect(host=host, port=port, user="postgres", password=superuser_password,
                         dbname="postgres", autocommit=True) as conn:
        exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (ROLE,)).fetchone()
        verb = "ALTER" if exists else "CREATE"
        conn.execute(sql.SQL("{} ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE "
                             "NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 20")
                     .format(sql.SQL(verb), sql.Identifier(ROLE), sql.Literal(verifier)))
        if not conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (DATABASE,)).fetchone():
            conn.execute(sql.SQL("CREATE DATABASE {} OWNER {} ENCODING 'UTF8' TEMPLATE template0")
                         .format(sql.Identifier(DATABASE), sql.Identifier(ROLE)))
        conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(DATABASE)))
    print(f"{'updated' if exists else 'created'} role {ROLE}; database {DATABASE} owned by {ROLE}, "
          "PUBLIC revoked")


def main() -> None:
    password = sys.stdin.read().strip()
    superuser = (ROOT / ".secrets" / "pg_superuser").read_text(encoding="utf-8").strip()
    bootstrap(password, superuser)


if __name__ == "__main__":
    main()
