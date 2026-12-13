"""Add a configurable exam duration to assignments.

Revision ID: c9d0e1f2a3b4
Revises: c1d2e3f4a5b6
"""
from alembic import op
import sqlalchemy as sa

revision = "c9d0e1f2a3b4"
down_revision = "c1d2e3f4a5b6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "assignments",
        sa.Column("duration_minutes", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("assignments", "duration_minutes")
