"""journal grade columns

Revision ID: d7e8f9a0b1c2
Revises: b8c9d0e1f2a3
Create Date: 2026-12-22 00:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "d7e8f9a0b1c2"
down_revision: Union[str, Sequence[str], None] = "b8c9d0e1f2a3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    uid = postgresql.UUID(as_uuid=True)
    op.create_table(
        "calendar_lesson_grade_columns",
        sa.Column("id", uid, primary_key=True, nullable=False),
        sa.Column("calendar_event_id", sa.Integer(), sa.ForeignKey("calendar_events.id", ondelete="CASCADE"), nullable=False),
        sa.Column("occurrence_start", sa.DateTime(), nullable=False),
        sa.Column("teacher_id", uid, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(length=120), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("min_value", sa.Integer(), nullable=True),
        sa.Column("max_value", sa.Integer(), nullable=True),
        sa.Column("assignment_id", sa.Integer(), sa.ForeignKey("assignments.id", ondelete="SET NULL"), nullable=True),
        sa.Column("source_kind", sa.String(length=16), nullable=False, server_default="manual"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("source_kind IN ('manual', 'assignment')", name="ck_calendar_lesson_grade_columns_source_kind"),
        sa.CheckConstraint("(min_value IS NULL) = (max_value IS NULL)", name="ck_calendar_lesson_grade_columns_min_max_pair"),
        sa.CheckConstraint("min_value IS NULL OR min_value <= max_value", name="ck_calendar_lesson_grade_columns_min_le_max"),
        # Нет CHECK на (assignment source => assignment_id NOT NULL): FK assignment_id
        # использует ON DELETE SET NULL, поэтому при удалении назначения колонка
        # становится осиротевшей (source_kind='assignment', assignment_id=NULL).
        # Это состояние валидно на уровне БД; API запрещает создавать/сохранять
        # assignment-колонку без assignment_id, а чтение игнорирует осиротевшие.
    )
    op.create_index("ix_calendar_lesson_grade_columns_calendar_event_id", "calendar_lesson_grade_columns", ["calendar_event_id"])
    op.create_index("ix_calendar_lesson_grade_columns_teacher_id", "calendar_lesson_grade_columns", ["teacher_id"])
    op.create_index("ix_calendar_lesson_grade_columns_assignment_id", "calendar_lesson_grade_columns", ["assignment_id"])
    op.create_index(
        "ix_calendar_lesson_grade_columns_event_occurrence",
        "calendar_lesson_grade_columns",
        ["calendar_event_id", "occurrence_start"],
    )

    op.create_table(
        "calendar_lesson_grade_cells",
        sa.Column("id", uid, primary_key=True, nullable=False),
        sa.Column("column_id", uid, sa.ForeignKey("calendar_lesson_grade_columns.id", ondelete="CASCADE"), nullable=False),
        sa.Column("student_id", uid, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("teacher_id", uid, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("value", sa.Integer(), nullable=True),
        sa.Column("score_raw", sa.Float(), nullable=True),
        sa.Column("attempt_id", uid, sa.ForeignKey("test_attempts.id", ondelete="SET NULL"), nullable=True),
        sa.Column("source", sa.String(length=16), nullable=False, server_default="manual"),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("column_id", "student_id", name="uq_calendar_lesson_grade_cell_column_student"),
        sa.CheckConstraint("source IN ('manual', 'assignment')", name="ck_calendar_lesson_grade_cells_source"),
    )
    op.create_index("ix_calendar_lesson_grade_cells_column_id", "calendar_lesson_grade_cells", ["column_id"])
    op.create_index("ix_calendar_lesson_grade_cells_student_id", "calendar_lesson_grade_cells", ["student_id"])


def downgrade() -> None:
    op.drop_index("ix_calendar_lesson_grade_cells_student_id", table_name="calendar_lesson_grade_cells")
    op.drop_index("ix_calendar_lesson_grade_cells_column_id", table_name="calendar_lesson_grade_cells")
    op.drop_table("calendar_lesson_grade_cells")

    op.drop_index("ix_calendar_lesson_grade_columns_event_occurrence", table_name="calendar_lesson_grade_columns")
    op.drop_index("ix_calendar_lesson_grade_columns_assignment_id", table_name="calendar_lesson_grade_columns")
    op.drop_index("ix_calendar_lesson_grade_columns_teacher_id", table_name="calendar_lesson_grade_columns")
    op.drop_index("ix_calendar_lesson_grade_columns_calendar_event_id", table_name="calendar_lesson_grade_columns")
    op.drop_table("calendar_lesson_grade_columns")
