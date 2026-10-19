"""Подпись номерной группы в общем условии (stimuli.numbers)

Общее условие (stimulus) переосмыслено как «группа номеров»: блок заданий
с одним условием (информатика 19–21, история 9–12 и 16–17 и т.п.).
Колонка ``numbers`` хранит подпись группы («19–21»); NULL означает, что
подпись выводится на лету из номеров участников.

Бэкфилл: для уже существующих групп подпись вычисляется из номеров
участников (минимум–максимум по ``exam_number`` с фолбэком на ``number``).

Revision ID: b3c7d1e9f2a4
Revises: a5e8c2f6d4b1
Create Date: 2026-10-19 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "b3c7d1e9f2a4"
down_revision: Union[str, None] = "a5e8c2f6d4b1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("stimuli", sa.Column("numbers", sa.String(64), nullable=True))

    # Подпись из состава участников: «19–21», одиночный участник — «19».
    op.execute(
        sa.text(
            """
            UPDATE stimuli s
            SET numbers = CASE WHEN sub.lo = sub.hi
                               THEN sub.lo::text
                               ELSE sub.lo || '–' || sub.hi END
            FROM (
                SELECT stimulus_id,
                       min(COALESCE(exam_number, number)) AS lo,
                       max(COALESCE(exam_number, number)) AS hi
                FROM tasks
                WHERE stimulus_id IS NOT NULL
                GROUP BY stimulus_id
            ) sub
            WHERE s.id = sub.stimulus_id
              AND s.numbers IS NULL
              AND sub.lo IS NOT NULL
            """
        )
    )


def downgrade() -> None:
    op.drop_column("stimuli", "numbers")
