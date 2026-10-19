"""Составной внешний ключ предмета в test_template_tasks

Материализация жёсткого ограничения из ТЗ, раздел 4.2.2: «предмет задания
копируется из варианта и защищён составным внешним ключом».

Раньше предмет ссылки проверялся только на уровне API. Теперь в самой таблице
связи появляется ``subject`` (копия предмета варианта), и два составных FK
гарантируют в самой БД, что:

* предмет ссылки совпадает с предметом варианта
  (``test_template_tasks.test_template_id + subject`` → ``test_templates``);
* предмет ссылки совпадает с предметом задания
  (``test_template_tasks.task_id + subject`` → ``tasks``).

Для составных FK нужны уникальные ограничения ``(id, subject)`` на
``test_templates`` и ``tasks`` — добавляются в этой же ревизии.

Существующие ссылки бэкфиллятся из предмета задания; в исторических данных все
задания и варианты предмета ``informatics``, так что сверка проходит без
конфликтов.

Revision ID: d1f0e9a8b7c6
Revises: c4e5f6a7b8d9
Create Date: 2026-10-16 23:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "d1f0e9a8b7c6"
down_revision: Union[str, None] = "c4e5f6a7b8d9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

FK_VARIANT_SUBJECT = "fk_test_template_tasks_variant_subject"
FK_TASK_SUBJECT = "fk_test_template_tasks_task_subject"


def upgrade() -> None:
    # --- 1. Уникальные ограничения, на которые ссылаются составные FK ---
    op.create_unique_constraint(
        "uq_test_templates_id_subject", "test_templates", ["id", "subject"]
    )
    op.create_unique_constraint("uq_tasks_id_subject", "tasks", ["id", "subject"])

    # --- 2. Предмет ссылки: добавление, бэкфилл, NOT NULL ---
    op.add_column(
        "test_template_tasks",
        sa.Column("subject", sa.String(length=50), server_default="informatics", nullable=True),
    )

    # Копируем предмет из задания (он же предмет варианта — сверяется API).
    op.execute(
        """
        UPDATE test_template_tasks AS ttt
        SET subject = t.subject
        FROM tasks AS t
        WHERE t.id = ttt.task_id AND ttt.subject IS DISTINCT FROM t.subject
        """
    )
    # Страховка: если какая-то ссылка осталась без предмета (удалённого задания),
    # проставляем информатику — исторические данные относятся именно к нему.
    op.execute(
        "UPDATE test_template_tasks SET subject = 'informatics' WHERE subject IS NULL"
    )
    op.alter_column(
        "test_template_tasks", "subject", existing_type=sa.String(length=50),
        nullable=False, server_default="informatics",
    )

    # --- 3. Составные внешние ключи ---
    op.create_foreign_key(
        FK_VARIANT_SUBJECT, "test_template_tasks", "test_templates",
        ["test_template_id", "subject"], ["id", "subject"], ondelete="CASCADE",
    )
    op.create_foreign_key(
        FK_TASK_SUBJECT, "test_template_tasks", "tasks",
        ["task_id", "subject"], ["id", "subject"], ondelete="CASCADE",
    )


def downgrade() -> None:
    op.drop_constraint(FK_TASK_SUBJECT, "test_template_tasks", type_="foreignkey")
    op.drop_constraint(FK_VARIANT_SUBJECT, "test_template_tasks", type_="foreignkey")
    op.alter_column(
        "test_template_tasks", "subject", existing_type=sa.String(length=50),
        nullable=True, server_default=None,
    )
    op.drop_column("test_template_tasks", "subject")

    op.drop_constraint("uq_tasks_id_subject", "tasks", type_="unique")
    op.drop_constraint("uq_test_templates_id_subject", "test_templates", type_="unique")
