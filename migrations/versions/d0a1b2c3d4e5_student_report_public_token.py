"""Хранить публичную ссылку отчёта для повторного копирования.

Revision ID: d0a1b2c3d4e5
Revises: b1c2d3e4f5a7
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "d0a1b2c3d4e5"
down_revision: Union[str, None] = "b1c2d3e4f5a7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_public_token() -> bool:
    """Проверить наличие student_reports.public_token без падения на старой схеме."""
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("student_reports"):
        return False
    return any(col["name"] == "public_token" for col in inspector.get_columns("student_reports"))


def upgrade() -> None:
    if not _has_public_token():
        op.add_column(
            "student_reports",
            sa.Column("public_token", sa.String(length=255), nullable=True),
        )


def downgrade() -> None:
    if _has_public_token():
        op.drop_column("student_reports", "public_token")
