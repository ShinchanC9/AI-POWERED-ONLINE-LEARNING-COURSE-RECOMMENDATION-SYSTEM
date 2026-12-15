"""Materialise per-course model sentiment.

The plain view re-aggregated every review prediction whenever it was joined
without a course filter (course lists, recommendations: ~300 ms). As a
materialised view it is refreshed by `ml.publish sentiment` and by the pipeline
loader, the only two writers of its inputs.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-15
"""
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

QUERY = """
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
    GROUP BY r.course_id, m.version"""

GRANT = """
    DO $$
    BEGIN
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'course_app') THEN
            REVOKE ALL ON course_sentiment FROM course_app;
            GRANT SELECT ON course_sentiment TO course_app;
        END IF;
    END $$"""


def upgrade() -> None:
    op.execute("DROP VIEW course_sentiment")
    op.execute(f"CREATE MATERIALIZED VIEW course_sentiment AS {QUERY}")
    op.execute("CREATE UNIQUE INDEX ux_course_sentiment ON course_sentiment (course_id)")
    op.execute(GRANT)


def downgrade() -> None:
    op.execute("DROP MATERIALIZED VIEW course_sentiment")
    op.execute(f"CREATE VIEW course_sentiment AS {QUERY}")
    op.execute(GRANT)
