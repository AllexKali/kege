"""Subjects, user_subjects and subject-aware task/variant fields

Мультисубъектная платформа (ТЗ, разделы 4, 5, 13). Миграция:

* заводит справочник ``subjects`` и назначение предметов учителям
  (``user_subjects``);
* всем существующим учителям выдаётся предмет ``informatics`` (обратная
  совместимость — учителя продолжают работать как раньше);
* добавляет предмет и метаданные в ``test_templates`` (варианты) и ``tasks``;
* ``tasks.external_task_id`` становится nullable — задания конструктора
  создаются вручную и не имеют taskId kompege.ru;
* существующим заданиям проставляются ``exam_number``, ``part``,
  ``answer_type`` и ``max_score`` по текущей логике проверки информатики;
* в ``student_answers`` добавляется ``payload`` (JSONB) для ответов сложных
  типов (Часть 1 с несколькими ответами и Часть 2).

Revision ID: f2a3b4c5d6e7
Revises: b1e4d7c2f9a3
Create Date: 2026-10-16 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = "f2a3b4c5d6e7"
down_revision: Union[str, None] = "b1e4d7c2f9a3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


SUBJECTS = [
    ("informatics", "Информатика"),
    ("history", "История"),
    ("social_studies", "Обществознание"),
]


def upgrade() -> None:
    # --- 1. Справочник предметов ---
    op.create_table(
        "subjects",
        sa.Column("code", sa.String(length=50), primary_key=True),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
    )

    subjects_table = sa.table(
        "subjects",
        sa.column("code", sa.String),
        sa.column("name", sa.String),
        sa.column("is_active", sa.Boolean),
    )
    op.bulk_insert(
        subjects_table,
        [{"code": code, "name": name, "is_active": True} for code, name in SUBJECTS],
    )

    # --- 2. Предметы учителей ---
    op.create_table(
        "user_subjects",
        sa.Column("id", sa.Integer(), autoincrement=True, primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("subject_code", sa.String(length=50), nullable=False),
        sa.Column("assigned_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("assigned_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_user_subjects_user_id", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["subject_code"], ["subjects.code"], name="fk_user_subjects_subject_code", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["assigned_by"], ["users.id"], name="fk_user_subjects_assigned_by", ondelete="SET NULL"),
        sa.UniqueConstraint("user_id", "subject_code", name="uq_user_subjects_user_subject"),
    )
    op.create_index("ix_user_subjects_user_id", "user_subjects", ["user_id"])
    op.create_index("ix_user_subjects_subject_code", "user_subjects", ["subject_code"])

    # Всем существующим учителям — информатика (ТЗ, раздел 4.4).
    op.execute(
        """
        INSERT INTO user_subjects (user_id, subject_code, assigned_by, assigned_at)
        SELECT u.id, 'informatics', NULL, now()
        FROM users u
        JOIN user_roles ur ON ur.user_id = u.id
        JOIN roles r ON r.id = ur.role_id
        WHERE r.name = 'teacher'
        ON CONFLICT DO NOTHING
        """
    )

    # --- 3. Варианты: предмет и метаданные ---
    op.add_column(
        "test_templates",
        sa.Column("subject", sa.String(length=50), server_default="informatics", nullable=False),
    )
    op.add_column(
        "test_templates",
        sa.Column("kind", sa.String(length=16), server_default="exam", nullable=False),
    )
    op.add_column("test_templates", sa.Column("year", sa.Integer(), nullable=True))
    op.add_column(
        "test_templates",
        sa.Column("source", sa.String(length=16), server_default="kompege", nullable=False),
    )
    op.create_index("ix_test_templates_subject", "test_templates", ["subject"])
    op.create_foreign_key(
        "fk_test_templates_subject", "test_templates", "subjects",
        ["subject"], ["code"], ondelete="RESTRICT",
    )
    # Существующие варианты загружены с kompege.ru.
    op.execute(
        "UPDATE test_templates SET subject = 'informatics', kind = 'exam', source = 'kompege'"
    )

    # --- 4. Задания: предметная модель ---
    op.add_column(
        "tasks",
        sa.Column("subject", sa.String(length=50), server_default="informatics", nullable=False),
    )
    op.add_column("tasks", sa.Column("exam_number", sa.Integer(), nullable=True))
    op.add_column(
        "tasks",
        sa.Column("part", sa.Integer(), server_default="1", nullable=False),
    )
    op.add_column("tasks", sa.Column("max_score", sa.Float(), nullable=True))
    op.add_column(
        "tasks",
        sa.Column("answer_type", sa.String(length=32), server_default="text", nullable=False),
    )
    op.add_column("tasks", sa.Column("answer_spec", postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column("tasks", sa.Column("scoring_config", postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.alter_column("tasks", "external_task_id", existing_type=sa.Integer(), nullable=True)
    op.create_index("ix_tasks_subject", "tasks", ["subject"])
    op.create_index("ix_tasks_exam_number", "tasks", ["exam_number"])
    op.create_foreign_key(
        "fk_tasks_subject", "tasks", "subjects",
        ["subject"], ["code"], ondelete="RESTRICT",
    )

    # Бэкфилл по текущей логике информатики:
    #  * тип ответа «таблица» — задания 25, 26, 27 (см. frontend answers.ts);
    #  * максимум баллов 2 — задания 26 и 27 с ответом из двух частей.
    op.execute(
        """
        UPDATE tasks SET
            subject = 'informatics',
            exam_number = number,
            part = 1,
            answer_type = CASE WHEN number IN (25, 26, 27) THEN 'table' ELSE 'text' END,
            max_score = CASE
                WHEN number IN (26, 27)
                     AND array_length(regexp_split_to_array(btrim(key), '\\s+'), 1) = 2
                THEN 2
                ELSE 1
            END
        """
    )

    # --- 5. Ответы учеников: структурированный payload ---
    op.add_column(
        "student_answers",
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("student_answers", "payload")

    op.drop_constraint("fk_tasks_subject", "tasks", type_="foreignkey")
    op.drop_index("ix_tasks_exam_number", table_name="tasks")
    op.drop_index("ix_tasks_subject", table_name="tasks")
    for col in ("scoring_config", "answer_spec", "answer_type", "max_score", "part", "exam_number", "subject"):
        op.drop_column("tasks", col)
    op.alter_column("tasks", "external_task_id", existing_type=sa.Integer(), nullable=False)

    op.drop_constraint("fk_test_templates_subject", "test_templates", type_="foreignkey")
    op.drop_index("ix_test_templates_subject", table_name="test_templates")
    for col in ("source", "year", "kind", "subject"):
        op.drop_column("test_templates", col)

    op.drop_index("ix_user_subjects_subject_code", table_name="user_subjects")
    op.drop_index("ix_user_subjects_user_id", table_name="user_subjects")
    op.drop_table("user_subjects")

    op.drop_table("subjects")
