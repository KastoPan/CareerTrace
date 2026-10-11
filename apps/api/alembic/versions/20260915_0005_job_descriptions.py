"""Create versioned JD and Requirement storage.

Revision ID: 20260915_0005
Revises: 20260914_0004
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20260915_0005"
down_revision = "20260914_0004"
branch_labels = None
depends_on = None

def enum(name, *values): return postgresql.ENUM(*values, name=name, create_type=False)
rt = enum("requirement_type", "responsibility", "must_have", "preferred", "qualification", "implicit")
ri = enum("requirement_importance", "critical", "high", "normal")
cd = enum("capability_dimension", "technical_skill", "project_experience", "domain_knowledge", "collaboration", "education", "other")
ex = enum("requirement_explicitness", "explicit", "implicit")
us = enum("requirement_user_status", "normal", "edited", "ignored")

def upgrade():
    bind = op.get_bind()
    for item in (rt, ri, cd, ex, us): item.create(bind, checkfirst=True)
    op.create_table("job_descriptions", sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True), sa.Column("profile_id", postgresql.UUID(as_uuid=True), nullable=False), sa.Column("display_name", sa.String(200), nullable=False), sa.Column("company", sa.String(200)), sa.Column("location", sa.String(200)), sa.Column("source_url", sa.String(2000)), sa.Column("active_version_id", postgresql.UUID(as_uuid=True)), sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False), sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False), sa.ForeignKeyConstraint(["profile_id"],["profiles.id"]))
    op.create_index("ix_job_descriptions_profile_id", "job_descriptions", ["profile_id"])
    op.create_table("job_description_versions", sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True), sa.Column("profile_id", postgresql.UUID(as_uuid=True), nullable=False), sa.Column("job_description_id", postgresql.UUID(as_uuid=True), nullable=False), sa.Column("version_no", sa.Integer, nullable=False), sa.Column("raw_text", sa.Text, nullable=False), sa.Column("content_hash", sa.String(64), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False), sa.ForeignKeyConstraint(["profile_id"],["profiles.id"]), sa.ForeignKeyConstraint(["job_description_id"],["job_descriptions.id"]), sa.UniqueConstraint("job_description_id","version_no",name="uq_jd_versions_number"), sa.UniqueConstraint("job_description_id","content_hash",name="uq_jd_versions_content_hash"))
    op.create_index("ix_jd_versions_profile_id", "job_description_versions", ["profile_id"]); op.create_index("ix_jd_versions_job_description_id", "job_description_versions", ["job_description_id"]); op.create_foreign_key("fk_jd_active_version", "job_descriptions", "job_description_versions", ["active_version_id"], ["id"])
    op.create_table("requirements", sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True), sa.Column("profile_id", postgresql.UUID(as_uuid=True), nullable=False), sa.Column("jd_version_id", postgresql.UUID(as_uuid=True), nullable=False), sa.Column("statement", sa.Text, nullable=False), sa.Column("requirement_type", rt, nullable=False), sa.Column("importance", ri, nullable=False), sa.Column("capability_dimension", cd, nullable=False), sa.Column("keywords", postgresql.JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")), sa.Column("explicitness", ex, nullable=False), sa.Column("locator_json", postgresql.JSONB, nullable=False), sa.Column("user_status", us, nullable=False, server_default="normal"), sa.Column("revision", sa.Integer, nullable=False, server_default="1"), sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False), sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False), sa.ForeignKeyConstraint(["profile_id"],["profiles.id"]), sa.ForeignKeyConstraint(["jd_version_id"],["job_description_versions.id"]))
    op.create_index("ix_requirements_profile_id", "requirements", ["profile_id"]); op.create_index("ix_requirements_jd_version_id", "requirements", ["jd_version_id"])

def downgrade():
    op.drop_index("ix_requirements_jd_version_id", table_name="requirements"); op.drop_index("ix_requirements_profile_id", table_name="requirements"); op.drop_table("requirements"); op.drop_constraint("fk_jd_active_version","job_descriptions",type_="foreignkey"); op.drop_index("ix_jd_versions_job_description_id",table_name="job_description_versions"); op.drop_index("ix_jd_versions_profile_id",table_name="job_description_versions"); op.drop_table("job_description_versions"); op.drop_index("ix_job_descriptions_profile_id",table_name="job_descriptions"); op.drop_table("job_descriptions")
    bind=op.get_bind()
    for item in (us,ex,cd,ri,rt): item.drop(bind,checkfirst=True)
