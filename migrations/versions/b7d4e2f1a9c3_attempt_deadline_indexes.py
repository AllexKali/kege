"""Индексы для сохранения ответов и закрытия попыток по дедлайну

Revision ID: b7d4e2f1a9c3
Revises: d9e3a7c1f5b2
Create Date: 2026-10-27 12:00:00.000000

Без этих индексов каждый save/submit и каждый тик фонового закрытия попыток
делали полный скан ``test_attempts``/``student_answers``. На дедлайне, когда
все ученики одновременно нажимают «Завершить попытку», это приводило к
блокировкам строк и «вечной загрузке», а затем к недоступности сайта.

Индексы создаются через ``CREATE INDEX IF NOT EXISTS``: если миграция
оборвалась после создания части индексов, повторный запуск не упадёт.
"""
from typing import Sequence, Union

from alembic import op


revision: str = "b7d4e2f1a9c3"
down_revision: Union[str, None] = "d9e3a7c1f5b2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_assignments_deadline "
        "ON assignments (deadline)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_test_attempts_assignment_student_finished "
        "ON test_attempts (assignment_id, student_id, finished_at, started_at)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_test_attempts_student_started "
        "ON test_attempts (student_id, started_at)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_test_attempts_unfinished_assignment "
        "ON test_attempts (assignment_id) WHERE finished_at IS NULL"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_student_answers_attempt_task "
        "ON student_answers (attempt_id, task_id)"
    )
    # Сразу обновляем статистику планировщика, чтобы новые индексы начали
    # использоваться без ожидания autovacuum.
    op.execute("ANALYZE assignments")
    op.execute("ANALYZE test_attempts")
    op.execute("ANALYZE student_answers")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_student_answers_attempt_task")
    op.execute("DROP INDEX IF EXISTS ix_test_attempts_unfinished_assignment")
    op.execute("DROP INDEX IF EXISTS ix_test_attempts_student_started")
    op.execute("DROP INDEX IF EXISTS ix_test_attempts_assignment_student_finished")
    op.execute("DROP INDEX IF EXISTS ix_assignments_deadline")
