"""Model registry and ML outputs (review sentiment, course aspects).

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-15
"""
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

READ_ONLY_FOR_APP = ["ml_models", "review_sentiment", "course_aspects", "course_sentiment"]


def upgrade() -> None:
    op.execute("""
    CREATE TABLE ml_models (
        version       text PRIMARY KEY,
        component     text NOT NULL CHECK (component IN ('sentiment', 'retrieval', 'themes')),
        approach      text NOT NULL,
        data_run_id   text NOT NULL REFERENCES pipeline_runs(run_id),
        artifact_path text NOT NULL,
        metrics       jsonb NOT NULL DEFAULT '{}'::jsonb,
        params        jsonb NOT NULL DEFAULT '{}'::jsonb,
        is_active     boolean NOT NULL DEFAULT false,
        created_at    timestamptz NOT NULL DEFAULT now(),
        published_at  timestamptz NOT NULL DEFAULT now()
    )""")
    # at most one active model per component
    op.execute("CREATE UNIQUE INDEX ux_ml_models_active ON ml_models (component) WHERE is_active")

    op.execute("""
    CREATE TABLE review_sentiment (
        review_key    char(40) NOT NULL REFERENCES reviews(review_key) ON DELETE CASCADE,
        model_version text NOT NULL REFERENCES ml_models(version) ON DELETE CASCADE,
        label         text NOT NULL CHECK (label IN ('negative', 'neutral', 'positive')),
        p_negative    real NOT NULL CHECK (p_negative BETWEEN 0 AND 1),
        p_neutral     real NOT NULL CHECK (p_neutral BETWEEN 0 AND 1),
        p_positive    real NOT NULL CHECK (p_positive BETWEEN 0 AND 1),
        PRIMARY KEY (model_version, review_key)
    )""")

    op.execute("""
    CREATE TABLE course_aspects (
        course_id      integer NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
        model_version  text NOT NULL REFERENCES ml_models(version) ON DELETE CASCADE,
        aspect         text NOT NULL,
        mentions       integer NOT NULL CHECK (mentions > 0),
        reviews        integer NOT NULL CHECK (reviews > 0),
        share_positive real NOT NULL CHECK (share_positive BETWEEN 0 AND 1),
        share_negative real NOT NULL CHECK (share_negative BETWEEN 0 AND 1),
        PRIMARY KEY (model_version, course_id, aspect)
    )""")

    # Model-based sentiment per course, from the currently active sentiment model only.
    op.execute("""
    CREATE VIEW course_sentiment AS
    SELECT r.course_id,
           m.version                                         AS model_version,
           count(*)                                          AS n_reviews,
           avg((s.label = 'positive')::int)::real            AS share_positive,
           avg((s.label = 'neutral')::int)::real             AS share_neutral,
           avg((s.label = 'negative')::int)::real            AS share_negative
    FROM review_sentiment s
    JOIN ml_models m ON m.version = s.model_version AND m.is_active AND m.component = 'sentiment'
    JOIN reviews r ON r.review_key = s.review_key
    WHERE r.course_id IS NOT NULL
    GROUP BY r.course_id, m.version""")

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
    op.execute("DROP VIEW IF EXISTS course_sentiment")
    for t in ("course_aspects", "review_sentiment", "ml_models"):
        op.execute(f"DROP TABLE IF EXISTS {t}")
