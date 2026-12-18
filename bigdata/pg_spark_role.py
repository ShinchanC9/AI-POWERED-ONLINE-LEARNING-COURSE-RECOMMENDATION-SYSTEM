"""Create (or re-key) the PostgreSQL role Spark writes with, and its staging schema. Idempotent.

    wsl -d BigData -u hadoop -- cat ~/.secrets/spark_writer.pw | python -m bigdata.pg_spark_role

What spark_writer can do, and nothing more:
  - connect to coursedb (connection limit 5);
  - create and replace tables in schema bigdata_staging, which the owner role owns.
It has no privilege on any table in public or analytics. Tables it creates are readable by the
owner role (default privileges), which is how bigdata/publish.py promotes them.

The password arrives on stdin and is sent to the server only as a SCRAM-SHA-256 verifier.
"""
import sys
from pathlib import Path

import psycopg
from psycopg import sql

from bigdata.metastore_db import scram_verifier

ROLE, DATABASE, SCHEMA, OWNER = "spark_writer", "coursedb", "bigdata_staging", "course_owner"
ROOT = Path(__file__).resolve().parents[1]


def bootstrap(password: str, superuser_password: str, host: str = "127.0.0.1", port: int = 5433) -> None:
    if len(password) < 32:
        raise ValueError(f"{ROLE} password must be at least 32 characters")
    ident = sql.Identifier
    with psycopg.connect(host=host, port=port, user="postgres", password=superuser_password,
                         dbname=DATABASE, autocommit=True) as conn:
        exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (ROLE,)).fetchone()
        conn.execute(sql.SQL("{} ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE "
                             "NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 5")
                     .format(sql.SQL("ALTER" if exists else "CREATE"), ident(ROLE),
                             sql.Literal(scram_verifier(password))))
        conn.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(ident(DATABASE), ident(ROLE)))
        conn.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {} AUTHORIZATION {}").format(ident(SCHEMA), ident(OWNER)))
        conn.execute(sql.SQL("REVOKE ALL ON SCHEMA {} FROM PUBLIC").format(ident(SCHEMA)))
        conn.execute(sql.SQL("GRANT USAGE, CREATE ON SCHEMA {} TO {}").format(ident(SCHEMA), ident(ROLE)))
        conn.execute(sql.SQL("ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA {} GRANT SELECT ON TABLES TO {}")
                     .format(ident(ROLE), ident(SCHEMA), ident(OWNER)))
    print(f"{'updated' if exists else 'created'} role {ROLE}: CONNECT on {DATABASE}, "
          f"USAGE+CREATE on {SCHEMA} only")


def main() -> None:
    password = sys.stdin.read().strip()
    superuser = (ROOT / ".secrets" / "pg_superuser").read_text(encoding="utf-8").strip()
    bootstrap(password, superuser)


if __name__ == "__main__":
    main()
