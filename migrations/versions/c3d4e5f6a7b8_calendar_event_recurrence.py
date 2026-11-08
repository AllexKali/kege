"""Add recurrence settings to calendar events."""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c3d4e5f6a7b8"
down_revision: Union[str, None] = "b2c3d4e5f6a7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("calendar_events", sa.Column("recurrence_interval", sa.Integer(), nullable=True))
    op.add_column("calendar_events", sa.Column("recurrence_unit", sa.String(length=8), nullable=True))
    op.add_column("calendar_events", sa.Column("recurrence_until", sa.Date(), nullable=True))
    op.add_column("calendar_events", sa.Column("recurrence_count", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("calendar_events", "recurrence_count")
    op.drop_column("calendar_events", "recurrence_until")
    op.drop_column("calendar_events", "recurrence_unit")
    op.drop_column("calendar_events", "recurrence_interval")
