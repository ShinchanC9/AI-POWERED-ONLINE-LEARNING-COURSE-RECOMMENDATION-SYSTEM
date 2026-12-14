"""Pipeline entry point.

    python -m pipeline.run --courses-zip "course dataset .zip" --reviews-zip "reviews dataset.zip"

Stages: raw_snapshot -> validate_raw -> clean_courses -> clean_reviews -> write_clean
        -> integrate -> write_processed -> load (optional)
A failed error-severity quality check stops the run before anything is published.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import dataclass, field
from pathlib import Path

import psycopg

from . import contracts, load
from .clean_courses import clean_courses
from .clean_reviews import clean_reviews
from .integrate import integrate
from .quality import QualityReport
from .raw import snapshot
from .runlog import RunContext
from .settings import PROJECT_ROOT, PipelineSettings, get_settings, psycopg_dsn
from .sources import COURSES, REVIEWS
from .storage import write_layer

log = logging.getLogger("pipeline")

TRANSFORMATIONS = [
    "Raw archives snapshotted by SHA-256; members checked (names, type, size, compression ratio)",
    "Raw CSVs read strictly as UTF-8 text; contracts validated (columns, formats, ranges)",
    "Text: Unicode NFC, invisible/control characters removed, whitespace collapsed",
    "Courses: exact duplicates removed; slug extracted from URL as natural key; duplicate slugs removed",
    "Courses: 'Not Calibrated' rating -> NULL with rating_status; difficulty rank for Beginner/Intermediate/Advanced",
    "Courses: provider names repaired from mappings/university_names.csv; U+FFFD repaired only for "
    "apostrophe and spaced-dash patterns; remaining losses counted in encoding_loss_chars",
    "Courses: Skills split on 2+ spaces; trailing Coursera domain/subdomain slugs extracted as categories",
    "Reviews: invalid rows removed; exact duplicates removed; label conflicts, short reviews and markup flagged",
    "Reviews: stable review_key = sha1(course_id, text, label); offline language detection (lingua)",
    "Reviews: star label -> star_sentiment (1-2 negative, 3 neutral, 4-5 positive)",
    "Integration: reviews linked to courses by exact slug or approved alias; fuzzy candidates exported only",
    "reviews.csv not ingested (strict subset of reviews_by_course.csv without course ids)",
]


@dataclass
class RunResult:
    run_id: str
    status: str
    processed_path: Path | None = None
    stats: dict = field(default_factory=dict)
    error: str | None = None


def run_pipeline(courses_zip: Path, reviews_zip: Path, *, settings: PipelineSettings | None = None,
                 do_load: bool = True, detect_language: bool = True) -> RunResult:
    settings = settings or get_settings()
    ctx = RunContext(settings.logs_dir)
    report = QualityReport()
    stats: dict = {}
    processed_path: Path | None = None
    status, error = "failed", None
    ctx.event("run_started", code_version=ctx.code_version, load=do_load)

    try:
        with ctx.stage("raw_snapshot") as st:
            raw_versions = [snapshot(COURSES, courses_zip, settings.raw_dir),
                            snapshot(REVIEWS, reviews_zip, settings.raw_dir)]
            ctx.inputs = {rv.source_key: {"version_tag": rv.version_tag, "sha256": rv.sha256,
                                          "path": str(rv.path)} for rv in raw_versions}
            st.details = ctx.inputs
        rv_courses, rv_reviews = raw_versions

        with ctx.stage("validate_raw") as st:
            raw_courses = contracts.read_raw_csv(rv_courses.member_path("Coursera.csv"))
            raw_reviews = contracts.read_raw_csv(rv_reviews.member_path("reviews_by_course.csv"))
            report.extend(contracts.validate_courses_raw(raw_courses, settings.min_course_rows))
            report.extend(contracts.validate_reviews_raw(raw_reviews, settings.min_review_rows))
            st.rows_in = raw_courses.height + raw_reviews.height
            report.raise_on_errors()

        with ctx.stage("clean_courses") as st:
            cc = clean_courses(raw_courses)
            report.extend(cc.quality)
            st.rows_in, st.rows_out = raw_courses.height, cc.courses.height
            st.rows_rejected, st.details = raw_courses.height - cc.courses.height, cc.stats
            stats["clean_courses"] = cc.stats

        with ctx.stage("clean_reviews") as st:
            cr = clean_reviews(raw_reviews, detect_language=detect_language)
            report.extend(cr.quality)
            st.rows_in, st.rows_out = raw_reviews.height, cr.reviews.height
            st.rows_rejected, st.details = raw_reviews.height - cr.reviews.height, cr.stats
            stats["clean_reviews"] = cr.stats
            report.raise_on_errors()

        with ctx.stage("write_clean") as st:
            path = write_layer(settings.clean_dir, ctx.run_id,
                               {"courses": cc.courses, "course_skills": cc.skills, "reviews": cr.reviews},
                               layer="clean", inputs=ctx.inputs, transformations=TRANSFORMATIONS[:10],
                               code_version=ctx.code_version, stats=stats)
            st.details = {"path": str(path)}

        with ctx.stage("integrate") as st:
            processed = integrate(cc, cr.reviews)
            report.extend(processed.quality)
            st.rows_in = cr.reviews.height
            st.rows_out = processed.stats["reviews_matched"]
            st.details = processed.stats
            stats["integrate"] = processed.stats
            report.raise_on_errors()

        with ctx.stage("write_processed") as st:
            processed_path = write_layer(
                settings.processed_dir, ctx.run_id, processed.tables, layer="processed", inputs=ctx.inputs,
                transformations=TRANSFORMATIONS, code_version=ctx.code_version,
                extra_files={"slug_match_candidates": processed.match_candidates}, stats=stats)
            st.details = {"path": str(processed_path)}

        if do_load:
            if not settings.owner_database_url:
                raise RuntimeError("OWNER_DATABASE_URL is not configured; use --no-load to skip loading")
            with ctx.stage("load") as st, psycopg.connect(psycopg_dsn(settings.owner_database_url)) as conn:
                load.record_run_start(conn, ctx)
                counts = load.publish(conn, ctx.run_id, processed.tables, raw_versions)
                st.rows_out, st.details = counts["active_courses"] + counts["reviews"], counts
                stats["load"] = counts
        status = "succeeded"
    except Exception as exc:  # noqa: BLE001 - recorded, then re-raised by the CLI as exit code
        error = f"{type(exc).__name__}: {exc}"
        log.error("run %s failed: %s", ctx.run_id, error)
    finally:
        ctx.event("run_finished", status=status, error=error, quality=report.to_dicts())
        if do_load and settings.owner_database_url:
            try:
                with psycopg.connect(psycopg_dsn(settings.owner_database_url)) as conn:
                    load.record_run_end(conn, ctx, status=status, quality=report.results,
                                        processed_path=str(processed_path) if processed_path else None,
                                        stats=stats, error=error)
            except psycopg.Error as db_exc:
                log.warning("could not record run in database: %s", db_exc)
    return RunResult(ctx.run_id, status, processed_path, stats, error)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--courses-zip", type=Path, default=PROJECT_ROOT / "course dataset .zip")
    p.add_argument("--reviews-zip", type=Path, default=PROJECT_ROOT / "reviews dataset.zip")
    p.add_argument("--no-load", action="store_true", help="stop after writing the processed layer")
    p.add_argument("--no-language", action="store_true", help="skip language detection (faster, for testing)")
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    result = run_pipeline(args.courses_zip, args.reviews_zip, do_load=not args.no_load,
                          detect_language=not args.no_language)
    print(json.dumps({"run_id": result.run_id, "status": result.status, "error": result.error,
                      "processed_path": str(result.processed_path) if result.processed_path else None,
                      "stats": result.stats}, indent=2, default=str))
    return 0 if result.status == "succeeded" else 1


if __name__ == "__main__":
    sys.exit(main())
