"""Create the evidence-bound CareerFact ledger and append-only reviews.

Revision ID: 20260914_0003
Revises: 20260914_0002
Create Date: 2026-09-14
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20260914_0003"
down_revision = "20260914_0002"
branch_labels = None
depends_on = None


career_fact_type = postgresql.ENUM(
    "education", "project", "experience", "skill", "responsibility", "achievement",
    "certification", "publication", "other", name="career_fact_type", create_type=False,
)
career_fact_review_status = postgresql.ENUM(
    "candidate", "confirmed", "edited_confirmed", "rejected",
    name="career_fact_review_status", create_type=False,
)
career_fact_support_status = postgresql.ENUM(
    "valid", "needs_review", "invalid", name="career_fact_support_status", create_type=False,
)
career_fact_source_type = postgresql.ENUM(
    "material_extraction", "user_manual", "clarification",
    name="career_fact_source_type", create_type=False,
)
fact_evidence_support_type = postgresql.ENUM(
    "direct", "partial", "context", "contradicts",
    name="fact_evidence_support_type", create_type=False,
)
fact_review_action = postgresql.ENUM(
    "confirm", "edit_confirm", "reject", name="fact_review_action", create_type=False,
)


def upgrade() -> None:
    bind = op.get_bind()
    for enum_type in (
        career_fact_type, career_fact_review_status, career_fact_support_status,
        career_fact_source_type, fact_evidence_support_type, fact_review_action,
    ):
        enum_type.create(bind, checkfirst=True)

    op.create_table(
        "career_facts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("fact_type", career_fact_type, nullable=False),
        sa.Column("statement", sa.Text(), nullable=False),
        sa.Column("attributes_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False,
                  server_default=sa.text("'{}'::jsonb")),
        sa.Column("review_status", career_fact_review_status, nullable=False),
        sa.Column("support_status", career_fact_support_status, nullable=False),
        sa.Column("source_type", career_fact_source_type, nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["profile_id"], ["profiles.id"], ondelete="RESTRICT"),
    )
    op.create_index("ix_career_facts_profile_id", "career_facts", ["profile_id"])
    op.create_index("ix_career_facts_active_lookup", "career_facts",
                    ["profile_id", "review_status", "support_status", "enabled"])

    op.create_table(
        "career_fact_evidence",
        sa.Column("career_fact_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("evidence_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("support_type", fact_evidence_support_type, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["career_fact_id"], ["career_facts.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["evidence_id"], ["evidence.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("career_fact_id", "evidence_id"),
    )
    op.create_index("ix_career_fact_evidence_evidence_id", "career_fact_evidence", ["evidence_id"])

    op.create_table(
        "fact_reviews",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("career_fact_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("action", fact_review_action, nullable=False),
        sa.Column("before_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("after_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["profile_id"], ["profiles.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["career_fact_id"], ["career_facts.id"], ondelete="RESTRICT"),
    )
    op.create_index("ix_fact_reviews_profile_id", "fact_reviews", ["profile_id"])
    op.create_index("ix_fact_reviews_career_fact_id", "fact_reviews", ["career_fact_id"])


def downgrade() -> None:
    op.drop_index("ix_fact_reviews_career_fact_id", table_name="fact_reviews")
    op.drop_index("ix_fact_reviews_profile_id", table_name="fact_reviews")
    op.drop_table("fact_reviews")
    op.drop_index("ix_career_fact_evidence_evidence_id", table_name="career_fact_evidence")
    op.drop_table("career_fact_evidence")
    op.drop_index("ix_career_facts_active_lookup", table_name="career_facts")
    op.drop_index("ix_career_facts_profile_id", table_name="career_facts")
    op.drop_table("career_facts")
    bind = op.get_bind()
    for enum_type in (
        fact_review_action, fact_evidence_support_type, career_fact_source_type,
        career_fact_support_status, career_fact_review_status, career_fact_type,
    ):
        enum_type.drop(bind, checkfirst=True)
