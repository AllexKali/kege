"""Принудительное завершение попыток после времени окончания назначения.

Если ученик закрыл страницу и не нажал «Завершить попытку», его черновик
остаётся в БД. После наступления времени окончания такие попытки нужно
закрыть автоматически: сохранённые ответы проверяются, попытка получает
итоговый балл и время завершения. Без этого учитель видел бы «вечную»
незавершённую попытку, а ученик не смог бы открыть разбор.

Модуль не зависит от API-слоя, чтобы его можно было вызывать из аналитики,
истории попыток и старта прохождения.
"""
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any, Iterable, Optional
import uuid

from sqlalchemy import and_, func, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.checksum import attempt_checksum as _attempt_checksum
from sqlalchemy.future import select

from app.core.business_log import log_event
from app.core.grading import (
    STATUS_AWAITING_REVIEW,
    grade_task_answer,
)
from app.models.models import (
    AnswerAttachment,
    Assignment,
    AttemptTaskConfig,
    StudentAnswer,
    Task,
    TestAttempt,
    TestTemplate,
    TestTemplateTask,
)
from app.services.submission_config import (
    effective_submission_config,
    extends_manual_review,
    resolve_submission_config,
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


def answer_has_content(
    user_answer: Optional[str],
    payload: Optional[dict],
    comment: Optional[str] = None,
    code: Optional[str] = None,
    attachments: int = 0,
) -> bool:
    """Ответ содержит текст, структуру, комментарий, код или вложения.

    Проверка нужна при сдаче и авто-завершении: без учёта новых каналов
    строка ответа удалялась бы как «пустая», а файлы оставались без владельца.
    """
    return (
        bool((user_answer or "").strip())
        or _value_has_content(payload)
        or bool((comment or "").strip())
        or bool((code or "").strip())
        or attachments > 0
    )


def _is_manual_review(task: Task, config: Optional[dict] = None) -> bool:
    return extends_manual_review(task, config)


def _grade_saved_answer(
    answer: StudentAnswer, task: Task, config: Optional[dict] = None
) -> None:
    """Проверяет сохранённый черновик так же, как при обычной сдаче."""
    answer.user_answer = (answer.user_answer or "")[:255]
    if _is_manual_review(task, config):
        answer.is_correct = False
        answer.status = STATUS_AWAITING_REVIEW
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


# Предохранительный размер пачки по умолчанию. Обработка сотен попыток в одной
# транзакции держала FOR UPDATE-блокировки на всех них: ученик нажимал
# «Завершить попытку», а его UPDATE ждал, пока фоновая задача проверит всех.
DEFAULT_FINALIZE_BATCH_SIZE = 50


async def finalize_expired_attempts(
    session: AsyncSession,
    *,
    assignment_ids: Optional[Iterable[int]] = None,
    student_ids: Optional[Iterable[uuid.UUID]] = None,
    limit: Optional[int] = None,
) -> int:
    """Завершает незавершённые попытки с истёкшим временем окончания.

    Проверяются назначения с ``deadline <= now`` и попытки, у которых истекла
    заданная ``duration_minutes`` от ``started_at``. Пустые сохранённые
    строки удаляются, чтобы очищенное учеником поле не считалось ответом.
    Время завершения фиксируется ровно временем окончания (более ранним из
    дедлайна и длительности): попытка считается сданной в момент, когда время
    на вариант истекло, независимо от того, когда преподаватель открыл аналитику.

    За один вызов обрабатывается не более ``limit`` попыток (по умолчанию
    ``DEFAULT_FINALIZE_BATCH_SIZE``). Это важно при дедлайне: если закрывать все
    попытки одной транзакцией, блокировки строк не дают ученикам сохранить
    ответ или завершить попытку. Следующая пачка будет обработана следующим
    вызовом (фоновый монитор делает это через несколько секунд).

    Возвращает число завершённых попыток.
    """
    assignment_list = list(assignment_ids) if assignment_ids is not None else None
    student_list = list(student_ids) if student_ids is not None else None
    if assignment_list is not None and not assignment_list:
        return 0
    if student_list is not None and not student_list:
        return 0

    batch_size = DEFAULT_FINALIZE_BATCH_SIZE if limit is None else max(1, int(limit))
    now = datetime.utcnow()
    # Попытка истекает по жёсткому сроку назначения или по длительности,
    # отсчитанной от её начала. Длительность позволяет задавать экзамен
    # короче/длиннее 3 ч 55 мин, не привязывая таймер к абсолютному сроку.
    duration_end = TestAttempt.started_at + func.make_interval(
        0, 0, 0, 0, 0, Assignment.duration_minutes
    )
    stmt = (
        select(TestAttempt, Assignment)
        .join(Assignment, Assignment.id == TestAttempt.assignment_id)
        .where(
            TestAttempt.finished_at.is_(None),
            or_(
                and_(
                    Assignment.deadline.is_not(None),
                    Assignment.deadline <= now,
                ),
                and_(
                    Assignment.duration_minutes.is_not(None),
                    duration_end <= now,
                ),
            ),
        )
        # Сначала самые старые сроки: так просроченные работы не копятся.
        .order_by(
            Assignment.deadline.asc().nulls_last(),
            TestAttempt.started_at.asc(),
        )
        .limit(batch_size)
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

    # Ответы всех попыток пачки — одним запросом. Раньше на каждую попытку
    # выполнялся отдельный SELECT (и ещё один SUM), что при дедлайне давало
    # сотни лишних запросов и растягивало транзакцию.
    attempt_ids = [attempt.id for attempt, _ in expired]
    answer_rows = (
        await session.execute(
            select(StudentAnswer).where(StudentAnswer.attempt_id.in_(attempt_ids))
        )
    ).scalars().all()
    answers_by_attempt: dict[uuid.UUID, list[StudentAnswer]] = defaultdict(list)
    for answer in answer_rows:
        answers_by_attempt[answer.attempt_id].append(answer)

    # Число вложений по ответам пачки — одним запросом. Нужно, чтобы ответ
    # с одними файлами не считался пустым и не удалялся при авто-завершении.
    attachment_counts: dict[uuid.UUID, int] = {}
    if answer_rows:
        count_rows = (
            await session.execute(
                select(
                    AnswerAttachment.answer_id,
                    func.count(AnswerAttachment.id),
                )
                .where(
                    AnswerAttachment.answer_id.in_([answer.id for answer in answer_rows])
                )
                .group_by(AnswerAttachment.answer_id)
            )
        ).all()
        attachment_counts = {answer_id: count for answer_id, count in count_rows}

    # Снимок конфига сдачи на старте попытки. Именно он определяет, уйдёт ли
    # просроченный ответ на ручную проверку: настройки варианта/задания могли
    # измениться после старта.
    snapshot_configs: dict[uuid.UUID, dict[uuid.UUID, dict]] = defaultdict(dict)
    snapshot_rows = (
        await session.execute(
            select(
                AttemptTaskConfig.attempt_id,
                AttemptTaskConfig.task_id,
                AttemptTaskConfig.submission_config,
            ).where(AttemptTaskConfig.attempt_id.in_(attempt_ids))
        )
    ).all()
    for attempt_id, task_id, config in snapshot_rows:
        snapshot_configs[attempt_id][task_id] = config

    template_configs: dict[int, Optional[dict]] = {}
    tasks_cache: dict[int, dict[uuid.UUID, Task]] = {}
    finalized = 0
    events: list[tuple[uuid.UUID, int, int, uuid.UUID, float]] = []
    for attempt, assignment in expired:
        tasks = tasks_cache.get(attempt.test_template_id)
        if tasks is None:
            tasks = await _tasks_for_template(session, attempt.test_template_id)
            tasks_cache[attempt.test_template_id] = tasks

        if attempt.test_template_id not in template_configs:
            template_configs[attempt.test_template_id] = (
                await session.execute(
                    select(TestTemplate.submission_config).where(
                        TestTemplate.id == attempt.test_template_id
                    )
                )
            ).scalar_one_or_none()
        variant_config = template_configs[attempt.test_template_id]

        score = 0.0
        for answer in answers_by_attempt.get(attempt.id, ()):
            task = tasks.get(answer.task_id)
            if task is None or not answer_has_content(
                answer.user_answer,
                answer.payload,
                answer.comment,
                answer.code,
                attachment_counts.get(answer.id, 0),
            ):
                await session.delete(answer)
                continue
            saved_config = snapshot_configs.get(attempt.id, {}).get(answer.task_id)
            config = (
                effective_submission_config(saved_config)
                if saved_config is not None
                else resolve_submission_config(variant_config, task.submission_config)
            )
            _grade_saved_answer(answer, task, config)
            score += float(answer.points or 0.0)

        attempt.score = score
        # Фиксируем фактическое время окончания: более раннее из жёсткого
        # срока и конца отведённой на попытку длительности.
        attempt_end = assignment.deadline
        if assignment.duration_minutes:
            duration_limit = attempt.started_at + timedelta(
                minutes=assignment.duration_minutes
            )
            if attempt_end is None or duration_limit < attempt_end:
                attempt_end = duration_limit
        attempt.finished_at = attempt_end
        attempt.checksum = _attempt_checksum(tasks, list(answers_by_attempt.get(attempt.id, ())))
        finalized += 1
        events.append(
            (
                attempt.id,
                assignment.id,
                attempt.test_template_id,
                attempt.student_id,
                score,
            )
        )

    # Одна короткая транзакция на пачку: блокировки снимаются до следующей
    # пачки и не мешают ученикам сохранять ответы.
    await session.commit()

    for attempt_id, assignment_id, template_id, student_id, score in events:
        log_event(
            "attempt_auto_submitted",
            "попытка завершена по времени окончания",
            attempt_id=str(attempt_id),
            assignment_id=assignment_id,
            test_template_id=template_id,
            student_id=str(student_id),
            score=score,
            reason="deadline",
        )

    return finalized
