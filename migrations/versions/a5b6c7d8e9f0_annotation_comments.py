"""Отдельные комментарии учителя к выделенным фрагментам.

Revision ID: a5b6c7d8e9f0
Revises: f4a5b6c7d8e9
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a5b6c7d8e9f0"
down_revision: Union[str, None] = "f4a5b6c7d8e9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("review_annotations", sa.Column("comment", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("review_annotations", "comment")
