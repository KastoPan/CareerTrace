"""Add C3 resumptions and confirmed preference memory.

Revision ID: 20260917_0011
Revises: 20260917_0010
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision = "20260917_0011"
down_revision = "20260917_0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent_run_resumptions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("profile_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("profiles.id"), nullable=False),
        sa.Column("agent_run_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("agent_runs.id"), nullable=False),
        sa.Column("turn_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("conversation_turns.id"), nullable=False),
        sa.Column("idempotency_key", sa.String(160), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("profile_id", "idempotency_key", name="uq_agent_run_resumptions_idempotency"),
    )
    op.create_index("ix_agent_run_resumptions_profile_id", "agent_run_resumptions", ["profile_id"])
    op.create_index("ix_agent_run_resumptions_agent_run_id", "agent_run_resumptions", ["agent_run_id"])
    op.create_table(
        "preference_rules",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("profile_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("profiles.id"), nullable=False),
        sa.Column("rule_text", sa.Text(), nullable=False),
        sa.Column("scope_json", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column("source_proposal_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("memory_proposals.id"), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_preference_rules_profile_id", "preference_rules", ["profile_id"])


def downgrade() -> None:
    op.drop_index("ix_preference_rules_profile_id", table_name="preference_rules")
    op.drop_table("preference_rules")
    op.drop_index("ix_agent_run_resumptions_agent_run_id", table_name="agent_run_resumptions")
    op.drop_index("ix_agent_run_resumptions_profile_id", table_name="agent_run_resumptions")
    op.drop_table("agent_run_resumptions")
