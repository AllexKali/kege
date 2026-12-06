"""Домашние задания для отдельных вхождений календаря.

Revision ID: b4d5e6f7a8b9
Revises: a4c1e2f3b5d6
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "b4d5e6f7a8b9"
down_revision: Union[str, None] = "a4c1e2f3b5d6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "calendar_homework",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("event_id", sa.Integer(), nullable=False),
        sa.Column("occurrence_start", sa.DateTime(), nullable=False),
        sa.Column("assignment_id", sa.Integer(), nullable=True),
        sa.Column("variant_id", sa.Integer(), nullable=True),
        sa.Column("title", sa.String(length=200), nullable=True),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("sort_order", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "assignment_id IS NULL OR variant_id IS NULL",
            name="ck_calendar_homework_one_target",
        ),
        sa.ForeignKeyConstraint(["event_id"], ["calendar_events.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["assignment_id"], ["assignments.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["variant_id"], ["test_templates.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_calendar_homework_event_id", "calendar_homework", ["event_id"], unique=False
    )
    op.create_index(
        "ix_calendar_homework_assignment_id", "calendar_homework", ["assignment_id"], unique=False
    )
    op.create_index(
        "ix_calendar_homework_variant_id", "calendar_homework", ["variant_id"], unique=False
    )
    op.create_index(
        "ix_calendar_homework_event_occurrence",
        "calendar_homework",
        ["event_id", "occurrence_start"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_calendar_homework_event_occurrence", table_name="calendar_homework"
    )
    op.drop_index("ix_calendar_homework_variant_id", table_name="calendar_homework")
    op.drop_index("ix_calendar_homework_assignment_id", table_name="calendar_homework")
    op.drop_index("ix_calendar_homework_event_id", table_name="calendar_homework")
    op.drop_table("calendar_homework")
