"""add full_simulation and registration_blank_number

Revision ID: 9bac2094b9c7
Revises: f6a7b8c9d0e1
Create Date: 2026-12-18 15:46:07.106508

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '9bac2094b9c7'
down_revision: Union[str, Sequence[str], None] = 'f6a7b8c9d0e1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "assignments",
        sa.Column(
            "full_simulation",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "test_attempts",
        sa.Column(
            "registration_blank_number",
            sa.String(length=13),
            nullable=True,
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("test_attempts", "registration_blank_number")
    op.drop_column("assignments", "full_simulation")
