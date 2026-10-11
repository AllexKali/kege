"""add max_attempts and show_answers to assignments

Revision ID: c3d7e5f1a2b4
Revises: b2f1a4c7d9e0
Create Date: 2026-10-11 10:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "c3d1e5f7a9b2"
down_revision: Union[str, None] = "b2f1a4c7d9e0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("assignments", sa.Column("max_attempts", sa.Integer(), nullable=True))
    op.add_column(
        "assignments",
        sa.Column("show_answers", sa.Boolean(), server_default=sa.text("true"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("assignments", "show_answers")
    op.drop_column("assignments", "max_attempts")
