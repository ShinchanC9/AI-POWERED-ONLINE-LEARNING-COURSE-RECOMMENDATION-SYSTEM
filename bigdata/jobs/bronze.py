"""Bronze layer: raw CSV in HDFS -> typed-as-text Parquet table in the Hive metastore.

    spark-submit --py-files contracts.py bronze.py <source_key> <raw_csv_hdfs_path> <bronze_hdfs_dir>

Reads the file exactly as the existing pipeline does (UTF-8, every column as text, header
names checked, malformed rows fail the job) and keeps the source row number. The course
CSV has quoted fields containing line breaks, which a line-based reader (Hive's CSV SerDe)
would split into extra rows; Spark's multi-line CSV parser keeps them as one record.

Prints one JSON line with the row count and table name. The bronze folder is immutable:
if the table already exists at the same location it is only counted, never rewritten.
"""
from __future__ import annotations

import json
import sys

from pyspark.sql import SparkSession, functions as F
from pyspark.sql.types import StringType, StructField, StructType

from contracts import RAW_SOURCES, ROW_COLUMN

DATABASE = "bronze"


def main(source: str, raw_path: str, bronze_dir: str) -> None:
    spec = RAW_SOURCES[source]
    table = f"{DATABASE}.{spec['table']}"
    spark = SparkSession.builder.appName(f"bronze:{source}").enableHiveSupport().getOrCreate()
    try:
        spark.sql(f"CREATE DATABASE IF NOT EXISTS {DATABASE} LOCATION '/coursedb/bronze'")
        if spark.catalog.tableExists(table):
            loc = spark.sql(f"DESCRIBE FORMATTED {table}").where("col_name = 'Location'").first()["data_type"]
            if not loc.rstrip("/").endswith(bronze_dir.rstrip("/")):
                raise SystemExit(f"{table} exists at {loc}, expected {bronze_dir}")
            status = "exists"
        else:
            schema = StructType([StructField(c, StringType(), True) for c in spec["columns"]])
            df = (spark.read.schema(schema)
                  .option("header", True).option("enforceSchema", False)   # header must match
                  .option("multiLine", True).option("encoding", "UTF-8")
                  .option("quote", '"').option("escape", '"')
                  .option("mode", "FAILFAST")
                  .csv(raw_path))
            # A multi-line CSV file is read by a single task, so this id is the record order.
            if df.rdd.getNumPartitions() != 1:
                raise SystemExit("expected one partition for an unsplittable multi-line CSV")
            df = df.withColumn(ROW_COLUMN, F.monotonically_increasing_id())
            for src, dst in spec["columns"].items():
                df = df.withColumnRenamed(src, dst)
            (df.coalesce(1).write.format("parquet").option("path", bronze_dir)
               .mode("errorifexists").saveAsTable(table))
            status = "created"
        t = spark.table(table)
        row = t.agg(F.count(F.lit(1)).alias("rows"),
                    F.min(ROW_COLUMN).alias("min_row"), F.max(ROW_COLUMN).alias("max_row")).first()
        print(json.dumps({"table": table, "status": status, "rows": row["rows"],
                          "min_row": row["min_row"], "max_row": row["max_row"],
                          "columns": t.columns, "app_id": spark.sparkContext.applicationId}))
    finally:
        spark.stop()


if __name__ == "__main__":
    main(*sys.argv[1:4])
