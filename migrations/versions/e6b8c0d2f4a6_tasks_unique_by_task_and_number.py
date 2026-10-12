"""Tasks unique by (external_task_id, number)

Задачи 19, 20, 21 КИМ приходят с одинаковым taskId, но разными условиями и
ответами (ответы для 20 и 21 лежат в subTask задачи 19). Глобальная
уникальность external_task_id схлопывала их в одну строку, из-за чего все три
задания получали один и тот же ответ. Заменяем её на составную уникальность
(external_task_id, number).

Revision ID: e6b8c0d2f4a6
Revises: d4e2f6a8b0c1
Create Date: 2026-10-12 16:00:00.000000

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = "e6b8c0d2f4a6"
down_revision: Union[str, None] = "d4e2f6a8b0c1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Снимаем глобальную уникальность taskId и оставляем обычный индекс для поиска.
    op.drop_index("ix_tasks_external_task_id", table_name="tasks")
    op.create_index("ix_tasks_external_task_id", "tasks", ["external_task_id"], unique=False)

    # Уникальной становится пара (taskId, номер КЕГЭ).
    op.create_unique_constraint(
        "uq_tasks_external_task_id_number",
        "tasks",
        ["external_task_id", "number"],
    )


def downgrade() -> None:
    op.drop_constraint("uq_tasks_external_task_id_number", "tasks", type_="unique")
    op.drop_index("ix_tasks_external_task_id", table_name="tasks")
    op.create_index("ix_tasks_external_task_id", "tasks", ["external_task_id"], unique=True)
