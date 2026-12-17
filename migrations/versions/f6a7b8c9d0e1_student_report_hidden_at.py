"""Скрытие ссылок отчёта родителя (soft-delete)."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "f6a7b8c9d0e1"
down_revision: Union[str, None] = "e2b3c4d5e6f7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("student_reports", sa.Column("hidden_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("student_reports", "hidden_at")
