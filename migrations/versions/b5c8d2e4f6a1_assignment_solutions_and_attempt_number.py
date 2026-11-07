"""Assignment solution visibility and sequential attempt numbers.

Revision ID: b5c8d2e4f6a1
Revises: f3a9c2e1b7d4
"""

from alembic import op
import sqlalchemy as sa


revision: str = "b5c8d2e4f6a1"
down_revision: str = "f3a9c2e1b7d4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Решение задания (solve_text) показывается отдельно от правильного ответа:
    # преподаватель может скрыть ключ, но оставить разбор.
    op.add_column(
        "assignments",
        sa.Column("show_solution", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "assignments",
        sa.Column(
            "solution_from_attempt",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("1"),
        ),
    )

    # Номер попытки ученика внутри назначения. Добавляем nullable, заполняем
    # существующие строки и только потом запрещаем NULL.
    op.add_column("test_attempts", sa.Column("attempt_number", sa.Integer(), nullable=True))
    op.execute(
        """
        WITH numbered AS (
            SELECT
                id,
                row_number() OVER (
                    PARTITION BY student_id, assignment_id
                    ORDER BY started_at, id
                ) AS rn
            FROM test_attempts
        )
        UPDATE test_attempts AS attempt
        SET attempt_number = numbered.rn
        FROM numbered
        WHERE attempt.id = numbered.id
        """
    )
    op.alter_column("test_attempts", "attempt_number", nullable=False)


def downgrade() -> None:
    op.drop_column("test_attempts", "attempt_number")
    op.drop_column("assignments", "solution_from_attempt")
    op.drop_column("assignments", "show_solution")
