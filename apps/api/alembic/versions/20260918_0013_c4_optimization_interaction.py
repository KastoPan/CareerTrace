"""Add C4 global optimization interaction and version comparison.

Revision ID: 20260918_0013
Revises: 20260918_0012
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision = "20260918_0013"
down_revision = "20260918_0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("suggestion_plans", sa.Column("revision_request_hash", sa.String(64), nullable=True))
    op.create_unique_constraint(
        "uq_suggestion_plan_revision_request",
        "suggestion_plans",
        ["profile_id", "revision_request_hash"],
    )
    op.add_column(
        "suggestion_plan_items",
        sa.Column("current_decision", sa.String(32), server_default="pending", nullable=False),
    )
    op.add_column(
        "suggestion_plan_items",
        sa.Column("decision_revision", sa.Integer(), server_default="1", nullable=False),
    )
    op.add_column("suggestion_plan_items", sa.Column("decision_note", sa.Text(), nullable=True))
    op.add_column(
        "suggestion_plan_items",
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        "suggestion_plan_item_decisions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("profile_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("profiles.id"), nullable=False),
        sa.Column("suggestion_plan_item_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("suggestion_plan_items.id"), nullable=False),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("idempotency_key", sa.String(160), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("profile_id", "idempotency_key", name="uq_plan_item_decision_idempotency"),
        sa.UniqueConstraint("suggestion_plan_item_id", "revision", name="uq_plan_item_decision_revision"),
    )
    op.create_index("ix_suggestion_plan_item_decisions_profile_id", "suggestion_plan_item_decisions", ["profile_id"])
    op.create_index("ix_suggestion_plan_item_decisions_suggestion_plan_item_id", "suggestion_plan_item_decisions", ["suggestion_plan_item_id"])
    op.create_table(
        "resume_version_comparisons",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("profile_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("profiles.id"), nullable=False),
        sa.Column("left_material_version_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("material_versions.id"), nullable=False),
        sa.Column("right_material_version_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("material_versions.id"), nullable=False),
        sa.Column("analysis_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("analyses.id"), nullable=True),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("left_context_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("right_context_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("result_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("profile_id", "request_hash", name="uq_resume_comparison_request"),
    )
    op.create_index("ix_resume_version_comparisons_profile_id", "resume_version_comparisons", ["profile_id"])


def downgrade() -> None:
    op.drop_index("ix_resume_version_comparisons_profile_id", table_name="resume_version_comparisons")
    op.drop_table("resume_version_comparisons")
    op.drop_index("ix_suggestion_plan_item_decisions_suggestion_plan_item_id", table_name="suggestion_plan_item_decisions")
    op.drop_index("ix_suggestion_plan_item_decisions_profile_id", table_name="suggestion_plan_item_decisions")
    op.drop_table("suggestion_plan_item_decisions")
    op.drop_column("suggestion_plan_items", "updated_at")
    op.drop_column("suggestion_plan_items", "decision_note")
    op.drop_column("suggestion_plan_items", "decision_revision")
    op.drop_column("suggestion_plan_items", "current_decision")
    op.drop_constraint("uq_suggestion_plan_revision_request", "suggestion_plans", type_="unique")
    op.drop_column("suggestion_plans", "revision_request_hash")
