"""Mark tasks created without an exam subject template.

Revision ID: a8b9c0d1e2f3
Revises: b7d4e2f1a9c3
"""
from alembic import op
import sqlalchemy as sa

revision = "a8b9c0d1e2f3"
down_revision = "b7d4e2f1a9c3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column("is_free_response", sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade() -> None:
    op.drop_column("tasks", "is_free_response")
