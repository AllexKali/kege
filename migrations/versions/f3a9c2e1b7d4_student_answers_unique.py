"""Unique answer per (attempt, task).

Revision ID: f3a9c2e1b7d4
Revises: c3d4e5f6a7b8
"""

from alembic import op


revision: str = "f3a9c2e1b7d4"
down_revision: str = "c3d4e5f6a7b8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # До появления upsert один и тот же ответ мог быть сохранён дважды
    # параллельными запросами. Оставляем самую свежую строку, чтобы уникальный
    # индекс можно было создать без потери последнего введённого ответа.
    op.execute(
        """
        DELETE FROM student_answers AS older
        USING student_answers AS newer
        WHERE older.attempt_id = newer.attempt_id
          AND older.task_id = newer.task_id
          AND (older.answered_at, older.id) < (newer.answered_at, newer.id)
        """
    )
    op.execute("DROP INDEX IF EXISTS ix_student_answers_attempt_task")
    op.execute(
        """
        CREATE UNIQUE INDEX uq_student_answers_attempt_task
        ON student_answers (attempt_id, task_id)
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_student_answers_attempt_task")
    op.execute(
        """
        CREATE INDEX ix_student_answers_attempt_task
        ON student_answers (attempt_id, task_id)
        """
    )
