"""Общая логика прогресса/ДЗ для индивидуального и группового журнала.

Использует mode-aware правило ``stat_eligibility``: для ``trainer`` последняя
сохранённая черновая попытка участвует в прогрессе/ДЗ наравне с завершённой;
для ``exam``/``simulation`` учитывается только завершённая (включая
финализированную монитором). Решённые задания определяются по фактическому
содержимому ответа (текст, код, комментарий, payload, вложения).
"""
from typing import Iterable, Optional
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import Assignment, StudentAnswer, TestAttempt
from app.services.answer_content import (
    answer_has_content,
    fetch_answer_attachment_flags,
)
from app.services.stat_eligibility import stat_eligible_sql


async def load_last_stat_eligible_attempts(
    session: AsyncSession,
    assignment_ids: Iterable[int],
    student_ids: Iterable[uuid.UUID],
) -> dict[tuple[int, uuid.UUID], TestAttempt]:
    """Последняя stat-eligible попытка по паре (назначение, ученик).

    Для ``trainer`` учитываются и незавершённые черновики, для контроля — только
    завершённые. Сортировка по моменту завершения, иначе по началу: новый
    черновик тренировки виден как актуальный прогресс, а черновик контроля не
    перекрывает сданный результат.
    """
    assignment_list = list(dict.fromkeys(assignment_ids))
    student_list = list(dict.fromkeys(student_ids))
    if not assignment_list or not student_list:
        return {}

    stmt = (
        select(TestAttempt)
        .join(Assignment, Assignment.id == TestAttempt.assignment_id)
        .where(
            TestAttempt.assignment_id.in_(assignment_list),
            TestAttempt.student_id.in_(student_list),
            stat_eligible_sql(
                TestAttempt,
                func.coalesce(Assignment.mode, "exam"),
            ),
        )
        .order_by(
            TestAttempt.assignment_id,
            TestAttempt.student_id,
            func.coalesce(TestAttempt.finished_at, TestAttempt.started_at).desc(),
            TestAttempt.started_at.desc(),
            TestAttempt.id.desc(),
        )
    )
    attempts = (await session.execute(stmt)).scalars().all()
    last: dict[tuple[int, uuid.UUID], TestAttempt] = {}
    for attempt in attempts:
        key = (attempt.assignment_id, attempt.student_id)
        if attempt.assignment_id is not None:
            last.setdefault(key, attempt)
    return last


async def load_last_physical_attempts(
    session: AsyncSession,
    assignment_ids: Iterable[int],
    student_ids: Iterable[uuid.UUID],
) -> dict[tuple[int, uuid.UUID], TestAttempt]:
    """Физически последняя попытка по паре (назначение, ученик).

    Включает live-only незавершённые exam/simulation: по ней строится статус
    журнала, тогда как прогресс/содержимое ДЗ берётся по stat-eligible попытке.
    """
    assignment_list = list(dict.fromkeys(assignment_ids))
    student_list = list(dict.fromkeys(student_ids))
    if not assignment_list or not student_list:
        return {}

    stmt = (
        select(TestAttempt)
        .where(
            TestAttempt.assignment_id.in_(assignment_list),
            TestAttempt.student_id.in_(student_list),
        )
        .order_by(
            TestAttempt.assignment_id,
            TestAttempt.student_id,
            func.coalesce(TestAttempt.finished_at, TestAttempt.started_at).desc(),
            TestAttempt.started_at.desc(),
            TestAttempt.id.desc(),
        )
    )
    attempts = (await session.execute(stmt)).scalars().all()
    last: dict[tuple[int, uuid.UUID], TestAttempt] = {}
    for attempt in attempts:
        key = (attempt.assignment_id, attempt.student_id)
        if attempt.assignment_id is not None:
            last.setdefault(key, attempt)
    return last


async def load_solved_task_ids(
    session: AsyncSession,
    attempt_ids: Iterable[uuid.UUID],
) -> dict[uuid.UUID, set[uuid.UUID]]:
    """Задания с содержательным ответом по попыткам (без N+1 по вложениям)."""
    ids = list(dict.fromkeys(attempt_ids))
    if not ids:
        return {}
    answer_rows = (await session.execute(
        select(StudentAnswer).where(StudentAnswer.attempt_id.in_(ids))
    )).scalars().all()
    attachment_flags = await fetch_answer_attachment_flags(
        session, [answer.id for answer in answer_rows]
    )
    solved: dict[uuid.UUID, set[uuid.UUID]] = {}
    for answer in answer_rows:
        if answer_has_content(answer, has_attachments=answer.id in attachment_flags):
            solved.setdefault(answer.attempt_id, set()).add(answer.task_id)
    return solved


def journal_attempt_fields(
    attempt: Optional[TestAttempt],
    mode: Optional[str],
) -> dict:
    """Режим/статус/признак завершённости для журнала (физический finished не меняем)."""
    from app.services.stat_eligibility import (
        attempt_is_stat_eligible,
        normalize_mode,
    )

    resolved_mode = normalize_mode(mode)
    finished = bool(attempt is not None and attempt.finished_at is not None)
    eligible = bool(
        attempt is not None
        and attempt_is_stat_eligible(attempt.finished_at, resolved_mode)
    )
    if attempt is None:
        status = "not_started"
    elif finished:
        status = "finished"
    else:
        status = "in_progress"
    return {
        "mode": resolved_mode,
        "finished": finished,
        "is_finished": finished,
        "status": status,
        "is_draft": bool(attempt is not None and not finished),
        "is_live_only": bool(attempt is not None and not finished and not eligible),
        "stat_eligible": eligible,
    }
