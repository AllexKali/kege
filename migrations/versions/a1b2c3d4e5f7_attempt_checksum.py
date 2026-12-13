"""Контрольная сумма попытки (КЕГЭ).

Revision ID: a1b2c3d4e5f7
Revises: d0e1f2a3b4c5

Добавляет в ``test_attempts.checksum`` строку контрольной суммы,
сформированной на основе сохранённых ответов.
"""
from alembic import op
import sqlalchemy as sa


revision = "a1b2c3d4e5f7"
down_revision = "d0e1f2a3b4c5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "test_attempts",
        sa.Column("checksum", sa.String(length=32), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("test_attempts", "checksum")
