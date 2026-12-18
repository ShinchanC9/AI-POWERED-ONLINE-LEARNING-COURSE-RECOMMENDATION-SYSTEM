"""Spark smoke job: read a Hive table by name through the metastore and aggregate it.

    spark-submit bigdata/jobs/smoke_hive_table.py <db.table>

Prints one JSON line: the row count and the number of distinct values of the first
string column, computed by Spark executors on YARN. The caller compares the count
with the Parquet footer of the file behind the table.
"""
import json
import sys

from pyspark.sql import SparkSession, functions as F


def main(table: str) -> None:
    spark = SparkSession.builder.appName(f"smoke:{table}").enableHiveSupport().getOrCreate()
    try:
        df = spark.table(table)
        first_string = next(f.name for f in df.schema.fields if f.dataType.simpleString() == "string")
        row = df.agg(F.count(F.lit(1)).alias("rows"),
                     F.countDistinct(first_string).alias("distinct")).first()
        print(json.dumps({
            "table": table,
            "rows": row["rows"],
            "distinct_column": first_string,
            "distinct": row["distinct"],
            "spark": spark.version,
            "master": spark.sparkContext.master,
            "app_id": spark.sparkContext.applicationId,
            "metastore_version": spark.conf.get("spark.sql.hive.metastore.version"),
        }))
    finally:
        spark.stop()


if __name__ == "__main__":
    main(sys.argv[1])
