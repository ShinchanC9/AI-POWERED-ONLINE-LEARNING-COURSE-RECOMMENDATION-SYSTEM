"""Promote Spark's staged analytics into the app-visible schema, in one transaction.

    python -m bigdata.publish artifacts/bigdata/publish/<spark_run_id>.json

The JSON is what bigdata/jobs/publish_pg.py printed: the Spark run id and the row count it
wrote per table. As the owner role (OWNER_DATABASE_URL), for every table:
  1. the staged table bigdata_staging.<t> must exist and hold exactly the reported rows;
  2. analytics.<t> is replaced by a copy of it;
  3. the publish is recorded in analytics.publish_log.
Any failure rolls the whole transaction back, leaving the previously published analytics
untouched. The API role only ever reads analytics.*.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import psycopg
from psycopg import sql

from pipeline.settings import get_settings, psycopg_dsn

NAME = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
RUN = re.compile(r"^spark-[0-9]{8}T[0-9]{6}Z$")
STAGING, TARGET = "bigdata_staging", "analytics"


def validate_manifest(m: dict) -> tuple[str, dict[str, int]]:
    run, rows = m.get("spark_run_id", ""), m.get("rows", {})
    if not RUN.match(run):
        raise ValueError(f"bad spark_run_id {run!r}")
    if not rows or not all(NAME.match(t) and isinstance(n, int) and n >= 0 for t, n in rows.items()):
        raise ValueError(f"bad table list {rows!r}")
    return run, rows


def publish(dsn: str, run: str, rows: dict[str, int]) -> None:
    with psycopg.connect(dsn) as conn, conn.transaction():
        for table, expected in rows.items():
            staged, target = sql.Identifier(STAGING, table), sql.Identifier(TARGET, table)
            if conn.execute("SELECT to_regclass(%s)", (f"{STAGING}.{table}",)).fetchone()[0] is None:
                raise RuntimeError(f"{STAGING}.{table} does not exist")
            got = conn.execute(sql.SQL("SELECT count(*) FROM {}").format(staged)).fetchone()[0]
            if got != expected:
                raise RuntimeError(f"{STAGING}.{table}: {got} rows, Spark reported {expected}")
            conn.execute(sql.SQL("DROP TABLE IF EXISTS {}").format(target))
            conn.execute(sql.SQL("CREATE TABLE {} AS TABLE {}").format(target, staged))
            conn.execute(
                "INSERT INTO analytics.publish_log (spark_run_id, table_name, row_count, engine) "
                "VALUES (%s, %s, %s, 'hive-tez + spark-jdbc') ON CONFLICT (spark_run_id, table_name) "
                "DO UPDATE SET row_count = EXCLUDED.row_count, published_at = now()",
                (run, table, got))
            print(f"published {TARGET}.{table}: {got} rows")


def main(argv: list[str]) -> int:
    run, rows = validate_manifest(json.loads(Path(argv[0]).read_text(encoding="utf-8")))
    owner = get_settings().owner_database_url
    if not owner:
        raise SystemExit("OWNER_DATABASE_URL is not set")
    publish(psycopg_dsn(owner), run, rows)
    print(f"Spark run {run}: {len(rows)} tables published in one transaction")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
