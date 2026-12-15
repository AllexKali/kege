"""Индексы под запросы аналитики варианта (ТЗ №3, этап 1)."""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "b1c2d3e4f5a7"
down_revision: Union[str, None] = "c2d3e4f5a6b7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index(
        "ix_assignments_template_group_student",
        "assignments",
        ["test_template_id", "group_id", "student_id"],
    )
    op.create_index(
        "ix_student_answers_attempt_task_status",
        "student_answers",
        ["attempt_id", "task_id", "status"],
    )


def downgrade() -> None:
    op.drop_index("ix_student_answers_attempt_task_status", table_name="student_answers")
    op.drop_index("ix_assignments_template_group_student", table_name="assignments")
