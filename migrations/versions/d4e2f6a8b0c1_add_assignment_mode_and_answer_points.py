"""Add assignment mode and per-answer status/points

Revision ID: d4e2f6a8b0c1
Revises: c3d1e5f7a9b2
Create Date: 2026-10-11 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "d4e2f6a8b0c1"
down_revision: Union[str, None] = "c3d1e5f7a9b2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Режим прохождения назначения: тренажёр или проверочная.
    op.add_column(
        "assignments",
        sa.Column("mode", sa.String(length=16), server_default="exam", nullable=False),
    )
    # Статус и баллы за отдельный ответ ученика (поддержка частичных ответов 26/27).
    op.add_column(
        "student_answers",
        sa.Column("status", sa.String(length=16), server_default="incorrect", nullable=False),
    )
    op.add_column(
        "student_answers",
        sa.Column("points", sa.Float(), server_default="0", nullable=False),
    )
    # Бэкфилл уже сохранённых ответов: раньше каждый верный ответ весил 1 балл.
    op.execute(
        "UPDATE student_answers SET status = 'correct', points = 1 WHERE is_correct = true"
    )


def downgrade() -> None:
    op.drop_column("student_answers", "points")
    op.drop_column("student_answers", "status")
    op.drop_column("assignments", "mode")
