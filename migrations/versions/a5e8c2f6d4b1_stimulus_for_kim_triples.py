"""Общее условие для импортированных троек 19/20/21

Задания 19, 20 и 21 приходят с kompege.ru с одним ``taskId`` и объединены
одним общим условием (например, описание игры). Раньше импорт не создавал
для них стимул, поэтому в банке заданий было непонятно, какие 20 и 21
относятся к каким 19.

Бэкфилл по уже импортированным данным: для каждой группы заданий 19/20/21
с общим ``external_task_id`` без привязки создаётся ``stimuli``-запись
(контент — текст задания 19) и задания группы ссылаются на неё. Существующие
ручные привязки (``stimulus_id`` уже заполнен) не трогаются.

Revision ID: a5e8c2f6d4b1
Revises: f1a2b3c4d5e6
Create Date: 2026-10-19 14:00:00.000000

"""
import uuid
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "a5e8c2f6d4b1"
down_revision: Union[str, None] = "f1a2b3c4d5e6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()

    # Группы 19/20/21 с общим taskId, где ещё нет привязки к стимулу.
    groups = bind.execute(
        sa.text(
            """
            SELECT external_task_id
            FROM tasks
            WHERE external_task_id IS NOT NULL
              AND number IN (19, 20, 21)
              AND stimulus_id IS NULL
            GROUP BY external_task_id
            HAVING count(*) >= 2 AND bool_or(number = 19)
            """
        )
    ).fetchall()

    for (group_task_id,) in groups:
        # Текст задания 19 — общая часть условия для тройки.
        parent = bind.execute(
            sa.text(
                """
                SELECT id, text FROM tasks
                WHERE external_task_id = :ext AND number = 19 AND stimulus_id IS NULL
                LIMIT 1
                """
            ),
            {"ext": group_task_id},
        ).first()
        if parent is None:
            continue

        # Название с номером КИМ (детерминированное — как у импортёра).
        kim = bind.execute(
            sa.text(
                """
                SELECT min(tt.external_kim)
                FROM test_template_tasks ttt
                JOIN test_templates tt ON tt.id = ttt.test_template_id
                WHERE ttt.task_id = :task_id AND tt.external_kim IS NOT NULL
                """
            ),
            {"task_id": parent[0]},
        ).scalar()
        title = f"КИМ {kim} · задания 19–21" if kim else "Задания 19–21"

        stimulus_id = uuid.uuid4()
        bind.execute(
            sa.text(
                """
                INSERT INTO stimuli
                    (id, subject, kind, title, content, author_id, is_public, created_at)
                VALUES
                    (:id, 'informatics', 'text', :title, :content, NULL, TRUE, now())
                """
            ),
            {"id": stimulus_id, "title": title, "content": parent[1]},
        )
        # Только незаполненные привязки: чужую ручную работу не перетираем.
        bind.execute(
            sa.text(
                """
                UPDATE tasks SET stimulus_id = :stimulus_id
                WHERE external_task_id = :ext
                  AND number IN (19, 20, 21)
                  AND stimulus_id IS NULL
                """
            ),
            {"stimulus_id": stimulus_id, "ext": group_task_id},
        )


def downgrade() -> None:
    # Бэкфилл создаёт публичные анонимные стимулы с характерным названием —
    # по ним и откатываем: сначала развязываем задания, затем удаляем условия.
    bind = op.get_bind()
    condition = """
        subject = 'informatics' AND author_id IS NULL AND is_public
        AND (title LIKE 'КИМ % · задания 19–21' OR title = 'Задания 19–21')
    """
    bind.execute(
        sa.text(
            f"""
            UPDATE tasks SET stimulus_id = NULL
            WHERE stimulus_id IN (SELECT id FROM stimuli WHERE {condition})
            """
        )
    )
    bind.execute(sa.text(f"DELETE FROM stimuli WHERE {condition}"))
