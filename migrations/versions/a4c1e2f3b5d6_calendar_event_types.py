"""Add event types to calendar events and overrides."""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a4c1e2f3b5d6"
down_revision: Union[str, None] = "f0a1b2c3d4e5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "calendar_events",
        sa.Column(
            "event_type",
            sa.String(length=50),
            server_default="Занятие",
            nullable=False,
        ),
    )
    op.add_column(
        "calendar_event_overrides",
        sa.Column("event_type", sa.String(length=50), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("calendar_event_overrides", "event_type")
    op.drop_column("calendar_events", "event_type")
