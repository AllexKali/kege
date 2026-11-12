"""Add tutor cabinet fields and tables.

Revision ID: d1a2b3c4e5f6
Revises: f0a1b2c3d4e5
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "d1a2b3c4e5f6"
down_revision: Union[str, None] = "f0a1b2c3d4e5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # --- профиль ученика: поля кабинета ---------------------------------
    op.add_column("student_profiles", sa.Column("display_name", sa.String(length=150), nullable=True))
    op.add_column("student_profiles", sa.Column("subject_code", sa.String(length=50), nullable=True))
    op.add_column(
        "student_profiles",
        sa.Column("status", sa.String(length=16), server_default="active", nullable=False),
    )
    op.add_column("student_profiles", sa.Column("start_level", sa.String(length=100), nullable=True))
    op.add_column("student_profiles", sa.Column("lesson_format", sa.String(length=200), nullable=True))
    op.add_column("student_profiles", sa.Column("parent_name", sa.String(length=150), nullable=True))
    op.add_column("student_profiles", sa.Column("parent_phone", sa.String(length=50), nullable=True))
    op.add_column("student_profiles", sa.Column("parent_summary", sa.Text(), nullable=True))
    op.add_column("student_profiles", sa.Column("meeting_url", sa.String(length=1000), nullable=True))
    op.add_column("student_profiles", sa.Column("board_url", sa.String(length=1000), nullable=True))
    op.add_column(
        "student_profiles",
        sa.Column("resources", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False),
    )
    op.add_column("student_profiles", sa.Column("teacher_note", sa.Text(), nullable=True))
    op.add_column("student_profiles", sa.Column("started_at", sa.Date(), nullable=True))
    op.create_foreign_key(
        "fk_student_profiles_subject_code",
        "student_profiles",
        "subjects",
        ["subject_code"],
        ["code"],
        ondelete="SET NULL",
    )
    op.create_index("ix_student_profiles_subject_code", "student_profiles", ["subject_code"])

    # --- цели ------------------------------------------------------------
    op.create_table(
        "student_goals",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("student_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("current_value", sa.String(length=100), nullable=True),
        sa.Column("target_value", sa.String(length=100), nullable=True),
        sa.Column("unit", sa.String(length=32), nullable=True),
        sa.Column("deadline", sa.Date(), nullable=True),
        sa.Column("status", sa.String(length=16), server_default="active", nullable=False),
        sa.Column("order", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["student_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_student_goals_student_id", "student_goals", ["student_id"])
    op.create_index(
        "ix_student_goals_student_status_order", "student_goals", ["student_id", "status", "order"]
    )

    # --- прогресс --------------------------------------------------------
    op.create_table(
        "student_progress_entries",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("student_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("metric_key", sa.String(length=64), nullable=False),
        sa.Column("label", sa.String(length=150), nullable=False),
        sa.Column("unit", sa.String(length=32), nullable=True),
        sa.Column("direction", sa.String(length=8), server_default="up", nullable=False),
        sa.Column("target_value", sa.Float(), nullable=True),
        sa.Column("value", sa.Float(), nullable=False),
        sa.Column("measured_at", sa.Date(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["student_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "student_id", "metric_key", "measured_at",
            name="uq_student_progress_student_metric_date",
        ),
    )
    op.create_index(
        "ix_student_progress_entries_student_id", "student_progress_entries", ["student_id"]
    )
    op.create_index(
        "ix_student_progress_student_measured",
        "student_progress_entries",
        ["student_id", "measured_at"],
    )

    # --- маршрут ---------------------------------------------------------
    op.create_table(
        "student_plan_items",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("student_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("month", sa.Date(), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("goal_id", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=16), server_default="planned", nullable=False),
        sa.Column("order", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["student_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["goal_id"], ["student_goals.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_student_plan_items_student_id", "student_plan_items", ["student_id"])
    op.create_index("ix_student_plan_items_goal_id", "student_plan_items", ["goal_id"])
    op.create_index(
        "ix_student_plan_student_month_order", "student_plan_items", ["student_id", "month", "order"]
    )

    # --- пакеты ----------------------------------------------------------
    op.create_table(
        "student_packages",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("student_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("title", sa.String(length=150), nullable=False),
        sa.Column("lessons_total", sa.Integer(), nullable=False),
        sa.Column("amount", sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column("paid_at", sa.DateTime(), nullable=True),
        sa.Column("starts_on", sa.Date(), nullable=True),
        sa.Column("ends_on", sa.Date(), nullable=True),
        sa.Column("status", sa.String(length=16), server_default="active", nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["student_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_student_packages_student_id", "student_packages", ["student_id"])
    op.create_index(
        "ix_student_packages_student_status", "student_packages", ["student_id", "status"]
    )

    # --- записи уроков ---------------------------------------------------
    op.create_table(
        "lesson_records",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("event_id", sa.Integer(), nullable=False),
        sa.Column("occurrence_start", sa.DateTime(), nullable=False),
        sa.Column("topic", sa.String(length=255), nullable=True),
        sa.Column("status", sa.String(length=16), server_default="planned", nullable=False),
        sa.Column("paid_status", sa.String(length=16), server_default="unpaid", nullable=False),
        sa.Column("package_id", sa.Integer(), nullable=True),
        sa.Column("price", sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column("paid_at", sa.DateTime(), nullable=True),
        sa.Column("homework_text", sa.Text(), nullable=True),
        sa.Column("mastery", sa.Integer(), nullable=True),
        sa.Column("teacher_note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["event_id"], ["calendar_events.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["package_id"], ["student_packages.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "event_id", "occurrence_start", name="uq_lesson_records_event_occurrence"
        ),
    )
    op.create_index("ix_lesson_records_event_id", "lesson_records", ["event_id"])
    op.create_index("ix_lesson_records_package_id", "lesson_records", ["package_id"])
    op.create_index(
        "ix_lesson_records_paid_occurrence", "lesson_records", ["paid_status", "occurrence_start"]
    )

    # --- задания ученику -------------------------------------------------
    op.create_table(
        "student_tasks",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("student_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("lesson_id", sa.Integer(), nullable=True),
        sa.Column("kind", sa.String(length=16), server_default="weekly", nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "steps",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("due_at", sa.DateTime(), nullable=True),
        sa.Column("status", sa.String(length=16), server_default="assigned", nullable=False),
        sa.Column("submission_text", sa.Text(), nullable=True),
        sa.Column("feedback", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("submitted_at", sa.DateTime(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["student_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["lesson_id"], ["lesson_records.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_student_tasks_student_id", "student_tasks", ["student_id"])
    op.create_index("ix_student_tasks_lesson_id", "student_tasks", ["lesson_id"])
    op.create_index(
        "ix_student_tasks_student_status_due", "student_tasks", ["student_id", "status", "due_at"]
    )

    # --- публичные ссылки ------------------------------------------------
    op.create_table(
        "report_share_links",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("student_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_by_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("label", sa.String(length=150), nullable=True),
        sa.Column(
            "sections",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[\"progress\", \"goals\", \"lessons\", \"homework\"]'::jsonb"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(), nullable=True),
        sa.Column("revoked_at", sa.DateTime(), nullable=True),
        sa.Column("last_accessed_at", sa.DateTime(), nullable=True),
        sa.Column("access_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("pin_hash", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["student_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_report_share_links_student_id", "report_share_links", ["student_id"])
    op.create_index("ix_report_share_links_created_by_id", "report_share_links", ["created_by_id"])
    op.create_index(
        "ix_report_share_links_token_hash", "report_share_links", ["token_hash"], unique=True
    )
    op.create_index(
        "ix_report_share_links_student_revoked", "report_share_links", ["student_id", "revoked_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_report_share_links_student_revoked", table_name="report_share_links")
    op.drop_index("ix_report_share_links_token_hash", table_name="report_share_links")
    op.drop_index("ix_report_share_links_created_by_id", table_name="report_share_links")
    op.drop_index("ix_report_share_links_student_id", table_name="report_share_links")
    op.drop_table("report_share_links")

    op.drop_index("ix_student_tasks_student_status_due", table_name="student_tasks")
    op.drop_index("ix_student_tasks_lesson_id", table_name="student_tasks")
    op.drop_index("ix_student_tasks_student_id", table_name="student_tasks")
    op.drop_table("student_tasks")

    op.drop_index("ix_lesson_records_paid_occurrence", table_name="lesson_records")
    op.drop_index("ix_lesson_records_package_id", table_name="lesson_records")
    op.drop_index("ix_lesson_records_event_id", table_name="lesson_records")
    op.drop_table("lesson_records")

    op.drop_index("ix_student_packages_student_status", table_name="student_packages")
    op.drop_index("ix_student_packages_student_id", table_name="student_packages")
    op.drop_table("student_packages")

    op.drop_index("ix_student_plan_student_month_order", table_name="student_plan_items")
    op.drop_index("ix_student_plan_items_goal_id", table_name="student_plan_items")
    op.drop_index("ix_student_plan_items_student_id", table_name="student_plan_items")
    op.drop_table("student_plan_items")

    op.drop_index("ix_student_progress_student_measured", table_name="student_progress_entries")
    op.drop_index("ix_student_progress_entries_student_id", table_name="student_progress_entries")
    op.drop_table("student_progress_entries")

    op.drop_index("ix_student_goals_student_status_order", table_name="student_goals")
    op.drop_index("ix_student_goals_student_id", table_name="student_goals")
    op.drop_table("student_goals")

    op.drop_index("ix_student_profiles_subject_code", table_name="student_profiles")
    op.drop_constraint("fk_student_profiles_subject_code", "student_profiles", type_="foreignkey")
    op.drop_column("student_profiles", "started_at")
    op.drop_column("student_profiles", "teacher_note")
    op.drop_column("student_profiles", "resources")
    op.drop_column("student_profiles", "board_url")
    op.drop_column("student_profiles", "meeting_url")
    op.drop_column("student_profiles", "parent_summary")
    op.drop_column("student_profiles", "parent_phone")
    op.drop_column("student_profiles", "parent_name")
    op.drop_column("student_profiles", "lesson_format")
    op.drop_column("student_profiles", "start_level")
    op.drop_column("student_profiles", "status")
    op.drop_column("student_profiles", "subject_code")
    op.drop_column("student_profiles", "display_name")
