"""Create Material, immutable MaterialVersion, and Evidence tables.

Revision ID: 20260914_0002
Revises: 20260914_0001
Create Date: 2026-09-14
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20260914_0002"
down_revision = "20260914_0001"
branch_labels = None
depends_on = None


material_kind = postgresql.ENUM(
    "resume",
    "project",
    "report",
    "personal_summary",
    "other",
    name="material_kind",
    create_type=False,
)
material_status = postgresql.ENUM("active", "deleted", name="material_status", create_type=False)
material_version_status = postgresql.ENUM(
    "ready", "failed", name="material_version_status", create_type=False
)
evidence_kind = postgresql.ENUM("paragraph", "bullet", name="evidence_kind", create_type=False)


def upgrade() -> None:
    bind = op.get_bind()
    material_kind.create(bind, checkfirst=True)
    material_status.create(bind, checkfirst=True)
    material_version_status.create(bind, checkfirst=True)
    evidence_kind.create(bind, checkfirst=True)

    op.create_table(
        "materials",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("kind", material_kind, nullable=False),
        sa.Column("display_name", sa.String(length=200), nullable=False),
        sa.Column("active_version_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("status", material_status, nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["profile_id"], ["profiles.id"], ondelete="RESTRICT"),
    )
    op.create_index("ix_materials_profile_id", "materials", ["profile_id"])

    op.create_table(
        "material_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("material_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("normalized_text", sa.Text(), nullable=False),
        sa.Column("parser_version", sa.String(length=40), nullable=False),
        sa.Column("status", material_version_status, nullable=False, server_default="ready"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["profile_id"], ["profiles.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["material_id"], ["materials.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("material_id", "version_no", name="uq_material_versions_number"),
        sa.UniqueConstraint("material_id", "content_hash", name="uq_material_versions_content_hash"),
    )
    op.create_index("ix_material_versions_profile_id", "material_versions", ["profile_id"])
    op.create_index("ix_material_versions_material_id", "material_versions", ["material_id"])
    op.create_foreign_key(
        "fk_materials_active_version",
        "materials",
        "material_versions",
        ["active_version_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.create_table(
        "evidence",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("material_version_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("text_hash", sa.String(length=64), nullable=False),
        sa.Column("kind", evidence_kind, nullable=False),
        sa.Column("locator_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["profile_id"], ["profiles.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["material_version_id"], ["material_versions.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("material_version_id", "text_hash", name="uq_evidence_version_hash"),
    )
    op.create_index("ix_evidence_profile_id", "evidence", ["profile_id"])
    op.create_index("ix_evidence_material_version_id", "evidence", ["material_version_id"])


def downgrade() -> None:
    op.drop_index("ix_evidence_material_version_id", table_name="evidence")
    op.drop_index("ix_evidence_profile_id", table_name="evidence")
    op.drop_table("evidence")
    op.drop_constraint("fk_materials_active_version", "materials", type_="foreignkey")
    op.drop_index("ix_material_versions_material_id", table_name="material_versions")
    op.drop_index("ix_material_versions_profile_id", table_name="material_versions")
    op.drop_table("material_versions")
    op.drop_index("ix_materials_profile_id", table_name="materials")
    op.drop_table("materials")
    bind = op.get_bind()
    evidence_kind.drop(bind, checkfirst=True)
    material_version_status.drop(bind, checkfirst=True)
    material_status.drop(bind, checkfirst=True)
    material_kind.drop(bind, checkfirst=True)
