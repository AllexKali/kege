"""Drop task_files.local_path (files are no longer stored locally)

Revision ID: f7c1a2b3d4e5
Revises: e6b8c0d2f4a6
Create Date: 2026-10-13 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "f7c1a2b3d4e5"
down_revision: Union[str, None] = "e6b8c0d2f4a6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Файлы заданий больше не кэшируются на диске — всегда скачиваются с kompege.ru.
    op.drop_column("task_files", "local_path")


def downgrade() -> None:
    op.add_column(
        "task_files",
        sa.Column("local_path", sa.String(length=500), nullable=True),
    )
