"""Spark curation: bronze tables -> the curated datasets of the existing pipeline, on YARN.

    spark-submit --py-files contracts.py,transforms.py curate.py <run_id> <mappings_dir> \
        <sentiment_predictions_hdfs_dir> <sentiment_model_version>

Re-implements pipeline/clean_courses.py, clean_reviews.py, integrate.py and the two PostgreSQL
aggregates (course_review_stats, course_sentiment) with Spark DataFrames. Output goes to
/coursedb/curated/<run_id>/<dataset>/ (Parquet) and is registered as coursedb.<dataset> in the
Hive metastore. A run folder is never rewritten. Prints one JSON line with row counts.

Order matters where the pipeline keeps "the first" of duplicates: every dedup step keeps the
row with the smallest source_row, which is the record's position in the raw CSV.
"""
from __future__ import annotations

import csv
import json
import os
import sys
import unicodedata

import pandas as pd
from pyspark.sql import DataFrame, SparkSession, Window, functions as F
from pyspark.sql.types import (ArrayType, IntegerType, ShortType, StringType, StructField,
                               StructType)

import transforms as T
from contracts import RAW_SOURCES, ROW_COLUMN

DATABASE = "coursedb"
CURATED = "/coursedb/curated"


# --------------------------------------------------------------------------- text helpers
@F.pandas_udf(StringType())
def nfc(s: pd.Series) -> pd.Series:
    return s.map(lambda x: unicodedata.normalize("NFC", x), na_action="ignore")


def normalize(c):
    """Unicode NFC, drop invisible characters, collapse whitespace, trim (pipeline/text.py)."""
    c = F.regexp_replace(nfc(c), T.INVISIBLE_RE, "")
    c = F.regexp_replace(c, T.WHITESPACE_RUN_RE, " ")
    return F.regexp_replace(c, T.EDGE_WHITESPACE_RE, "")


def strip(c):
    return F.regexp_replace(c, T.EDGE_WHITESPACE_RE, "")


def count_fffd(c):
    return F.length(c) - F.length(F.replace(c, F.lit(T.REPLACEMENT_CHAR), F.lit("")))


def first_by(df: DataFrame, keys: list[str], order: str = ROW_COLUMN) -> DataFrame:
    w = Window.partitionBy(*keys).orderBy(order)
    return df.withColumn("_rn", F.row_number().over(w)).where("_rn = 1").drop("_rn")


def map_expr(mapping: dict, key):
    if not mapping:
        return F.lit(None).cast(StringType())
    return F.create_map(*[F.lit(x) for kv in mapping.items() for x in kv])[key]


def read_mapping(path: str, key: str, value: str) -> dict[str, str]:
    with open(path, encoding="utf-8", newline="") as f:
        return {r[key]: r[value] for r in csv.DictReader(f) if r.get(key)}


# --------------------------------------------------------------------------- courses
_SKILLS = StructType([
    StructField("rows", ArrayType(StructType([StructField("skill", StringType()),
                                             StructField("position", IntegerType())]))),
    StructField("domain", StringType()), StructField("subdomain", StringType())])


@F.udf(_SKILLS)
def parse_skills_udf(raw):
    _, domain, subdomain = T.parse_skills(raw)
    return {"rows": [{"skill": s, "position": i} for s, i in T.skill_rows(raw)],
            "domain": domain, "subdomain": subdomain}


category_name_udf = F.udf(T.category_name, StringType())


def clean_courses(spark: SparkSession, uni_map: dict[str, str]) -> tuple[DataFrame, DataFrame]:
    raw = spark.table(f"bronze.{RAW_SOURCES['coursera_courses_2021']['table']}")
    df = raw.select(
        normalize("course_name").alias("title"), normalize("university").alias("provider"),
        normalize("difficulty_level").alias("difficulty_raw"), normalize("course_rating").alias("rating_raw"),
        normalize("course_url").alias("url"), normalize("course_description").alias("description"),
        strip(nfc("skills")).alias("skills_raw"), ROW_COLUMN)
    cols = ["title", "provider", "difficulty_raw", "rating_raw", "url", "description", "skills_raw"]

    # exact duplicates, then the natural key (slug from the course URL), first occurrence wins
    df = df.groupBy(*cols).agg(F.min(ROW_COLUMN).alias(ROW_COLUMN))
    slug = F.regexp_extract("url", T.SLUG_FROM_URL_RE, 1)
    df = df.withColumn("slug", F.lower(F.when(slug != "", slug))).where("slug IS NOT NULL")
    df = first_by(df, ["slug"]).withColumn("url", F.concat(F.lit(T.COURSE_URL_PREFIX), "slug"))

    rating = F.expr("try_cast(rating_raw AS DOUBLE)")
    rank = map_expr(T.DIFFICULTY_RANK, F.col("difficulty_raw")).cast(ShortType())
    df = df.select(
        "slug", "url", "skills_raw", ROW_COLUMN,
        F.round(rating, 1).alias("rating"),
        F.when(rating.isNotNull(), "rated").otherwise("not_calibrated").alias("rating_status"),
        F.when(F.col("difficulty_raw") == T.NOT_CALIBRATED, None)
         .otherwise(F.col("difficulty_raw")).alias("difficulty"),
        rank.alias("difficulty_rank"),
        F.coalesce(map_expr(uni_map, F.col("provider")), F.col("provider")).alias("provider"),
        *[_repair(c).alias(c) for c in ("title", "description")])
    df = df.withColumn("encoding_loss_chars",
                       (count_fffd("title") + count_fffd("provider") + count_fffd("description")).cast("int"))
    df = df.withColumn("_p", parse_skills_udf("skills_raw")).cache()

    courses = df.select("slug", "title", "provider", "difficulty", "difficulty_rank", "rating",
                        "rating_status", "url", "description", F.col("_p.domain").alias("domain"),
                        F.col("_p.subdomain").alias("subdomain"), "encoding_loss_chars")
    skills = (df.select("slug", F.explode("_p.rows").alias("r"))
                .select("slug", F.col("r.skill").alias("skill"), F.col("r.position").alias("position"))
                .where("skill != ''")
                .withColumn("skill_key", F.lower("skill")))
    skills = first_by(skills, ["slug", "skill_key"], order="position")
    return courses, skills


def _repair(name: str):
    c = F.col(name)
    for pattern, repl in T.REPAIR_RULES_JAVA:
        c = F.regexp_replace(c, pattern, repl)
    return c


def build_categories(courses: DataFrame) -> DataFrame:
    domains = (courses.where("domain IS NOT NULL").select(F.col("domain").alias("slug"))
               .distinct().withColumn("parent_slug", F.lit(None).cast(StringType())))
    subs = (courses.where("domain IS NOT NULL AND subdomain IS NOT NULL")
            .select(F.col("subdomain").alias("slug"), F.col("domain").alias("parent_slug")).distinct())
    return domains.unionByName(subs).withColumn("name", category_name_udf("slug"))


# --------------------------------------------------------------------------- reviews
@F.pandas_udf(StringType())
def language_udf(s: pd.Series) -> pd.Series:
    return pd.Series(T.detect_languages(s.tolist()), index=s.index)


def clean_reviews(spark: SparkSession) -> DataFrame:
    raw = spark.table(f"bronze.{RAW_SOURCES['coursera_reviews_100k']['table']}")
    label = strip(F.col("label"))
    df = raw.select(
        F.lower(normalize("course_id")).alias("course_id"),
        normalize("review").alias("text"),
        # Polars casts only plain integers; Spark would also accept "5.0", so guard first.
        F.when(label.rlike(T.INTEGER_RE), label.try_cast(ShortType())).alias("rating"),
        ROW_COLUMN)
    df = df.where("text IS NOT NULL AND text != '' AND rating BETWEEN 1 AND 5 AND course_id IS NOT NULL")
    df = df.groupBy("course_id", "text", "rating").agg(F.min(ROW_COLUMN).alias(ROW_COLUMN))

    by_text = Window.partitionBy("course_id", "text")
    df = df.select(
        "course_id", "text", "rating", ROW_COLUMN,
        (F.size(F.collect_set("rating").over(by_text)) > 1).alias("is_label_conflict"),
        F.length("text").cast("int").alias("char_len"),
        F.col("text").rlike(T.MARKUP_RE).alias("has_markup"),
        map_expr(T.STAR_SENTIMENT, F.col("rating").cast("int")).alias("star_sentiment"),
        F.sha1(F.concat_ws("\x1f", "course_id", "text", F.col("rating").cast("string"))).alias("review_key"),
    ).withColumn("is_short", F.col("char_len") <= T.SHORT_REVIEW_MAX_CHARS)
    return df.withColumn("language", language_udf("text"))


def integrate(reviews: DataFrame, courses: DataFrame, aliases: dict[str, str]) -> DataFrame:
    # Exact slug first, then a human-approved alias; an alias to an unknown slug finds no row.
    catalog = courses.select(F.col("slug").alias("_cat"))
    alias_ok = catalog.withColumnRenamed("_cat", "_alias_ok")
    df = (reviews.join(F.broadcast(catalog), F.col("course_id") == F.col("_cat"), "left")
          .withColumn("_alias", map_expr(aliases, F.col("course_id")))
          .join(F.broadcast(alias_ok), F.col("_alias") == F.col("_alias_ok"), "left"))
    return df.select(
        "review_key", F.col("course_id").alias("source_course_id"), "text", "rating", "star_sentiment",
        "language", "char_len", "is_short", "is_label_conflict", "has_markup",
        F.coalesce("_cat", "_alias_ok").alias("course_slug"),
        F.when(F.col("_cat").isNotNull(), "exact").when(F.col("_alias_ok").isNotNull(), "alias")
         .alias("match_method"))


# --------------------------------------------------------------------------- aggregates
def _round_half_up(num, den, digits: int):
    """round(num/den, digits) with exact integer arithmetic, as PostgreSQL rounds numeric."""
    scale = 10 ** digits
    return (F.expr(f"({num} * {2 * scale} + {den}) div (2 * {den})") / F.lit(float(scale))).cast("double")


def course_review_stats(reviews: DataFrame) -> DataFrame:
    g = (reviews.where("course_slug IS NOT NULL").groupBy("course_slug").agg(
        F.count(F.lit(1)).alias("n_reviews"), F.sum("rating").cast("long").alias("_sum"),
        *[F.count(F.when(F.col("rating") == k, 1)).alias(f"n_{k}") for k in (5, 4, 3, 2, 1)],
        F.count(F.when(F.col("star_sentiment") == "positive", 1)).alias("_pos"),
        F.count(F.when(F.col("star_sentiment") == "negative", 1)).alias("_neg"),
        F.count(F.when(F.col("language") == "en", 1)).alias("n_english")))
    return g.select(
        "course_slug", "n_reviews", _round_half_up("_sum", "n_reviews", 3).alias("avg_stars"),
        "n_5", "n_4", "n_3", "n_2", "n_1",
        _round_half_up("_pos", "n_reviews", 4).alias("share_positive"),
        _round_half_up("_neg", "n_reviews", 4).alias("share_negative"), "n_english")


def course_sentiment(reviews: DataFrame, predictions: DataFrame, model_version: str) -> DataFrame:
    linked = reviews.where("course_slug IS NOT NULL").select("review_key", "course_slug")
    j = predictions.select("review_key", "label").join(linked, "review_key")
    share = lambda lab: F.avg((F.col("label") == lab).cast("int")).cast("float").alias(f"share_{lab}")
    return j.groupBy("course_slug").agg(
        F.lit(model_version).alias("model_version"), F.count(F.lit(1)).alias("n_reviews"),
        share("positive"), share("neutral"), share("negative"))


# --------------------------------------------------------------------------- main
def publish(spark: SparkSession, name: str, df: DataFrame, run_id: str) -> int:
    path = f"{CURATED}/{run_id}/{name}"
    df.write.mode("errorifexists").parquet(path)
    spark.sql(f"DROP TABLE IF EXISTS {DATABASE}.{name}")   # metadata only: files stay
    spark.catalog.createTable(f"{DATABASE}.{name}", path=path, source="parquet")
    spark.sql(f"ALTER TABLE {DATABASE}.{name} SET TBLPROPERTIES ('run_id'='{run_id}')")
    return spark.table(f"{DATABASE}.{name}").count()


def main(run_id: str, mappings_dir: str, predictions_dir: str, model_version: str) -> None:
    spark = SparkSession.builder.appName(f"curate:{run_id}").enableHiveSupport().getOrCreate()
    try:
        spark.sql(f"CREATE DATABASE IF NOT EXISTS {DATABASE} LOCATION '{CURATED}/_db'")
        uni_map = read_mapping(os.path.join(mappings_dir, "university_names.csv"), "source_name", "corrected_name")
        aliases = read_mapping(os.path.join(mappings_dir, "course_slug_aliases.csv"), "review_course_id", "catalog_slug")

        courses, skills = clean_courses(spark, uni_map)
        courses = courses.cache()
        reviews = integrate(clean_reviews(spark), courses, aliases).cache()
        predictions = spark.read.parquet(predictions_dir)

        counts = {
            "courses": publish(spark, "courses", courses, run_id),
            "course_skills": publish(spark, "course_skills", skills, run_id),
            "categories": publish(spark, "categories", build_categories(courses), run_id),
            "reviews": publish(spark, "reviews", reviews, run_id),
        }
        reviews = spark.table(f"{DATABASE}.reviews")   # aggregate from the published files
        counts["course_review_stats"] = publish(spark, "course_review_stats", course_review_stats(reviews), run_id)
        counts["course_sentiment"] = publish(
            spark, "course_sentiment", course_sentiment(reviews, predictions, model_version), run_id)
        print(json.dumps({"run_id": run_id, "rows": counts, "app_id": spark.sparkContext.applicationId}))
    finally:
        spark.stop()


if __name__ == "__main__":
    main(*sys.argv[1:5])
