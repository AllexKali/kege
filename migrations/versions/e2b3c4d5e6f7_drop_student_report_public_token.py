"""Удалить открытый публичный токен отчёта (храним только SHA-256).

Revision ID: e2b3c4d5e6f7
Revises: d0a1b2c3d4e5
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "e2b3c4d5e6f7"
down_revision: Union[str, None] = "d0a1b2c3d4e5"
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
    if _has_public_token():
        op.drop_column("student_reports", "public_token")


def downgrade() -> None:
    if not _has_public_token():
        op.add_column(
            "student_reports",
            sa.Column("public_token", sa.String(length=255), nullable=True),
        )
