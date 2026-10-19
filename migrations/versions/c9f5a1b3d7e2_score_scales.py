"""Шкала перевода первичного балла в тестовый (ТЗ, разделы 4.2, 13, 18.5).

Этап 5. Добавляет таблицу ``score_scales`` — для предмета и года набор пар
«первичный балл → тестовый балл». Аналитика и разбор попытки показывают итог
в тестовых баллах (например, 100-балльная шкала информатики).

Всё обратно совместимо: таблица новая, существующие данные не меняются, а
пока шкала не задана, аналитика просто не показывает тестовый балл.

Revision ID: c9f5a1b3d7e2
Revises: b8e4f0a2c6d3
Create Date: 2026-10-17 21:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = "c9f5a1b3d7e2"
down_revision: Union[str, None] = "b8e4f0a2c6d3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "score_scales",
        sa.Column("id", sa.Integer(), autoincrement=True, primary_key=True),
        sa.Column("subject", sa.String(length=50), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("primary_score", sa.Integer(), nullable=False),
        sa.Column("test_score", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["subject"], ["subjects.code"],
            name="fk_score_scales_subject", ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "subject", "year", "primary_score",
            name="uq_score_scales_subject_year_primary",
        ),
    )
    op.create_index("ix_score_scales_subject", "score_scales", ["subject"])
    op.create_index("ix_score_scales_year", "score_scales", ["year"])


def downgrade() -> None:
    op.drop_index("ix_score_scales_year", table_name="score_scales")
    op.drop_index("ix_score_scales_subject", table_name="score_scales")
    op.drop_table("score_scales")