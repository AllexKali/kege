"""Автор задания для базы знаний

Этап: база знаний заданий (ТЗ, раздел 8). Задания хранятся глобально в таблице
``tasks`` и связываются с вариантами через ``test_template_tasks``; база знаний
общая по предмету, поэтому нужен признак автора задания: учитель, создавший
задание вручную. Импортированные/легаси задания остаются с ``author_id = NULL``
и видны (на чтение) всем учителям предмета, а правит их администратор.

Revision ID: f1a2b3c4d5e6
Revises: c9f5a1b3d7e2
Create Date: 2026-10-18 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = "f1a2b3c4d5e6"
down_revision: Union[str, None] = "c9f5a1b3d7e2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "tasks",
        sa.Column("author_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_index("ix_tasks_author_id", "tasks", ["author_id"])
    op.create_foreign_key(
        "fk_tasks_author_id", "tasks", "users",
        ["author_id"], ["id"], ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("fk_tasks_author_id", "tasks", type_="foreignkey")
    op.drop_index("ix_tasks_author_id", table_name="tasks")
    op.drop_column("tasks", "author_id")
