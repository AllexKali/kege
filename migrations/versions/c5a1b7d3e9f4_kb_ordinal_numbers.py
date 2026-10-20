"""Порядковый номер задания и группы в базе знаний

У заданий (``tasks.kb_number``) и групп номеров (``stimuli.kb_number``)
появляется порядковый номер в базе знаний, уникальный внутри предмета. Он
присваивается при создании и используется для отображения («№17» у задания,
«Группа №3» у группы) и поиска в базе знаний.

Бэкфилл: существующие задания и группы нумеруются по предмету в порядке
создания (``created_at``, затем ``id`` для устойчивости).

Revision ID: c5a1b7d3e9f4
Revises: b3c7d1e9f2a4
Create Date: 2026-10-20 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "c5a1b7d3e9f4"
down_revision: Union[str, None] = "b3c7d1e9f2a4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column("kb_number", sa.Integer(), nullable=True))
    op.add_column("stimuli", sa.Column("kb_number", sa.Integer(), nullable=True))

    # Нумерация заданий по предмету в порядке создания.
    op.execute(
        sa.text(
            """
            UPDATE tasks t
            SET kb_number = numbered.rn
            FROM (
                SELECT id,
                       row_number() OVER (
                           PARTITION BY subject ORDER BY created_at, id
                       ) AS rn
                FROM tasks
            ) numbered
            WHERE t.id = numbered.id
            """
        )
    )
    # Нумерация групп по предмету в порядке создания.
    op.execute(
        sa.text(
            """
            UPDATE stimuli s
            SET kb_number = numbered.rn
            FROM (
                SELECT id,
                       row_number() OVER (
                           PARTITION BY subject ORDER BY created_at, id
                       ) AS rn
                FROM stimuli
            ) numbered
            WHERE s.id = numbered.id
            """
        )
    )

    op.create_unique_constraint(
        "uq_tasks_kb_number_subject", "tasks", ["kb_number", "subject"]
    )
    op.create_unique_constraint(
        "uq_stimuli_kb_number_subject", "stimuli", ["kb_number", "subject"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_stimuli_kb_number_subject", "stimuli", type_="unique")
    op.drop_constraint("uq_tasks_kb_number_subject", "tasks", type_="unique")
    op.drop_column("stimuli", "kb_number")
    op.drop_column("tasks", "kb_number")
