"""Record LLM-backed requests (explanations, review summaries) in recommendation_events.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-15
"""
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE recommendation_events DROP CONSTRAINT recommendation_events_kind_check")
    op.execute("ALTER TABLE recommendation_events ADD CONSTRAINT recommendation_events_kind_check "
               "CHECK (kind IN ('query', 'similar', 'personal', 'explain', 'review_summary'))")


def downgrade() -> None:
    op.execute("DELETE FROM recommendation_events WHERE kind IN ('explain', 'review_summary')")
    op.execute("ALTER TABLE recommendation_events DROP CONSTRAINT recommendation_events_kind_check")
    op.execute("ALTER TABLE recommendation_events ADD CONSTRAINT recommendation_events_kind_check "
               "CHECK (kind IN ('query', 'similar', 'personal'))")
