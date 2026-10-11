"""Persist source files and parser metadata for material versions.

Revision ID: 20260916_0009
Revises: 20260915_0008
"""

import sqlalchemy as sa
from alembic import op


revision = "20260916_0009"
down_revision = "20260915_0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "material_versions",
        sa.Column("source_format", sa.String(20), server_default="text", nullable=False),
    )
    op.add_column("material_versions", sa.Column("source_filename", sa.String(255)))
    op.add_column("material_versions", sa.Column("source_media_type", sa.String(120)))
    op.add_column("material_versions", sa.Column("source_file_hash", sa.String(64)))
    op.add_column("material_versions", sa.Column("source_size_bytes", sa.Integer()))
    op.add_column("material_versions", sa.Column("source_blob", sa.LargeBinary()))


def downgrade() -> None:
    op.drop_column("material_versions", "source_blob")
    op.drop_column("material_versions", "source_size_bytes")
    op.drop_column("material_versions", "source_file_hash")
    op.drop_column("material_versions", "source_media_type")
    op.drop_column("material_versions", "source_filename")
    op.drop_column("material_versions", "source_format")
