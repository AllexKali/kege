"""Кабинет репетитора (MVP): настройки, пакеты, оплаты, занятия, посещаемость, ДЗ.

Revision ID: a7b8c9d0e1f2
Revises: 9bac2094b9c7
Create Date: 2026-12-21 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "a7b8c9d0e1f2"
down_revision: Union[str, Sequence[str], None] = "9bac2094b9c7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    uid = postgresql.UUID(as_uuid=True)
    now = sa.text("now()")
    money = sa.Numeric(12, 2)

    op.create_table(
        "tutor_settings",
        sa.Column("id", uid, primary_key=True),
        sa.Column(
            "teacher_id",
            uid,
            sa.ForeignKeyConstraint(["teacher_id"], ["users.id"], ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "expired_payment_policy",
            sa.String(length=24),
            server_default="warning_only",
            nullable=False,
        ),
        sa.Column(
            "deducting_statuses",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text(
                """'["проведено", "неявка_поздняя_отмена"]'::jsonb"""
            ),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(), server_default=now, nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=now, nullable=False),
        sa.CheckConstraint(
            "expired_payment_policy IN ('warning_only', 'block_deduction', 'ignore_in_balance')",
            name="ck_tutor_settings_expired_policy",
        ),
        sa.UniqueConstraint("teacher_id", name="uq_tutor_settings_teacher"),
    )
    op.create_index("ix_tutor_settings_teacher_id", "tutor_settings", ["teacher_id"])

    op.create_table(
        "tutor_packages",
        sa.Column("id", uid, primary_key=True),
        sa.Column(
            "teacher_id",
            uid,
            sa.ForeignKeyConstraint(["teacher_id"], ["users.id"], ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("balance_type", sa.String(length=16), nullable=False),
        sa.Column("lessons_count", sa.Integer(), nullable=False),
        sa.Column("package_price", money, nullable=True),
        sa.Column("participant_price", money, nullable=True),
        sa.Column("duration_minutes", sa.Integer(), nullable=True),
        sa.Column(
            "validity_type",
            sa.String(length=16),
            server_default="unlimited",
            nullable=False,
        ),
        sa.Column("validity_value", sa.Integer(), nullable=True),
        sa.Column(
            "is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False
        ),
        sa.Column("created_at", sa.DateTime(), server_default=now, nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=now, nullable=False),
        sa.CheckConstraint(
            "balance_type IN ('individual', 'group')",
            name="ck_tutor_packages_balance_type",
        ),
        sa.CheckConstraint(
            "validity_type IN ('unlimited', 'days', 'months')",
            name="ck_tutor_packages_validity_type",
        ),
        sa.CheckConstraint("lessons_count > 0", name="ck_tutor_packages_lessons_count"),
        sa.CheckConstraint(
            "(validity_type = 'unlimited' AND validity_value IS NULL) OR "
            "(validity_type IN ('days', 'months') AND validity_value > 0)",
            name="ck_tutor_packages_validity_value",
        ),
    )
    op.create_index("ix_tutor_packages_teacher_id", "tutor_packages", ["teacher_id"])
    op.create_index("ix_tutor_packages_balance_type", "tutor_packages", ["balance_type"])
    op.create_index(
        "ix_tutor_packages_teacher_active", "tutor_packages", ["teacher_id", "is_active"]
    )

    op.create_table(
        "tutor_payments",
        sa.Column("id", uid, primary_key=True),
        sa.Column(
            "teacher_id",
            uid,
            sa.ForeignKeyConstraint(["teacher_id"], ["users.id"], ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "student_id",
            uid,
            sa.ForeignKeyConstraint(["student_id"], ["users.id"], ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "group_id",
            sa.Integer(),
            sa.ForeignKeyConstraint(["group_id"], ["groups.id"], ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "package_id",
            uid,
            sa.ForeignKeyConstraint(
                ["package_id"], ["tutor_packages.id"], ondelete="SET NULL"
            ),
            nullable=True,
        ),
        sa.Column("package_name", sa.String(length=150), nullable=True),
        sa.Column("paid_at", sa.DateTime(), nullable=False),
        sa.Column("lessons_count", sa.Integer(), nullable=False),
        sa.Column("amount", money, nullable=True),
        sa.Column("valid_until", sa.DateTime(), nullable=True),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=now, nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=now, nullable=False),
        sa.CheckConstraint(
            "(student_id IS NULL) <> (group_id IS NULL)",
            name="ck_tutor_payments_single_target",
        ),
        sa.CheckConstraint(
            "lessons_count > 0", name="ck_tutor_payments_lessons_count"
        ),
    )
    op.create_index("ix_tutor_payments_teacher_id", "tutor_payments", ["teacher_id"])
    op.create_index("ix_tutor_payments_student_id", "tutor_payments", ["student_id"])
    op.create_index("ix_tutor_payments_group_id", "tutor_payments", ["group_id"])
    op.create_index("ix_tutor_payments_package_id", "tutor_payments", ["package_id"])
    op.create_index("ix_tutor_payments_valid_until", "tutor_payments", ["valid_until"])
    op.create_index(
        "ix_tutor_payments_teacher_paid_at", "tutor_payments", ["teacher_id", "paid_at"]
    )
    op.create_index(
        "ix_tutor_payments_student_paid_at", "tutor_payments", ["student_id", "paid_at"]
    )
    op.create_index(
        "ix_tutor_payments_group_paid_at", "tutor_payments", ["group_id", "paid_at"]
    )

    op.create_table(
        "tutor_lessons",
        sa.Column("id", uid, primary_key=True),
        sa.Column(
            "teacher_id",
            uid,
            sa.ForeignKeyConstraint(["teacher_id"], ["users.id"], ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "student_id",
            uid,
            sa.ForeignKeyConstraint(["student_id"], ["users.id"], ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "group_id",
            sa.Integer(),
            sa.ForeignKeyConstraint(["group_id"], ["groups.id"], ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("starts_at", sa.DateTime(), nullable=False),
        sa.Column("duration_minutes", sa.Integer(), nullable=False),
        sa.Column("lesson_type", sa.String(length=24), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("topic", sa.String(length=255), nullable=True),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=now, nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=now, nullable=False),
        sa.CheckConstraint(
            "(student_id IS NULL) <> (group_id IS NULL)",
            name="ck_tutor_lessons_single_target",
        ),
        sa.CheckConstraint(
            "lesson_type IN ('репетиторское', 'нерепетиторское')",
            name="ck_tutor_lessons_type",
        ),
        sa.CheckConstraint(
            "status IN ('запланировано', 'проведено', 'отменено', 'неявка_поздняя_отмена')",
            name="ck_tutor_lessons_status",
        ),
        sa.CheckConstraint(
            "duration_minutes > 0", name="ck_tutor_lessons_duration"
        ),
    )
    op.create_index("ix_tutor_lessons_teacher_id", "tutor_lessons", ["teacher_id"])
    op.create_index("ix_tutor_lessons_student_id", "tutor_lessons", ["student_id"])
    op.create_index("ix_tutor_lessons_group_id", "tutor_lessons", ["group_id"])
    op.create_index("ix_tutor_lessons_lesson_type", "tutor_lessons", ["lesson_type"])
    op.create_index("ix_tutor_lessons_status", "tutor_lessons", ["status"])
    op.create_index(
        "ix_tutor_lessons_teacher_starts_at", "tutor_lessons", ["teacher_id", "starts_at"]
    )
    op.create_index(
        "ix_tutor_lessons_student_starts_at", "tutor_lessons", ["student_id", "starts_at"]
    )
    op.create_index(
        "ix_tutor_lessons_group_starts_at", "tutor_lessons", ["group_id", "starts_at"]
    )
    op.create_index(
        "ix_tutor_lessons_teacher_status", "tutor_lessons", ["teacher_id", "status"]
    )

    op.create_table(
        "tutor_attendance",
        sa.Column("id", uid, primary_key=True),
        sa.Column(
            "teacher_id",
            uid,
            sa.ForeignKeyConstraint(["teacher_id"], ["users.id"], ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "lesson_id",
            uid,
            sa.ForeignKeyConstraint(
                ["lesson_id"], ["tutor_lessons.id"], ondelete="CASCADE"
            ),
            nullable=False,
        ),
        sa.Column(
            "student_id",
            uid,
            sa.ForeignKeyConstraint(["student_id"], ["users.id"], ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "attendance",
            sa.String(length=40),
            server_default="не отмечен",
            nullable=False,
        ),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=now, nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=now, nullable=False),
        sa.UniqueConstraint(
            "lesson_id", "student_id", name="uq_tutor_attendance_lesson_student"
        ),
        sa.CheckConstraint(
            "attendance IN ('не отмечен', 'был', 'не был', "
            "'предупредил_уважительная_причина', 'болеет')",
            name="ck_tutor_attendance_status",
        ),
    )
    op.create_index("ix_tutor_attendance_teacher_id", "tutor_attendance", ["teacher_id"])
    op.create_index("ix_tutor_attendance_lesson_id", "tutor_attendance", ["lesson_id"])
    op.create_index(
        "ix_tutor_attendance_teacher_student",
        "tutor_attendance",
        ["teacher_id", "student_id"],
    )

    op.create_table(
        "tutor_homework",
        sa.Column("id", uid, primary_key=True),
        sa.Column(
            "teacher_id",
            uid,
            sa.ForeignKeyConstraint(["teacher_id"], ["users.id"], ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "student_id",
            uid,
            sa.ForeignKeyConstraint(["student_id"], ["users.id"], ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "group_id",
            sa.Integer(),
            sa.ForeignKeyConstraint(["group_id"], ["groups.id"], ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "lesson_id",
            uid,
            sa.ForeignKeyConstraint(
                ["lesson_id"], ["tutor_lessons.id"], ondelete="SET NULL"
            ),
            nullable=True,
        ),
        sa.Column(
            "assignment_id",
            sa.Integer(),
            sa.ForeignKeyConstraint(
                ["assignment_id"], ["assignments.id"], ondelete="SET NULL"
            ),
            nullable=True,
        ),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("due_at", sa.DateTime(), nullable=True),
        sa.Column(
            "status", sa.String(length=16), server_default="задано", nullable=False
        ),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=now, nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=now, nullable=False),
        sa.CheckConstraint(
            "student_id IS NOT NULL OR group_id IS NOT NULL OR lesson_id IS NOT NULL",
            name="ck_tutor_homework_target",
        ),
        sa.CheckConstraint(
            "status IN ('задано', 'сдано', 'проверено')",
            name="ck_tutor_homework_status",
        ),
    )
    op.create_index("ix_tutor_homework_teacher_id", "tutor_homework", ["teacher_id"])
    op.create_index("ix_tutor_homework_student_id", "tutor_homework", ["student_id"])
    op.create_index("ix_tutor_homework_group_id", "tutor_homework", ["group_id"])
    op.create_index("ix_tutor_homework_lesson_id", "tutor_homework", ["lesson_id"])
    op.create_index("ix_tutor_homework_assignment_id", "tutor_homework", ["assignment_id"])
    op.create_index(
        "ix_tutor_homework_teacher_due_at", "tutor_homework", ["teacher_id", "due_at"]
    )
    op.create_index(
        "ix_tutor_homework_student_status", "tutor_homework", ["student_id", "status"]
    )
    op.create_index(
        "ix_tutor_homework_group_status", "tutor_homework", ["group_id", "status"]
    )

    with op.batch_alter_table("media_assets") as batch_op:
        batch_op.add_column(sa.Column("tutor_homework_id", postgresql.UUID(as_uuid=True), nullable=True))
        batch_op.create_index("ix_media_assets_tutor_homework_id", ["tutor_homework_id"], unique=False)
        batch_op.create_foreign_key(
            "fk_media_assets_tutor_homework_id",
            "tutor_homework",
            ["tutor_homework_id"],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    with op.batch_alter_table("media_assets") as batch_op:
        batch_op.drop_constraint("fk_media_assets_tutor_homework_id", type_="foreignkey")
        batch_op.drop_index("ix_media_assets_tutor_homework_id")
        batch_op.drop_column("tutor_homework_id")

    op.drop_index("ix_tutor_homework_group_status", table_name="tutor_homework")
    op.drop_index("ix_tutor_homework_student_status", table_name="tutor_homework")
    op.drop_index("ix_tutor_homework_teacher_due_at", table_name="tutor_homework")
    op.drop_index("ix_tutor_homework_assignment_id", table_name="tutor_homework")
    op.drop_index("ix_tutor_homework_lesson_id", table_name="tutor_homework")
    op.drop_index("ix_tutor_homework_group_id", table_name="tutor_homework")
    op.drop_index("ix_tutor_homework_student_id", table_name="tutor_homework")
    op.drop_index("ix_tutor_homework_teacher_id", table_name="tutor_homework")
    op.drop_table("tutor_homework")

    op.drop_index("ix_tutor_attendance_teacher_student", table_name="tutor_attendance")
    op.drop_index("ix_tutor_attendance_lesson_id", table_name="tutor_attendance")
    op.drop_index("ix_tutor_attendance_teacher_id", table_name="tutor_attendance")
    op.drop_table("tutor_attendance")

    op.drop_index("ix_tutor_lessons_teacher_status", table_name="tutor_lessons")
    op.drop_index("ix_tutor_lessons_group_starts_at", table_name="tutor_lessons")
    op.drop_index("ix_tutor_lessons_student_starts_at", table_name="tutor_lessons")
    op.drop_index("ix_tutor_lessons_teacher_starts_at", table_name="tutor_lessons")
    op.drop_index("ix_tutor_lessons_status", table_name="tutor_lessons")
    op.drop_index("ix_tutor_lessons_lesson_type", table_name="tutor_lessons")
    op.drop_index("ix_tutor_lessons_group_id", table_name="tutor_lessons")
    op.drop_index("ix_tutor_lessons_student_id", table_name="tutor_lessons")
    op.drop_index("ix_tutor_lessons_teacher_id", table_name="tutor_lessons")
    op.drop_table("tutor_lessons")

    op.drop_index("ix_tutor_payments_group_paid_at", table_name="tutor_payments")
    op.drop_index("ix_tutor_payments_student_paid_at", table_name="tutor_payments")
    op.drop_index("ix_tutor_payments_teacher_paid_at", table_name="tutor_payments")
    op.drop_index("ix_tutor_payments_valid_until", table_name="tutor_payments")
    op.drop_index("ix_tutor_payments_package_id", table_name="tutor_payments")
    op.drop_index("ix_tutor_payments_group_id", table_name="tutor_payments")
    op.drop_index("ix_tutor_payments_student_id", table_name="tutor_payments")
    op.drop_index("ix_tutor_payments_teacher_id", table_name="tutor_payments")
    op.drop_table("tutor_payments")

    op.drop_index("ix_tutor_packages_teacher_active", table_name="tutor_packages")
    op.drop_index("ix_tutor_packages_balance_type", table_name="tutor_packages")
    op.drop_index("ix_tutor_packages_teacher_id", table_name="tutor_packages")
    op.drop_table("tutor_packages")

    op.drop_index("ix_tutor_settings_teacher_id", table_name="tutor_settings")
    op.drop_table("tutor_settings")
