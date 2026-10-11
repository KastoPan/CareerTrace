"""Add model extraction runs and candidate extraction metadata.

Revision ID: 20260914_0004
Revises: 20260914_0003
Create Date: 2026-09-14
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20260914_0004"
down_revision = "20260914_0003"
branch_labels = None
depends_on = None


run_status = postgresql.ENUM("running", "succeeded", "partial_failed", "failed",
                             name="extraction_run_status", create_type=False)
confidence = postgresql.ENUM("low", "medium", "high", name="extraction_confidence", create_type=False)


def upgrade() -> None:
    bind = op.get_bind()
    run_status.create(bind, checkfirst=True)
    confidence.create(bind, checkfirst=True)
    op.create_table(
        "fact_extraction_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("material_version_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("input_hash", sa.String(length=64), nullable=False),
        sa.Column("provider", sa.String(length=40), nullable=False),
        sa.Column("model", sa.String(length=120), nullable=False),
        sa.Column("prompt_version", sa.String(length=40), nullable=False),
        sa.Column("schema_version", sa.String(length=40), nullable=False),
        sa.Column("evidence_batches_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("completed_batch_indexes", postgresql.JSONB(astext_type=sa.Text()), nullable=False,
                  server_default=sa.text("'[]'::jsonb")),
        sa.Column("status", run_status, nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("error_code", sa.String(length=80), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["profile_id"], ["profiles.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["material_version_id"], ["material_versions.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("material_version_id", "input_hash", "provider", "model", "prompt_version", "schema_version",
                            name="uq_fact_extraction_runs_input"),
    )
    op.create_index("ix_fact_extraction_runs_profile_id", "fact_extraction_runs", ["profile_id"])
    op.create_index("ix_fact_extraction_runs_material_version_id", "fact_extraction_runs", ["material_version_id"])
    op.add_column("career_facts", sa.Column("extraction_run_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("career_facts", sa.Column("extraction_confidence", confidence, nullable=True))
    op.create_foreign_key("fk_career_facts_extraction_run", "career_facts", "fact_extraction_runs",
                          ["extraction_run_id"], ["id"], ondelete="RESTRICT")
    op.create_index("ix_career_facts_extraction_run_id", "career_facts", ["extraction_run_id"])


def downgrade() -> None:
    op.drop_index("ix_career_facts_extraction_run_id", table_name="career_facts")
    op.drop_constraint("fk_career_facts_extraction_run", "career_facts", type_="foreignkey")
    op.drop_column("career_facts", "extraction_confidence")
    op.drop_column("career_facts", "extraction_run_id")
    op.drop_index("ix_fact_extraction_runs_material_version_id", table_name="fact_extraction_runs")
    op.drop_index("ix_fact_extraction_runs_profile_id", table_name="fact_extraction_runs")
    op.drop_table("fact_extraction_runs")
    bind = op.get_bind()
    confidence.drop(bind, checkfirst=True)
    run_status.drop(bind, checkfirst=True)
