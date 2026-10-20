"""Порядковые номера сущностей базы знаний (ТЗ, раздел 8).

У заданий и групп номеров (``stimuli``) есть свой «номер в базе знаний» —
порядковый номер, который присваивается при создании и дальше не меняется.
Номера уникальны внутри предмета отдельно для заданий и отдельно для групп:
задание «№17» и группа «№3» информатики никак не связаны с историей.

Нумерация — обычный счётчик «максимум + 1» по предмету. Этого достаточно для
однопользовательского учительского сценария; при конкурентном создании
теоретически возможна коллизия, поэтому на колонку дополнительно наложен
уникальный индекс (id, subject) — сбой в таком случае виден и воспроизводим.
"""
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import Stimulus, Task


async def next_task_kb_number(session: AsyncSession, subject: str) -> int:
    """Следующий порядковый номер задания в базе знаний по предмету."""
    current = (
        await session.execute(
            select(func.coalesce(func.max(Task.kb_number), 0)).where(Task.subject == subject)
        )
    ).scalar_one()
    return int(current) + 1


async def next_stimulus_kb_number(session: AsyncSession, subject: str) -> int:
    """Следующий порядковый номер группы номеров (stimulus) по предмету."""
    current = (
        await session.execute(
            select(func.coalesce(func.max(Stimulus.kb_number), 0)).where(
                Stimulus.subject == subject
            )
        )
    ).scalar_one()
    return int(current) + 1
