"""Load a processed version into PostgreSQL and record run metadata.

Publishing is atomic: staging tables are filled with COPY, then the catalogue
is upserted inside one transaction. Courses are keyed by slug, so ids stay
stable across reloads; courses missing from a new version are deactivated,
not deleted. Reviews are keyed by their content hash.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime

import polars as pl
import psycopg

from .quality import QualityResult
from .raw import RawVersion
from .runlog import RunContext
from .sources import SOURCES


def _copy(cur: psycopg.Cursor, table: str, df: pl.DataFrame, columns: list[str]) -> None:
    with cur.copy(f"COPY {table} ({', '.join(columns)}) FROM STDIN") as cp:
        for row in df.select(columns).iter_rows():
            cp.write_row(row)


def _jsonb(value) -> str:
    return json.dumps(value, default=str)


def record_run_start(conn: psycopg.Connection, ctx: RunContext) -> None:
    with conn.transaction():
        conn.execute(
            "INSERT INTO pipeline_runs (run_id, status, started_at, code_version, inputs) "
            "VALUES (%s, 'running', %s, %s, %s::jsonb) ON CONFLICT (run_id) DO NOTHING",
            (ctx.run_id, ctx.started_at, ctx.code_version, _jsonb(ctx.inputs)))


def record_run_end(conn: psycopg.Connection, ctx: RunContext, *, status: str, quality: list[QualityResult],
                   processed_path: str | None, stats: dict, error: str | None) -> None:
    """Persist run outcome, stage records and quality results (also for failed runs)."""
    with conn.transaction():
        conn.execute(
            "INSERT INTO pipeline_runs (run_id, status, started_at, code_version, inputs) "
            "VALUES (%s, %s, %s, %s, %s::jsonb) ON CONFLICT (run_id) DO NOTHING",
            (ctx.run_id, status, ctx.started_at, ctx.code_version, _jsonb(ctx.inputs)))
        conn.execute(
            "UPDATE pipeline_runs SET status=%s, finished_at=%s, processed_path=%s, stats=%s::jsonb, "
            "error=%s, inputs=%s::jsonb WHERE run_id=%s",
            (status, datetime.now(UTC), processed_path, _jsonb(stats), error, _jsonb(ctx.inputs), ctx.run_id))
        conn.execute("DELETE FROM pipeline_stage_runs WHERE run_id=%s", (ctx.run_id,))
        conn.execute("DELETE FROM data_quality_results WHERE run_id=%s", (ctx.run_id,))
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO pipeline_stage_runs (run_id, stage, status, started_at, finished_at, duration_ms, "
                "rows_in, rows_out, rows_rejected, details, error) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s)",
                [(ctx.run_id, s.stage, s.status, s.started_at, s.finished_at, s.duration_ms, s.rows_in,
                  s.rows_out, s.rows_rejected, _jsonb(s.details), s.error) for s in ctx.stages])
            cur.executemany(
                "INSERT INTO data_quality_results (run_id, stage, dataset, check_name, column_name, metric, "
                "threshold, passed, severity, details) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb)",
                [(ctx.run_id, r.stage, r.dataset, r.check, r.column, r.metric, r.threshold, r.passed,
                  r.severity, _jsonb(r.details)) for r in quality])


def register_raw_versions(cur: psycopg.Cursor, raw_versions: list[RawVersion]) -> None:
    for rv in raw_versions:
        src = SOURCES[rv.source_key]
        cur.execute(
            "INSERT INTO dataset_sources (key, title, kaggle_ref, url, license, collected, notes) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (key) DO UPDATE SET title=EXCLUDED.title, "
            "kaggle_ref=EXCLUDED.kaggle_ref, url=EXCLUDED.url, license=EXCLUDED.license, "
            "collected=EXCLUDED.collected, notes=EXCLUDED.notes RETURNING id",
            (src.key, src.title, src.kaggle_ref, src.url, src.license, src.collected, src.notes))
        source_id = cur.fetchone()[0]
        cur.execute(
            "INSERT INTO dataset_versions (source_id, version_tag, sha256, archive_bytes, members, raw_path, "
            "ingested_at) VALUES (%s,%s,%s,%s,%s::jsonb,%s,%s) ON CONFLICT (source_id, sha256) DO NOTHING",
            (source_id, rv.version_tag, rv.sha256, rv.manifest["archive"]["bytes"],
             _jsonb(rv.manifest["members"]), str(rv.path), rv.manifest["ingested_at"]))


def publish(conn: psycopg.Connection, run_id: str, tables: dict[str, pl.DataFrame],
            raw_versions: list[RawVersion]) -> dict:
    """Atomically publish processed tables. Returns row counts."""
    courses, skills, cats, reviews = (tables[k] for k in ("courses", "course_skills", "categories", "reviews"))
    counts: dict = {}
    with conn.transaction(), conn.cursor() as cur:
        register_raw_versions(cur, raw_versions)

        # --- categories: domains first, then subdomains (parent resolved by slug)
        cur.execute("CREATE TEMP TABLE stg_categories (slug text, parent_slug text, name text) ON COMMIT DROP")
        _copy(cur, "stg_categories", cats, ["slug", "parent_slug", "name"])
        cur.execute("""
            INSERT INTO categories (slug, name, parent_id)
            SELECT slug, name, NULL FROM stg_categories WHERE parent_slug IS NULL
            ON CONFLICT (parent_id, slug) DO UPDATE SET name = EXCLUDED.name""")
        cur.execute("""
            INSERT INTO categories (slug, name, parent_id)
            SELECT s.slug, s.name, p.id FROM stg_categories s
            JOIN categories p ON p.slug = s.parent_slug AND p.parent_id IS NULL
            WHERE s.parent_slug IS NOT NULL
            ON CONFLICT (parent_id, slug) DO UPDATE SET name = EXCLUDED.name""")

        # --- courses: upsert by slug, deactivate courses absent from this version
        cur.execute("""CREATE TEMP TABLE stg_courses (
            slug text, title text, provider text, difficulty text, difficulty_rank smallint,
            rating numeric(2,1), rating_status text, url text, description text,
            domain text, subdomain text, encoding_loss_chars integer) ON COMMIT DROP""")
        _copy(cur, "stg_courses", courses, ["slug", "title", "provider", "difficulty", "difficulty_rank",
                                            "rating", "rating_status", "url", "description", "domain",
                                            "subdomain", "encoding_loss_chars"])
        cur.execute("""
            INSERT INTO courses (slug, title, provider, difficulty, difficulty_rank, rating, rating_status, url,
                                 description, category_id, encoding_loss_chars, is_active,
                                 first_seen_run, last_seen_run, updated_at)
            SELECT s.slug, s.title, s.provider, s.difficulty, s.difficulty_rank, s.rating, s.rating_status, s.url,
                   s.description, coalesce(sub.id, dom.id), s.encoding_loss_chars, true, %(run)s, %(run)s, now()
            FROM stg_courses s
            LEFT JOIN categories dom ON dom.slug = s.domain AND dom.parent_id IS NULL
            LEFT JOIN categories sub ON sub.slug = s.subdomain AND sub.parent_id = dom.id
            ON CONFLICT (slug) DO UPDATE SET
                title = EXCLUDED.title, provider = EXCLUDED.provider, difficulty = EXCLUDED.difficulty,
                difficulty_rank = EXCLUDED.difficulty_rank, rating = EXCLUDED.rating,
                rating_status = EXCLUDED.rating_status, url = EXCLUDED.url, description = EXCLUDED.description,
                category_id = EXCLUDED.category_id, encoding_loss_chars = EXCLUDED.encoding_loss_chars,
                is_active = true, last_seen_run = EXCLUDED.last_seen_run, updated_at = now()""",
                    {"run": run_id})
        cur.execute("UPDATE courses c SET is_active = false, updated_at = now() WHERE c.is_active "
                    "AND NOT EXISTS (SELECT 1 FROM stg_courses s WHERE s.slug = c.slug)")
        counts["courses_deactivated"] = cur.rowcount

        # --- skills
        cur.execute("CREATE TEMP TABLE stg_skills (slug text, skill text, skill_key text, position integer) "
                    "ON COMMIT DROP")
        _copy(cur, "stg_skills", skills, ["slug", "skill", "skill_key", "position"])
        cur.execute("""
            INSERT INTO skills (key, name)
            SELECT DISTINCT ON (skill_key) skill_key, skill FROM stg_skills ORDER BY skill_key, position
            ON CONFLICT (key) DO NOTHING""")
        cur.execute("DELETE FROM course_skills WHERE course_id IN "
                    "(SELECT c.id FROM courses c JOIN stg_courses s USING (slug))")
        cur.execute("""
            INSERT INTO course_skills (course_id, skill_id, position)
            SELECT c.id, k.id, s.position FROM stg_skills s
            JOIN courses c ON c.slug = s.slug JOIN skills k ON k.key = s.skill_key""")

        # --- reviews: upsert by content key, remove reviews absent from this version
        cur.execute("""CREATE TEMP TABLE stg_reviews (
            review_key char(40), source_course_id text, course_slug text, match_method text, text text,
            rating smallint, star_sentiment text, language text, char_len integer, is_short boolean,
            is_label_conflict boolean, has_markup boolean) ON COMMIT DROP""")
        _copy(cur, "stg_reviews", reviews, ["review_key", "source_course_id", "course_slug", "match_method",
                                            "text", "rating", "star_sentiment", "language", "char_len",
                                            "is_short", "is_label_conflict", "has_markup"])
        # Temp tables are never auto-analysed; give the planner real row counts.
        cur.execute("ANALYZE stg_courses, stg_skills, stg_reviews")
        cur.execute("""
            INSERT INTO reviews (review_key, course_id, source_course_id, match_method, text, rating,
                                 star_sentiment, language, char_len, is_short, is_label_conflict, has_markup,
                                 last_seen_run)
            SELECT s.review_key, c.id, s.source_course_id, s.match_method, s.text, s.rating, s.star_sentiment,
                   s.language, s.char_len, s.is_short, s.is_label_conflict, s.has_markup, %(run)s
            FROM stg_reviews s LEFT JOIN courses c ON c.slug = s.course_slug
            ON CONFLICT (review_key) DO UPDATE SET
                course_id = EXCLUDED.course_id, match_method = EXCLUDED.match_method,
                language = EXCLUDED.language, is_short = EXCLUDED.is_short,
                is_label_conflict = EXCLUDED.is_label_conflict, has_markup = EXCLUDED.has_markup,
                last_seen_run = EXCLUDED.last_seen_run""", {"run": run_id})
        # Anti-join (NOT EXISTS) instead of NOT IN: NOT IN cannot be hashed safely and degrades to
        # a nested loop (137k x 137k comparisons) on the real dataset.
        cur.execute("DELETE FROM reviews r WHERE NOT EXISTS "
                    "(SELECT 1 FROM stg_reviews s WHERE s.review_key = r.review_key)")
        counts["reviews_removed"] = cur.rowcount

        cur.execute("REFRESH MATERIALIZED VIEW course_review_stats")
        # Removed reviews cascade out of review_sentiment; keep the per-course aggregate consistent.
        cur.execute("SELECT to_regclass('course_sentiment') IS NOT NULL")
        if cur.fetchone()[0]:
            cur.execute("REFRESH MATERIALIZED VIEW course_sentiment")

        # --- post-load integrity checks inside the same transaction
        cur.execute("SELECT count(*) FROM courses WHERE is_active")
        counts["active_courses"] = cur.fetchone()[0]
        cur.execute("SELECT count(*), count(course_id) FROM reviews")
        counts["reviews"], counts["reviews_linked"] = cur.fetchone()
        cur.execute("SELECT count(*) FROM course_skills")
        counts["course_skills"] = cur.fetchone()[0]
        if counts["active_courses"] != courses.height or counts["reviews"] != reviews.height:
            raise RuntimeError(f"post-load row counts do not match processed data: {counts}")
        linked_expected = reviews.filter(pl.col("course_slug").is_not_null()).height
        if counts["reviews_linked"] != linked_expected:
            raise RuntimeError(f"linked reviews {counts['reviews_linked']} != expected {linked_expected}")

        cur.execute("UPDATE pipeline_runs SET published = true, published_at = now() WHERE run_id = %s",
                    (run_id,))
    return counts
