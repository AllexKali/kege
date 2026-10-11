"""add initial_password to users

Revision ID: b2f1a4c7d9e0
Revises: 61d9d1cebf7a
Create Date: 2026-10-11 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "b2f1a4c7d9e0"
down_revision: Union[str, None] = "61d9d1cebf7a"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("initial_password", sa.String(length=100), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "initial_password")
