"""Настройки шкалы перевода: максимум первичного балла (ТЗ, разделы 4.2, 13).

Максимум первичного балла может отличаться у предметов и меняться по годам,
поэтому храним его рядом со шкалой в таблице ``score_scale_settings``. Если
настройки для пары (предмет, год) нет, API использует максимум из профиля
предмета — поведение существующих шкал не меняется.

Revision ID: d6a8b0c2e4f9
Revises: c5a1b7d3e9f4
Create Date: 2026-10-23 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "d6a8b0c2e4f9"
down_revision: Union[str, None] = "c5a1b7d3e9f4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "score_scale_settings",
        sa.Column("id", sa.Integer(), autoincrement=True, primary_key=True),
        sa.Column("subject", sa.String(length=50), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("max_primary_score", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["subject"], ["subjects.code"],
            name="fk_score_scale_settings_subject", ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "subject", "year",
            name="uq_score_scale_settings_subject_year",
        ),
    )
    op.create_index(
        "ix_score_scale_settings_subject", "score_scale_settings", ["subject"]
    )
    op.create_index(
        "ix_score_scale_settings_year", "score_scale_settings", ["year"]
    )


def downgrade() -> None:
    op.drop_index("ix_score_scale_settings_year", table_name="score_scale_settings")
    op.drop_index("ix_score_scale_settings_subject", table_name="score_scale_settings")
    op.drop_table("score_scale_settings")
