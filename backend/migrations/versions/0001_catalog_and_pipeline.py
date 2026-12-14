"""Catalogue, reviews and data-management (provenance, runs, quality) tables.

Revision ID: 0001
Revises:
Create Date: 2026-12-15
"""
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

# Tables the API role may read but never modify (written only by the pipeline as owner).
READ_ONLY_FOR_APP = [
    "dataset_sources", "dataset_versions", "pipeline_runs", "pipeline_stage_runs",
    "data_quality_results", "categories", "courses", "skills", "course_skills", "reviews",
    "course_review_stats", "alembic_version",
]


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    # ---------------------------------------------------------------- provenance
    op.execute("""
    CREATE TABLE dataset_sources (
        id          smallserial PRIMARY KEY,
        key         text NOT NULL UNIQUE,
        title       text NOT NULL,
        kaggle_ref  text,
        url         text,
        license     text NOT NULL,
        collected   text,
        notes       text
    )""")
    op.execute("""
    CREATE TABLE dataset_versions (
        id            serial PRIMARY KEY,
        source_id     smallint NOT NULL REFERENCES dataset_sources(id),
        version_tag   text NOT NULL,
        sha256        char(64) NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
        archive_bytes bigint NOT NULL CHECK (archive_bytes > 0),
        members       jsonb NOT NULL,
        raw_path      text NOT NULL,
        ingested_at   timestamptz NOT NULL,
        UNIQUE (source_id, sha256)
    )""")

    # ---------------------------------------------------------------- pipeline runs
    op.execute("""
    CREATE TABLE pipeline_runs (
        run_id         text PRIMARY KEY,
        status         text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
        started_at     timestamptz NOT NULL,
        finished_at    timestamptz,
        code_version   text,
        inputs         jsonb NOT NULL DEFAULT '{}'::jsonb,
        processed_path text,
        stats          jsonb NOT NULL DEFAULT '{}'::jsonb,
        error          text,
        published      boolean NOT NULL DEFAULT false,
        published_at   timestamptz
    )""")
    op.execute("""
    CREATE TABLE pipeline_stage_runs (
        id            bigserial PRIMARY KEY,
        run_id        text NOT NULL REFERENCES pipeline_runs(run_id) ON DELETE CASCADE,
        stage         text NOT NULL,
        status        text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
        started_at    timestamptz NOT NULL,
        finished_at   timestamptz,
        duration_ms   integer,
        rows_in       integer,
        rows_out      integer,
        rows_rejected integer,
        details       jsonb NOT NULL DEFAULT '{}'::jsonb,
        error         text
    )""")
    op.execute("CREATE INDEX ix_stage_runs_run ON pipeline_stage_runs (run_id)")
    op.execute("""
    CREATE TABLE data_quality_results (
        id          bigserial PRIMARY KEY,
        run_id      text NOT NULL REFERENCES pipeline_runs(run_id) ON DELETE CASCADE,
        stage       text NOT NULL,
        dataset     text NOT NULL,
        check_name  text NOT NULL,
        column_name text,
        metric      double precision,
        threshold   text,
        passed      boolean NOT NULL,
        severity    text NOT NULL CHECK (severity IN ('error', 'warning', 'info')),
        details     jsonb NOT NULL DEFAULT '{}'::jsonb
    )""")
    op.execute("CREATE INDEX ix_quality_run ON data_quality_results (run_id)")

    # ---------------------------------------------------------------- catalogue
    op.execute("""
    CREATE TABLE categories (
        id        serial PRIMARY KEY,
        slug      text NOT NULL CHECK (slug ~ '^[a-z]+(-[a-z]+)*$'),
        name      text NOT NULL,
        parent_id integer REFERENCES categories(id),
        UNIQUE NULLS NOT DISTINCT (parent_id, slug)
    )""")
    op.execute(r"""
    CREATE TABLE courses (
        id                  serial PRIMARY KEY,
        slug                text NOT NULL UNIQUE CHECK (slug ~ '^[a-z0-9\-_.~%]+$'),
        title               text NOT NULL CHECK (length(title) BETWEEN 1 AND 300),
        provider            text NOT NULL,
        difficulty          text CHECK (difficulty IN ('Beginner', 'Intermediate', 'Advanced', 'Conversant')),
        difficulty_rank     smallint CHECK (difficulty_rank BETWEEN 1 AND 3),
        rating              numeric(2,1) CHECK (rating BETWEEN 1 AND 5),
        rating_status       text NOT NULL CHECK (rating_status IN ('rated', 'not_calibrated')),
        url                 text NOT NULL CHECK (url LIKE 'https://www.coursera.org/learn/%'),
        description         text NOT NULL,
        category_id         integer REFERENCES categories(id),
        encoding_loss_chars integer NOT NULL DEFAULT 0 CHECK (encoding_loss_chars >= 0),
        is_active           boolean NOT NULL DEFAULT true,
        first_seen_run      text NOT NULL REFERENCES pipeline_runs(run_id),
        last_seen_run       text NOT NULL REFERENCES pipeline_runs(run_id),
        updated_at          timestamptz NOT NULL DEFAULT now(),
        search_vector       tsvector GENERATED ALWAYS AS (
            setweight(to_tsvector('english', coalesce(title, '')), 'A') ||
            setweight(to_tsvector('english', coalesce(description, '')), 'B') ||
            setweight(to_tsvector('english', coalesce(provider, '')), 'C')
        ) STORED,
        CHECK ((rating IS NULL) = (rating_status = 'not_calibrated'))
    )""")
    op.execute("CREATE INDEX ix_courses_search ON courses USING gin (search_vector)")
    op.execute("CREATE INDEX ix_courses_title_trgm ON courses USING gin (title gin_trgm_ops)")
    op.execute("CREATE INDEX ix_courses_category ON courses (category_id)")
    op.execute("CREATE INDEX ix_courses_difficulty ON courses (difficulty)")
    op.execute("CREATE INDEX ix_courses_rating ON courses (rating DESC NULLS LAST)")

    op.execute("""
    CREATE TABLE skills (
        id   serial PRIMARY KEY,
        key  text NOT NULL UNIQUE CHECK (key = lower(key)),
        name text NOT NULL
    )""")
    op.execute("""
    CREATE TABLE course_skills (
        course_id integer NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
        skill_id  integer NOT NULL REFERENCES skills(id),
        position  smallint NOT NULL,
        PRIMARY KEY (course_id, skill_id)
    )""")
    op.execute("CREATE INDEX ix_course_skills_skill ON course_skills (skill_id)")

    # ---------------------------------------------------------------- reviews
    op.execute("""
    CREATE TABLE reviews (
        review_key        char(40) PRIMARY KEY CHECK (review_key ~ '^[0-9a-f]{40}$'),
        course_id         integer REFERENCES courses(id),
        source_course_id  text NOT NULL,
        match_method      text CHECK (match_method IN ('exact', 'alias')),
        text              text NOT NULL CHECK (length(text) > 0),
        rating            smallint NOT NULL CHECK (rating BETWEEN 1 AND 5),
        star_sentiment    text NOT NULL CHECK (star_sentiment IN ('negative', 'neutral', 'positive')),
        language          text NOT NULL,
        char_len          integer NOT NULL,
        is_short          boolean NOT NULL,
        is_label_conflict boolean NOT NULL,
        has_markup        boolean NOT NULL,
        last_seen_run     text NOT NULL REFERENCES pipeline_runs(run_id),
        CHECK ((course_id IS NULL) = (match_method IS NULL))
    )""")
    op.execute("CREATE INDEX ix_reviews_course ON reviews (course_id, rating)")

    op.execute("""
    CREATE MATERIALIZED VIEW course_review_stats AS
    SELECT course_id,
           count(*)                                                AS n_reviews,
           round(avg(rating)::numeric, 3)                          AS avg_stars,
           count(*) FILTER (WHERE rating = 5)                      AS n_5,
           count(*) FILTER (WHERE rating = 4)                      AS n_4,
           count(*) FILTER (WHERE rating = 3)                      AS n_3,
           count(*) FILTER (WHERE rating = 2)                      AS n_2,
           count(*) FILTER (WHERE rating = 1)                      AS n_1,
           round(avg((star_sentiment = 'positive')::int)::numeric, 4) AS share_positive,
           round(avg((star_sentiment = 'negative')::int)::numeric, 4) AS share_negative,
           count(*) FILTER (WHERE language = 'en')                 AS n_english
    FROM reviews
    WHERE course_id IS NOT NULL
    GROUP BY course_id
    WITH NO DATA""")
    op.execute("CREATE UNIQUE INDEX ux_course_review_stats ON course_review_stats (course_id)")

    # ---------------------------------------------------------------- privileges
    tables = ", ".join(READ_ONLY_FOR_APP)
    op.execute(f"""
    DO $$
    BEGIN
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'course_app') THEN
            REVOKE ALL ON {tables} FROM course_app;
            GRANT SELECT ON {tables} TO course_app;
        END IF;
    END $$""")


def downgrade() -> None:
    op.execute("DROP MATERIALIZED VIEW IF EXISTS course_review_stats")
    for t in ["reviews", "course_skills", "skills", "courses", "categories", "data_quality_results",
              "pipeline_stage_runs", "pipeline_runs", "dataset_versions", "dataset_sources"]:
        op.execute(f"DROP TABLE IF EXISTS {t}")
