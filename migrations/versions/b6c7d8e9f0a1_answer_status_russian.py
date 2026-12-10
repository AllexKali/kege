"""Переименование статуса ответа на русский.

Revision ID: b6c7d8e9f0a1
Revises: a5b6c7d8e9f0
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b6c7d8e9f0a1"
down_revision: Union[str, None] = "a5b6c7d8e9f0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        sa.text(
            "UPDATE student_answers "
            "SET status = 'на_проверке' "
            "WHERE status = 'pending_review'"
        )
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            "UPDATE student_answers "
            "SET status = 'pending_review' "
            "WHERE status = 'на_проверке'"
        )
    )
