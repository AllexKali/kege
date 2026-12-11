"""Импорт ФИПИ: внешний GUID, черновики и публикация вариантов.

Revision ID: c1d2e3f4a5b6
Revises: b6c7d8e9f0a1

Новые поля:
* ``tasks.external_guid`` — стабильный GUID задания во внешнем банке (ФИПИ),
  ключ дедупликации повторного импорта (уникален внутри предмета);
* ``tasks.is_published`` — задание опубликовано (не черновик);
* ``test_templates.is_published`` — вариант опубликован и его можно назначать;
* ``stimuli.external_guid`` — хэш общего условия ФИПИ для дедупликации.

Существующие задания и варианты помечаются опубликованными, чтобы миграция
не сломала уже работающие сценарии. Новые строки по умолчанию — черновики.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c1d2e3f4a5b6"
down_revision: Union[str, None] = "b6c7d8e9f0a1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # --- tasks ---------------------------------------------------------
    op.add_column("tasks", sa.Column("external_guid", sa.String(length=64), nullable=True))
    op.create_index("ix_tasks_external_guid", "tasks", ["external_guid"], unique=False)
    op.create_unique_constraint(
        "uq_tasks_subject_external_guid", "tasks", ["subject", "external_guid"]
    )

    op.add_column("tasks", sa.Column("is_published", sa.Boolean(), nullable=True))
    op.execute("UPDATE tasks SET is_published = true")
    op.alter_column(
        "tasks",
        "is_published",
        existing_type=sa.Boolean(),
        nullable=False,
        server_default=sa.text("false"),
    )

    # --- test_templates ------------------------------------------------
    op.add_column("test_templates", sa.Column("is_published", sa.Boolean(), nullable=True))
    op.execute("UPDATE test_templates SET is_published = true")
    op.alter_column(
        "test_templates",
        "is_published",
        existing_type=sa.Boolean(),
        nullable=False,
        server_default=sa.text("false"),
    )

    # --- stimuli -------------------------------------------------------
    op.add_column("stimuli", sa.Column("external_guid", sa.String(length=64), nullable=True))
    op.create_index("ix_stimuli_external_guid", "stimuli", ["external_guid"], unique=False)
    op.create_unique_constraint(
        "uq_stimuli_subject_external_guid", "stimuli", ["subject", "external_guid"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_stimuli_subject_external_guid", "stimuli", type_="unique")
    op.drop_index("ix_stimuli_external_guid", table_name="stimuli")
    op.drop_column("stimuli", "external_guid")

    op.drop_column("test_templates", "is_published")

    op.drop_constraint("uq_tasks_subject_external_guid", "tasks", type_="unique")
    op.drop_index("ix_tasks_external_guid", table_name="tasks")
    op.drop_column("tasks", "is_published")
    op.drop_column("tasks", "external_guid")
