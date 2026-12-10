"""Настройки дополнительных каналов сдачи на уровне варианта.

Revision ID: e2a3b4c5d6f7
Revises: e1f2a3b4c5d6
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "e2a3b4c5d6f7"
down_revision: Union[str, None] = "e1f2a3b4c5d6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Конфиг по умолчанию для всех заданий варианта. Задание может
    # переопределить секции comment/files/code; NULL — как раньше.
    op.add_column(
        "test_templates",
        sa.Column("submission_config", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("test_templates", "submission_config")
