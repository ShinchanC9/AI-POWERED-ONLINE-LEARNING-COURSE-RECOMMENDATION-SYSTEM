"""Schema for Big Data analytics published from Spark (P5).

Spark never writes here. It writes to bigdata_staging with its own role (spark_writer, see
bigdata/pg_spark_role.py); bigdata/publish.py then checks the staged tables and replaces the
tables in this schema inside one transaction, as the owner role. The API reads them with
SELECT only.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-18
"""
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA analytics")
    op.execute("""
    CREATE TABLE analytics.publish_log (
        id             serial PRIMARY KEY,
        spark_run_id   text NOT NULL CHECK (spark_run_id ~ '^spark-[0-9]{8}T[0-9]{6}Z$'),
        table_name     text NOT NULL CHECK (table_name ~ '^[a-z][a-z0-9_]{0,62}$'),
        row_count      bigint NOT NULL CHECK (row_count >= 0),
        engine         text NOT NULL,
        published_at   timestamptz NOT NULL DEFAULT now(),
        UNIQUE (spark_run_id, table_name)
    )""")
    op.execute("""
    DO $$
    BEGIN
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'course_app') THEN
            GRANT USAGE ON SCHEMA analytics TO course_app;
            GRANT SELECT ON analytics.publish_log TO course_app;
            -- tables the owner creates later in this schema (the published reports)
            ALTER DEFAULT PRIVILEGES IN SCHEMA analytics GRANT SELECT ON TABLES TO course_app;
        END IF;
    END $$""")


def downgrade() -> None:
    op.execute("DROP SCHEMA analytics CASCADE")
