"""Add uploaded media assets as task attachments.

Revision ID: f0a1b2c3d4e5
Revises: e9f0a1b2c3d4
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "f0a1b2c3d4e5"
down_revision: Union[str, None] = "e9f0a1b2c3d4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "task_files",
        sa.Column("media_asset_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_index(
        "ix_task_files_media_asset_id", "task_files", ["media_asset_id"], unique=False
    )
    op.create_foreign_key(
        "fk_task_files_media_asset_id",
        "task_files",
        "media_assets",
        ["media_asset_id"],
        ["id"],
        ondelete="CASCADE",
    )


def downgrade() -> None:
    op.drop_constraint("fk_task_files_media_asset_id", "task_files", type_="foreignkey")
    op.drop_index("ix_task_files_media_asset_id", table_name="task_files")
    op.drop_column("task_files", "media_asset_id")
