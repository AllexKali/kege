"""Профили новых предметов, максимумы по номерам и вводный слайд назначения.

* ``subject_profiles`` — структура предметов, созданных администратором;
* ``subject_task_settings`` — переопределение максимума баллов за номер
  задания (например, история, задание 3 — 2 балла);
* ``assignments.show_intro`` — можно ли показывать ученику вводный слайд
  с соглашениями об обозначениях.

Revision ID: e7b9c1d3f5a6
Revises: d6a8b0c2e4f9
Create Date: 2026-10-23 13:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = "e7b9c1d3f5a6"
down_revision: Union[str, None] = "d6a8b0c2e4f9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "subject_profiles",
        sa.Column("code", sa.String(length=50), nullable=False),
        sa.Column("part1_max", sa.Float(), server_default="0", nullable=False),
        sa.Column("part2_max", sa.Float(), server_default="0", nullable=False),
        sa.Column("default_source", sa.String(length=16), server_default="manual", nullable=False),
        sa.Column("manual_review", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("task_specs", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["code"], ["subjects.code"],
            name="fk_subject_profiles_subject", ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("code"),
    )

    op.create_table(
        "subject_task_settings",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("subject", sa.String(length=50), nullable=False),
        sa.Column("exam_number", sa.Integer(), nullable=False),
        sa.Column("max_score", sa.Float(), nullable=False),
        sa.ForeignKeyConstraint(
            ["subject"], ["subjects.code"],
            name="fk_subject_task_settings_subject", ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "subject", "exam_number",
            name="uq_subject_task_settings_subject_exam_number",
        ),
    )
    op.create_index(
        "ix_subject_task_settings_subject", "subject_task_settings", ["subject"]
    )

    op.add_column(
        "assignments",
        sa.Column(
            "show_intro", sa.Boolean(), server_default="true", nullable=False
        ),
    )


def downgrade() -> None:
    op.drop_column("assignments", "show_intro")
    op.drop_index("ix_subject_task_settings_subject", table_name="subject_task_settings")
    op.drop_table("subject_task_settings")
    op.drop_table("subject_profiles")
