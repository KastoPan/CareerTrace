"""Create Analysis, Match, and Match source links.

Revision ID: 20260915_0006
Revises: 20260915_0005
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
revision="20260915_0006"; down_revision="20260915_0005"; branch_labels=None; depends_on=None
analysis_status=postgresql.ENUM("pending","running","completed","failed",name="analysis_status",create_type=False)
match_conclusion=postgresql.ENUM("fully_supported","partially_supported","evidence_gap","needs_clarification",name="match_conclusion",create_type=False)
def upgrade():
 b=op.get_bind();analysis_status.create(b,checkfirst=True);match_conclusion.create(b,checkfirst=True)
 op.create_table("analyses",sa.Column("id",postgresql.UUID(as_uuid=True),primary_key=True),sa.Column("profile_id",postgresql.UUID(as_uuid=True),nullable=False),sa.Column("jd_version_id",postgresql.UUID(as_uuid=True),nullable=False),sa.Column("target_material_version_id",postgresql.UUID(as_uuid=True),nullable=False),sa.Column("corpus_revision",sa.Integer,nullable=False),sa.Column("policy_version",sa.String(40),nullable=False),sa.Column("model_config_json",postgresql.JSONB,nullable=False),sa.Column("status",analysis_status,nullable=False),sa.Column("created_at",sa.DateTime(timezone=True),server_default=sa.text("now()"),nullable=False),sa.Column("completed_at",sa.DateTime(timezone=True)),sa.ForeignKeyConstraint(["profile_id"],["profiles.id"]),sa.ForeignKeyConstraint(["jd_version_id"],["job_description_versions.id"]),sa.ForeignKeyConstraint(["target_material_version_id"],["material_versions.id"]))
 op.create_index("ix_analyses_profile_id","analyses",["profile_id"])
 op.create_table("matches",sa.Column("id",postgresql.UUID(as_uuid=True),primary_key=True),sa.Column("profile_id",postgresql.UUID(as_uuid=True),nullable=False),sa.Column("analysis_id",postgresql.UUID(as_uuid=True),nullable=False),sa.Column("requirement_id",postgresql.UUID(as_uuid=True),nullable=False),sa.Column("conclusion",match_conclusion,nullable=False),sa.Column("sufficiency",sa.String(20),nullable=False),sa.Column("reason",sa.Text,nullable=False),sa.Column("expression_boundary_json",postgresql.JSONB,nullable=False),sa.Column("clarification_question",sa.Text),sa.Column("input_snapshot_json",postgresql.JSONB,nullable=False),sa.Column("created_at",sa.DateTime(timezone=True),server_default=sa.text("now()"),nullable=False),sa.ForeignKeyConstraint(["profile_id"],["profiles.id"]),sa.ForeignKeyConstraint(["analysis_id"],["analyses.id"]),sa.ForeignKeyConstraint(["requirement_id"],["requirements.id"]),sa.UniqueConstraint("analysis_id","requirement_id",name="uq_matches_analysis_requirement"))
 op.create_index("ix_matches_analysis_id","matches",["analysis_id"])
 for table,target in (("match_facts","career_facts"),("match_evidence","evidence")):
  col="career_fact_id" if table=="match_facts" else "evidence_id"
  op.create_table(table,sa.Column("match_id",postgresql.UUID(as_uuid=True),primary_key=True),sa.Column(col,postgresql.UUID(as_uuid=True),primary_key=True),sa.Column("role",sa.String(30),nullable=False),sa.ForeignKeyConstraint(["match_id"],["matches.id"]),sa.ForeignKeyConstraint([col],[f"{target}.id"]))
def downgrade():
 op.drop_table("match_evidence");op.drop_table("match_facts");op.drop_index("ix_matches_analysis_id",table_name="matches");op.drop_table("matches");op.drop_index("ix_analyses_profile_id",table_name="analyses");op.drop_table("analyses");b=op.get_bind();match_conclusion.drop(b,checkfirst=True);analysis_status.drop(b,checkfirst=True)
