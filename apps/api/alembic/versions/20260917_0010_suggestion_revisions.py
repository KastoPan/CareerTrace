"""Add C2 suggestion revision metadata.

Revision ID: 20260917_0010
Revises: 20260916_0009
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision = "20260917_0010"
down_revision = "20260916_0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "suggestions",
        sa.Column(
            "requested_changes_json",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column("suggestions", sa.Column("change_summary", sa.Text()))
    op.create_index(
        "ix_suggestions_supersedes_suggestion_id",
        "suggestions",
        ["supersedes_suggestion_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_suggestions_supersedes_suggestion_id", table_name="suggestions")
    op.drop_column("suggestions", "change_summary")
    op.drop_column("suggestions", "requested_changes_json")
