"""Балл попытки для отображения с учётом незавершённых trainer-черновиков.

``TestAttempt.score`` обновляется при сдаче и в ``/check``/``resubmit``, но
промежуточное ``PUT /answers`` сохраняет проверенные ``StudentAnswer`` без
синхронизации ``attempt.score``. Для незавершённой stat-eligible попытки
(``trainer``) балл выводится из graded-ответов так же, как в overview/динамике:
только ответы с содержимым, ``на_проверке`` исключён. Физическая завершённость
и длительность попытки при этом не меняются.
"""
from typing import Iterable, Optional
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.grading import task_max_points_for
from app.models.models import StudentAnswer, Task
from app.services.answer_content import (
    answer_has_content,
    fetch_answer_attachment_flags,
)
from app.services.stat_eligibility import (
    attempt_is_stat_eligible,
    attempt_stat_eligible,
)

GRADED_ANSWER_STATUSES = ("correct", "partial", "incorrect")


def graded_score_from_answers(
    answers: Iterable[StudentAnswer],
    attached_answer_ids: Optional[set[uuid.UUID]] = None,
) -> Optional[float]:
    """Сумма баллов graded-ответов с содержимым; None, если graded-ответов нет."""
    attached = attached_answer_ids or set()
    total = 0.0
    has_graded = False
    for answer in answers:
        if answer.status not in GRADED_ANSWER_STATUSES:
            continue
        if not answer_has_content(answer, has_attachments=answer.id in attached):
            continue
        has_graded = True
        total += float(answer.points or 0.0)
    return total if has_graded else None


async def load_graded_scores_by_attempt(
    session: AsyncSession,
    attempt_ids: Iterable[uuid.UUID],
) -> dict[uuid.UUID, Optional[float]]:
    """Балл из graded-ответов для перечисленных попыток (один запрос + вложения)."""
    ids = list(dict.fromkeys(attempt_ids))
    if not ids:
        return {}
    answers = (
        await session.execute(
            select(StudentAnswer).where(StudentAnswer.attempt_id.in_(ids))
        )
    ).scalars().all()
    flags = await fetch_answer_attachment_flags(
        session, [answer.id for answer in answers]
    )
    grouped: dict[uuid.UUID, list[StudentAnswer]] = {}
    for answer in answers:
        grouped.setdefault(answer.attempt_id, []).append(answer)
    return {
        attempt_id: graded_score_from_answers(grouped.get(attempt_id, []), flags)
        for attempt_id in ids
    }


def graded_metrics_from_answers(
    answers: Iterable[StudentAnswer],
    attached_answer_ids: Optional[set[uuid.UUID]] = None,
    task_max_by_id: Optional[dict[uuid.UUID, float]] = None,
) -> tuple[Optional[float], float]:
    """Сумма баллов и максимум graded-ответов с содержимым.

    Возвращает ``(earned, graded_max)``; ``earned is None``, если graded-ответов
    нет. ``на_проверке`` и пустые ответы в знаменатель не входят.
    """
    attached = attached_answer_ids or set()
    totals = task_max_by_id or {}
    total = 0.0
    max_total = 0.0
    has_graded = False
    for answer in answers:
        if answer.status not in GRADED_ANSWER_STATUSES:
            continue
        if not answer_has_content(answer, has_attachments=answer.id in attached):
            continue
        has_graded = True
        total += float(answer.points or 0.0)
        max_total += float(totals.get(answer.task_id, 0.0) or 0.0)
    return (total if has_graded else None), max_total


async def load_graded_metrics_by_attempt(
    session: AsyncSession,
    attempt_ids: Iterable[uuid.UUID],
) -> dict[uuid.UUID, tuple[Optional[float], float]]:
    """``(earned, graded_max)`` по graded-ответам для перечисленных попыток."""
    ids = list(dict.fromkeys(attempt_ids))
    if not ids:
        return {}
    answers = (
        await session.execute(
            select(StudentAnswer).where(StudentAnswer.attempt_id.in_(ids))
        )
    ).scalars().all()
    flags = await fetch_answer_attachment_flags(
        session, [answer.id for answer in answers]
    )
    task_ids = {answer.task_id for answer in answers}
    task_max_by_id: dict[uuid.UUID, float] = {}
    if task_ids:
        task_rows = (
            await session.execute(
                select(Task.id, Task.number, Task.key, Task.max_score).where(
                    Task.id.in_(task_ids)
                )
            )
        ).all()
        task_max_by_id = {
            task_id: task_max_points_for(number, key, max_score)
            for task_id, number, key, max_score in task_rows
        }
    grouped: dict[uuid.UUID, list[StudentAnswer]] = {}
    for answer in answers:
        grouped.setdefault(answer.attempt_id, []).append(answer)
    return {
        attempt_id: graded_metrics_from_answers(
            grouped.get(attempt_id, []), flags, task_max_by_id
        )
        for attempt_id in ids
    }


async def load_selection_scores_by_attempt(
    session: AsyncSession,
    attempts: Iterable,
    *,
    assignment_modes=None,
) -> dict[uuid.UUID, Optional[float]]:
    """Карта производных баллов для trainer-черновиков при выборе попытки.

    Для незавершённых stat-eligible попыток ключ присутствует всегда (даже со
    значением ``None``), чтобы ``attempt.score`` не использовался как устаревший.
    """
    draft_ids = [
        attempt.id
        for attempt in attempts
        if getattr(attempt, "finished_at", None) is None
        and attempt_stat_eligible(attempt, assignment_modes=assignment_modes)
    ]
    if not draft_ids:
        return {}
    metrics = await load_graded_metrics_by_attempt(session, draft_ids)
    return {attempt_id: earned for attempt_id, (earned, _max) in metrics.items()}


def effective_attempt_score(
    attempt,
    mode: Optional[str],
    derived_score: Optional[float] = None,
) -> Optional[float]:
    """Отображаемый балл попытки по mode-aware правилу.

    Для завершённой/stat-eligible попытки — сохранённый ``attempt.score``;
    для незавершённой stat-eligible (trainer-черновик) — производный балл из
    graded-ответов; для live-only контроля — ``None``.
    """
    if attempt is None:
        return None
    if not attempt_is_stat_eligible(getattr(attempt, "finished_at", None), mode):
        return None
    if attempt.finished_at is None:
        return derived_score
    return attempt.score
