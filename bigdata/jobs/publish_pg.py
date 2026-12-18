"""Spark -> PostgreSQL staging: copy the Hive analytics tables into bigdata_staging over JDBC.

    spark-submit publish_pg.py <credential_store_uri> <table> [<table> ...]

Connects as spark_writer, which can write only to schema bigdata_staging. The password is read
from a Hadoop credential store (Configuration.getPassword), never from argv, the environment or
a plaintext file. Each table is overwritten in staging; nothing reaches the app until
bigdata/publish.py has checked the staged rows and promoted them in one transaction.

Prints one JSON line: the Spark run id of the source tables and the row count per table.
"""
from __future__ import annotations

import json
import re
import sys

from pyspark.sql import SparkSession

JDBC_URL = "jdbc:postgresql://127.0.0.1:5433/coursedb"
ROLE, SCHEMA, ALIAS = "spark_writer", "bigdata_staging", "spark.pg.password"
NAME = re.compile(r"^[a-z][a-z0-9_]{0,62}$")


def password(spark: SparkSession, store: str) -> str:
    conf = spark.sparkContext._jsc.hadoopConfiguration()
    conf.set("hadoop.security.credential.provider.path", store)
    chars = conf.getPassword(ALIAS)
    if chars is None:
        raise SystemExit(f"alias {ALIAS} not found in {store}")
    return "".join(chars)


def main(store: str, tables: list[str]) -> None:
    spark = SparkSession.builder.appName("publish-pg").enableHiveSupport().getOrCreate()
    try:
        props = {"user": ROLE, "password": password(spark, store), "driver": "org.postgresql.Driver",
                 "sslmode": "disable"}   # loopback only; the server listens on localhost
        rows, runs = {}, set()
        for t in tables:
            if not NAME.match(t):
                raise SystemExit(f"bad table name {t!r}")
            props_t = spark.sql(f"SHOW TBLPROPERTIES analytics.{t}").collect()
            runs |= {r["value"] for r in props_t if r["key"] == "run_id"}
            df = spark.table(f"analytics.{t}")
            df.write.jdbc(JDBC_URL, f"{SCHEMA}.{t}", mode="overwrite", properties=props)
            rows[t] = df.count()
        if len(runs) != 1:
            raise SystemExit(f"tables come from different Spark runs: {sorted(runs)}")
        print(json.dumps({"spark_run_id": runs.pop(), "rows": rows,
                          "app_id": spark.sparkContext.applicationId}))
    finally:
        spark.stop()


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:])
