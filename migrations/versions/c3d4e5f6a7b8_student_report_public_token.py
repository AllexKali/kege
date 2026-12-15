"""Хранить публичную ссылку отчёта для повторного копирования."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "c3d4e5f6a7b8"
down_revision: Union[str, None] = "b1c2d3e4f5a6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("student_reports", sa.Column("public_token", sa.String(length=255), nullable=True))


def downgrade() -> None:
    op.drop_column("student_reports", "public_token")
