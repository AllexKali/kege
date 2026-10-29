"""Mark tasks created without an exam subject template.

Revision ID: a8b9c0d1e2f3
Revises: f7c1a2b3d4e5
"""
from alembic import op
import sqlalchemy as sa

revision = "a8b9c0d1e2f3"
down_revision = "f7c1a2b3d4e5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column("is_free_response", sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade() -> None:
    op.drop_column("tasks", "is_free_response")
