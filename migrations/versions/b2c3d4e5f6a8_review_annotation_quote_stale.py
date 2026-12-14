"""Флаг устаревшей цитаты замечания."""
from alembic import op
import sqlalchemy as sa

revision = "b2c3d4e5f6a8"
down_revision = "a1b2c3d4e5f7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "review_annotations",
        sa.Column("quote_stale", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.alter_column("review_annotations", "quote_stale", server_default=None)


def downgrade() -> None:
    op.drop_column("review_annotations", "quote_stale")
