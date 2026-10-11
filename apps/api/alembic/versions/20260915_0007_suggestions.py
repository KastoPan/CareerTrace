"""Create evidence-bound suggestion tables.

Revision ID: 20260915_0007
Revises: 20260915_0006
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
revision="20260915_0007"; down_revision="20260915_0006"; branch_labels=None; depends_on=None
stype=postgresql.ENUM("rewrite_project","skill_positioning","gap_action",name="suggestion_type",create_type=False)
gstatus=postgresql.ENUM("ready","failed",name="suggestion_generation_status",create_type=False)
decision=postgresql.ENUM("pending","accepted","edited_accepted","ignored","disliked",name="suggestion_decision",create_type=False)
def upgrade():
 b=op.get_bind();stype.create(b,checkfirst=True);gstatus.create(b,checkfirst=True);decision.create(b,checkfirst=True)
 op.create_table("suggestions",sa.Column("id",postgresql.UUID(as_uuid=True),primary_key=True),sa.Column("profile_id",postgresql.UUID(as_uuid=True),sa.ForeignKey("profiles.id"),nullable=False),sa.Column("analysis_id",postgresql.UUID(as_uuid=True),sa.ForeignKey("analyses.id"),nullable=False),sa.Column("requirement_id",postgresql.UUID(as_uuid=True),sa.ForeignKey("requirements.id"),nullable=False),sa.Column("match_id",postgresql.UUID(as_uuid=True),sa.ForeignKey("matches.id"),nullable=False),sa.Column("target_material_version_id",postgresql.UUID(as_uuid=True),sa.ForeignKey("material_versions.id"),nullable=False),sa.Column("suggestion_type",stype,nullable=False),sa.Column("original_text",sa.Text),sa.Column("proposed_text",sa.Text,nullable=False),sa.Column("rationale",sa.Text,nullable=False),sa.Column("expression_boundary_snapshot_json",postgresql.JSONB,nullable=False),sa.Column("generation_status",gstatus,nullable=False),sa.Column("current_decision",decision,nullable=False),sa.Column("prompt_version",sa.String(40),nullable=False),sa.Column("model_config_json",postgresql.JSONB,nullable=False),sa.Column("supersedes_suggestion_id",postgresql.UUID(as_uuid=True),sa.ForeignKey("suggestions.id")),sa.Column("created_at",sa.DateTime(timezone=True),server_default=sa.text("now()"),nullable=False))
 op.create_index("ix_suggestions_profile_id","suggestions",["profile_id"]);op.create_index("ix_suggestions_match_id","suggestions",["match_id"])
 for table,column,target in (("suggestion_facts","career_fact_id","career_facts"),("suggestion_evidence","evidence_id","evidence")):
  op.create_table(table,sa.Column("suggestion_id",postgresql.UUID(as_uuid=True),sa.ForeignKey("suggestions.id"),primary_key=True),sa.Column(column,postgresql.UUID(as_uuid=True),sa.ForeignKey(f"{target}.id"),primary_key=True),sa.Column("role",sa.String(30),nullable=False))
 op.create_table("suggestion_feedback",sa.Column("id",postgresql.UUID(as_uuid=True),primary_key=True),sa.Column("profile_id",postgresql.UUID(as_uuid=True),sa.ForeignKey("profiles.id"),nullable=False),sa.Column("suggestion_id",postgresql.UUID(as_uuid=True),sa.ForeignKey("suggestions.id"),nullable=False),sa.Column("action",decision,nullable=False),sa.Column("final_text",sa.Text),sa.Column("reason",sa.Text),sa.Column("created_at",sa.DateTime(timezone=True),server_default=sa.text("now()"),nullable=False));op.create_index("ix_suggestion_feedback_suggestion_id","suggestion_feedback",["suggestion_id"])
def downgrade():
 op.drop_index("ix_suggestion_feedback_suggestion_id",table_name="suggestion_feedback");op.drop_table("suggestion_feedback");op.drop_table("suggestion_evidence");op.drop_table("suggestion_facts");op.drop_index("ix_suggestions_match_id",table_name="suggestions");op.drop_index("ix_suggestions_profile_id",table_name="suggestions");op.drop_table("suggestions");b=op.get_bind();decision.drop(b,checkfirst=True);gstatus.drop(b,checkfirst=True);stype.drop(b,checkfirst=True)
