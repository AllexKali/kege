"""Принудительное завершение попыток после времени окончания назначения.

Если ученик закрыл страницу и не нажал «Завершить попытку», его черновик
остаётся в БД. После наступления времени окончания такие попытки нужно
закрыть автоматически: сохранённые ответы проверяются, попытка получает
итоговый балл и время завершения. Без этого учитель видел бы «вечную»
незавершённую попытку, а ученик не смог бы открыть разбор.

Модуль не зависит от API-слоя, чтобы его можно было вызывать из аналитики,
истории попыток и старта прохождения.
"""
from datetime import datetime
from typing import Any, Iterable, Optional
import uuid

from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.core.business_log import log_event
from app.core.grading import (
    STATUS_PENDING_REVIEW,
    grade_task_answer,
)
from app.models.models import (
    Assignment,
    StudentAnswer,
    Task,
    TestAttempt,
    TestTemplateTask,
)


def _value_has_content(value: Any) -> bool:
    """Есть ли в значении структурированного ответа хоть что-то содержательное."""
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, dict):
        return any(_value_has_content(item) for item in value.values())
    if isinstance(value, (list, tuple, set)):
        return any(_value_has_content(item) for item in value)
    return True


def answer_has_content(user_answer: Optional[str], payload: Optional[dict]) -> bool:
    """Ответ содержит текст или заполненную структуру (подполя, план)."""
    return bool((user_answer or "").strip()) or _value_has_content(payload)


def _is_manual_review(task: Task) -> bool:
    return task.part == 2 or task.answer_type == "extended"


def _grade_saved_answer(answer: StudentAnswer, task: Task) -> None:
    """Проверяет сохранённый черновик так же, как при обычной сдаче."""
    answer.user_answer = (answer.user_answer or "")[:255]
    if _is_manual_review(task):
        answer.is_correct = False
        answer.status = STATUS_PENDING_REVIEW
        answer.points = 0.0
        return

    status, points = grade_task_answer(
        task.number,
        task.key,
        answer.user_answer,
        max_score=task.max_score,
        scoring_config=task.scoring_config,
    )
    answer.is_correct = status == "correct"
    answer.status = status
    answer.points = points


async def _tasks_for_template(
    session: AsyncSession, template_id: int
) -> dict[uuid.UUID, Task]:
    rows = (
        await session.execute(
            select(Task)
            .join(TestTemplateTask, TestTemplateTask.task_id == Task.id)
            .where(TestTemplateTask.test_template_id == template_id)
        )
    ).scalars().all()
    return {task.id: task for task in rows}


async def finalize_expired_attempts(
    session: AsyncSession,
    *,
    assignment_ids: Optional[Iterable[int]] = None,
    student_ids: Optional[Iterable[uuid.UUID]] = None,
) -> int:
    """Завершает незавершённые попытки с истёкшим временем окончания.

    Проверяются только назначения с ``deadline <= now``. Пустые сохранённые
    строки удаляются, чтобы очищенное учеником поле не считалось ответом.
    Время завершения фиксируется ровно временем окончания: попытка считается сданной
    в момент, когда время на вариант истекло, независимо от того, когда
    преподаватель открыл аналитику.

    Возвращает число завершённых попыток.
    """
    assignment_list = list(assignment_ids) if assignment_ids is not None else None
    student_list = list(student_ids) if student_ids is not None else None
    if assignment_list is not None and not assignment_list:
        return 0
    if student_list is not None and not student_list:
        return 0

    now = datetime.utcnow()
    stmt = (
        select(TestAttempt, Assignment)
        .join(Assignment, Assignment.id == TestAttempt.assignment_id)
        .where(
            Assignment.deadline.is_not(None),
            Assignment.deadline <= now,
            TestAttempt.finished_at.is_(None),
        )
        # Несколько процессов API могут проверять один дедлайн одновременно.
        # Заблокированную попытку обработает только один процесс.
        .with_for_update(skip_locked=True, of=TestAttempt)
    )
    if assignment_list is not None:
        stmt = stmt.where(TestAttempt.assignment_id.in_(assignment_list))
    if student_list is not None:
        stmt = stmt.where(TestAttempt.student_id.in_(student_list))

    expired = (await session.execute(stmt)).all()
    if not expired:
        return 0

    tasks_cache: dict[int, dict[uuid.UUID, Task]] = {}
    finalized = 0
    for attempt, assignment in expired:
        tasks = tasks_cache.get(attempt.test_template_id)
        if tasks is None:
            tasks = await _tasks_for_template(session, attempt.test_template_id)
            tasks_cache[attempt.test_template_id] = tasks

        answer_rows = (
            await session.execute(
                select(StudentAnswer).where(StudentAnswer.attempt_id == attempt.id)
            )
        ).scalars().all()
        for answer in answer_rows:
            task = tasks.get(answer.task_id)
            if task is None or not answer_has_content(answer.user_answer, answer.payload):
                await session.delete(answer)
                continue
            _grade_saved_answer(answer, task)

        await session.flush()
        attempt.score = float(
            (
                await session.execute(
                    select(func.coalesce(func.sum(StudentAnswer.points), 0.0)).where(
                        StudentAnswer.attempt_id == attempt.id
                    )
                )
            ).scalar_one()
        )
        attempt.finished_at = assignment.deadline
        finalized += 1

        log_event(
            "attempt_auto_submitted",
            "попытка завершена по времени окончания",
            attempt_id=str(attempt.id),
            assignment_id=assignment.id,
            test_template_id=attempt.test_template_id,
            student_id=str(attempt.student_id),
            score=attempt.score,
            reason="deadline",
        )

    if finalized:
        await session.commit()
    return finalized
