"""Add executable C4 suggestion-plan item links.

Revision ID: 20260918_0012
Revises: 20260917_0011
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision = "20260918_0012"
down_revision = "20260917_0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "suggestion_plan_items",
        sa.Column("primary_match_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "suggestion_plan_items",
        sa.Column("target_evidence_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "suggestion_plan_items",
        sa.Column("suggestion_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "suggestion_plan_items",
        sa.Column(
            "status",
            postgresql.ENUM(name="copilot_execution_status", create_type=False),
            server_default="pending",
            nullable=False,
        ),
    )
    op.add_column(
        "suggestion_plan_items",
        sa.Column(
            "guard_status",
            postgresql.ENUM(name="guard_overall_status", create_type=False),
            nullable=True,
        ),
    )
    op.add_column(
        "suggestion_plan_items",
        sa.Column("error_code", sa.String(80), nullable=True),
    )
    op.create_foreign_key(
        "fk_suggestion_plan_items_primary_match_id",
        "suggestion_plan_items",
        "matches",
        ["primary_match_id"],
        ["id"],
    )
    op.create_foreign_key(
        "fk_suggestion_plan_items_target_evidence_id",
        "suggestion_plan_items",
        "evidence",
        ["target_evidence_id"],
        ["id"],
    )
    op.create_foreign_key(
        "fk_suggestion_plan_items_suggestion_id",
        "suggestion_plan_items",
        "suggestions",
        ["suggestion_id"],
        ["id"],
    )
    op.create_index(
        "ix_suggestion_plan_items_primary_match_id",
        "suggestion_plan_items",
        ["primary_match_id"],
    )
    op.create_table(
        "suggestion_plan_item_requirements",
        sa.Column(
            "suggestion_plan_item_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("suggestion_plan_items.id"),
            primary_key=True,
        ),
        sa.Column(
            "requirement_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("requirements.id"),
            primary_key=True,
        ),
        sa.Column(
            "match_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("matches.id"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_table("suggestion_plan_item_requirements")
    op.drop_index("ix_suggestion_plan_items_primary_match_id", table_name="suggestion_plan_items")
    op.drop_constraint(
        "fk_suggestion_plan_items_suggestion_id",
        "suggestion_plan_items",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_suggestion_plan_items_target_evidence_id",
        "suggestion_plan_items",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_suggestion_plan_items_primary_match_id",
        "suggestion_plan_items",
        type_="foreignkey",
    )
    op.drop_column("suggestion_plan_items", "error_code")
    op.drop_column("suggestion_plan_items", "guard_status")
    op.drop_column("suggestion_plan_items", "status")
    op.drop_column("suggestion_plan_items", "suggestion_id")
    op.drop_column("suggestion_plan_items", "target_evidence_id")
    op.drop_column("suggestion_plan_items", "primary_match_id")
