import hashlib
import re
from datetime import datetime
from typing import Dict, List, Optional
import uuid
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import delete, func, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import load_only, selectinload

from app.core.business_log import log_event
from app.core.database import get_db
from app.api.access import can_access_student
from app.api.deps import get_current_user
from app.api.score_scales import convert_primary_score
from app.core.checksum import attempt_checksum
from app.core.grading import (
    STATUS_AWAITING_REVIEW,
    grade_task_answer,
    task_max_points_for,
)
from app.services.attempt_finalizer import (
    answer_has_content,
    finalize_expired_attempts,
)
from app.models.models import (
    AnswerAttachment,
    Assignment,
    AttemptTaskConfig,
    Notification,
    Review,
    Rubric,
    StudentAnswer,
    Task,
    TestAttempt,
    TestTemplate,
    TestTemplateTask,
    User,
)
from app.schemas.submission import AttachmentOut
from app.services.submission_config import (
    effective_submission_config,
    extends_manual_review,
    resolve_submission_config,
)
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/v1/attempts", tags=["Attempts & Solving"])

# --- Pydantic схемы ---
class StartAttemptRequest(BaseModel):
    assignment_id: int = Field(..., description="ID назначения (Assignment)")
    registration_blank_number: Optional[str] = Field(None, description="Номер бланка регистрации (13 цифр) для полной имитации")


class SubmitAnswerItem(BaseModel):
    task_id: uuid.UUID
    user_answer: str = ""
    # Структурированный ответ (Часть 2: подполя, план) — ТЗ, раздел 9.1.
    payload: Optional[dict] = None
    # Дополнительные каналы сдачи (docs/student-submissions.md).
    comment: Optional[str] = None
    code: Optional[str] = None
    code_language: Optional[str] = None


class SubmitAttemptRequest(BaseModel):
    answers: List[SubmitAnswerItem]


class CheckAnswerRequest(BaseModel):
    task_id: uuid.UUID
    user_answer: str = ""
    payload: Optional[dict] = None
    comment: Optional[str] = None
    code: Optional[str] = None
    code_language: Optional[str] = None


class SaveAnswersRequest(BaseModel):
    answers: List[SubmitAnswerItem]


# --- Вспомогательные функции ---

async def _load_attempt(
    session: AsyncSession,
    attempt_id: uuid.UUID,
    *,
    for_update: bool = False,
    for_share: bool = False,
) -> TestAttempt:
    """Загружает попытку; при необходимости — с блокировкой строки.

    ``FOR SHARE`` используется для сохранения/проверки ответа: несколько таких
    запросов к одной попытке не блокируют друг друга, но сдача (``FOR UPDATE``)
    и финализатор ждут, пока они не завершатся. Это не даёт записать ответ уже
    после завершения попытки и при этом не сериализует параллельные проверки.
    """
    stmt = select(TestAttempt).where(TestAttempt.id == attempt_id)
    if for_update:
        stmt = stmt.with_for_update()
    elif for_share:
        stmt = stmt.with_for_update(read=True)
    stmt = stmt.execution_options(populate_existing=True)
    attempt = (await session.execute(stmt)).scalar_one_or_none()
    if not attempt:
        raise HTTPException(status_code=404, detail="Попытка не найдена")
    return attempt


async def _variant_tasks(session: AsyncSession, template_id: int) -> Dict[uuid.UUID, Task]:
    """Все задачи варианта: {task_id: Task} (нужны номер и ключ для проверки).

    Загружаем только поля, которые нужны для проверки ответа. Условия задач
    (``text``) и авторские решения — большие текстовые колонки; на каждом
    сохранении/проверке ответа они не нужны, а при 30 учениках дают лишний
    трафик из PostgreSQL и нагрузку на память.
    """
    rows = (
        await session.execute(
            select(Task)
            .options(
                load_only(
                    Task.id,
                    Task.number,
                    Task.key,
                    Task.part,
                    Task.answer_type,
                    Task.max_score,
                    Task.scoring_config,
                    Task.submission_config,
                )
            )
            .join(TestTemplateTask, TestTemplateTask.task_id == Task.id)
            .where(TestTemplateTask.test_template_id == template_id)
        )
    ).scalars().all()
    return {task.id: task for task in rows}


async def _variant_submission_config(
    session: AsyncSession, template_id: int
) -> Optional[dict]:
    """Настройки сдачи, заданные на уровне варианта."""
    return (
        await session.execute(
            select(TestTemplate.submission_config).where(TestTemplate.id == template_id)
        )
    ).scalar_one_or_none()


async def _submission_config_for_attempt(
    session: AsyncSession, attempt_id: uuid.UUID
) -> Optional[dict]:
    """Настройки варианта по попытке (для путей, где передан только attempt_id)."""
    return (
        await session.execute(
            select(TestTemplate.submission_config)
            .join(TestAttempt, TestAttempt.test_template_id == TestTemplate.id)
            .where(TestAttempt.id == attempt_id)
        )
    ).scalar_one_or_none()


async def _snapshot_task_configs(
    session: AsyncSession,
    attempt_id: uuid.UUID,
    tasks: List[Task],
    variant_config: Optional[dict] = None,
) -> None:
    """Фиксирует конфиг сдачи на старте попытки (``attempt_task_configs``).

    В снимок пишется итоговый конфиг (вариант → задание → умолчания), чтобы
    изменения варианта во время прохождения не влияли на текущих учеников.
    Уже существующие снимки не трогаем (``ON CONFLICT DO NOTHING``): при
    возобновлении попытки правила должны остаться теми же, что в начале.
    """
    if not tasks:
        return
    values = [
        {
            "attempt_id": attempt_id,
            "task_id": task.id,
            "submission_config": resolve_submission_config(
                variant_config, task.submission_config
            ),
        }
        for task in tasks
    ]
    await session.execute(
        pg_insert(AttemptTaskConfig)
        .values(values)
        .on_conflict_do_nothing(
            index_elements=[AttemptTaskConfig.attempt_id, AttemptTaskConfig.task_id]
        )
    )


async def _submission_configs(
    session: AsyncSession,
    attempt_id: uuid.UUID,
    tasks: Dict[uuid.UUID, Task],
    variant_config: Optional[dict] = None,
) -> Dict[uuid.UUID, dict]:
    """Эффективный конфиг по каждому заданию: снимок попытки или живой конфиг.

    ``variant_config`` можно передать, если он уже загружен; иначе настройки
    варианта читаются по попытке.
    """
    snapshot = {
        task_id: config
        for task_id, config in (
            await session.execute(
                select(AttemptTaskConfig.task_id, AttemptTaskConfig.submission_config).where(
                    AttemptTaskConfig.attempt_id == attempt_id
                )
            )
        ).all()
    }
    if variant_config is None and any(task_id not in snapshot for task_id in tasks):
        variant_config = await _submission_config_for_attempt(session, attempt_id)
    result: Dict[uuid.UUID, dict] = {}
    for task_id, task in tasks.items():
        saved = snapshot.get(task_id)
        if saved is not None:
            result[task_id] = effective_submission_config(saved)
        else:
            result[task_id] = resolve_submission_config(
                variant_config, task.submission_config
            )
    return result


def _attachment_out(attachment: AnswerAttachment) -> AttachmentOut:
    media = attachment.media_asset
    return AttachmentOut(
        id=attachment.id,
        media_id=attachment.media_asset_id,
        filename=media.filename if media else "",
        content_type=media.content_type if media else "application/octet-stream",
        size=media.size if media else 0,
        kind=attachment.kind,
        caption=attachment.caption,
        url=f"/api/v1/media/{attachment.media_asset_id}",
    )


async def _attachments_by_answer(
    session: AsyncSession, answer_ids: List[uuid.UUID]
) -> Dict[uuid.UUID, List[AttachmentOut]]:
    """Вложения ответов, сгруппированные по ``answer_id``."""
    if not answer_ids:
        return {}
    rows = (
        await session.execute(
            select(AnswerAttachment)
            .options(selectinload(AnswerAttachment.media_asset))
            .where(AnswerAttachment.answer_id.in_(answer_ids))
            .order_by(AnswerAttachment.sort_order, AnswerAttachment.created_at)
        )
    ).scalars().all()
    grouped: Dict[uuid.UUID, List[AttachmentOut]] = {}
    for attachment in rows:
        grouped.setdefault(attachment.answer_id, []).append(_attachment_out(attachment))
    return grouped


async def _attempt_score(session: AsyncSession, attempt_id: uuid.UUID) -> float:
    total = (
        await session.execute(
            select(func.coalesce(func.sum(StudentAnswer.points), 0.0)).where(
                StudentAnswer.attempt_id == attempt_id
            )
        )
    ).scalar_one()
    return float(total)



def _task_max_points(task: Task) -> float:
    """Максимум баллов задания: явный ``max_score`` или легаси-логика."""
    return task_max_points_for(task.number, task.key, task.max_score)


async def _submit_result_payload(
    session: AsyncSession,
    attempt: TestAttempt,
    tasks: Dict[uuid.UUID, Task],
    answers: List[StudentAnswer],
    *,
    message: str,
) -> dict:
    """Единый формат ответа на сдачу (в т.ч. идемпотентный повтор)."""
    statuses = [row.status for row in answers]
    max_score = sum(_task_max_points(task) for task in tasks.values())
    return {
        "message": message,
        "attempt_id": attempt.id,
        "correct_answers": statuses.count("correct"),
        "partial_answers": statuses.count("partial"),
        "total_tasks": len(tasks),
        "score": attempt.score,
        "max_score": max_score,
        # Тестовый балл по шкале перевода (ТЗ, раздел 12); None — шкалы нет.
        "test_score": await _test_score_for_attempt(session, attempt),
        "finished_at": attempt.finished_at,
        "checksum": attempt.checksum,
    }


def _is_manual_review(task: Task, config: Optional[dict] = None) -> bool:
    """Ответ проверяется учителем вручную (только Часть 2).

    Часть 1 всегда проверяется автоматически, даже если в конфиге сдачи
    включён ``review_policy = manual``: файлы, код и комментарий в ней — лишь
    каналы обратной связи и не блокируют итоговый балл.
    """
    return extends_manual_review(task, config)


def _review_view(review: Review) -> dict:
    """Проверка ответа для разбора: баллы по критериям и журнал замечаний.

    Формат совпадает с ``app.schemas.review.ReviewOut``; собран вручную, чтобы
    ``attempts`` не зависел от ``reviews`` (иначе получился бы цикл импортов).
    """
    scores = sorted(
        review.criterion_scores,
        key=lambda s: ((s.criterion_code or ""), (s.criterion_title or "")),
    )
    annotations = sorted(review.annotations, key=lambda a: (a.created_at, str(a.id)))
    return {
        "id": review.id,
        "status": review.status,
        "total_score": review.total_score,
        "comment": review.comment,
        "completed_at": review.completed_at,
        "criterion_scores": [
            {
                "id": s.id,
                "criterion_id": s.criterion_id,
                "criterion_code": s.criterion_code,
                "criterion_title": s.criterion_title,
                "max_points": s.max_points,
                "points": s.points,
                "checked_elements": [int(x) for x in (s.checked_elements or [])],
            }
            for s in scores
        ],
        "annotations": [
            {
                "id": a.id,
                "criterion_id": a.criterion_id,
                "criterion_title": a.criterion_title,
                "element_index": a.element_index,
                "element_label": a.element_label,
                "points_delta": a.points_delta,
                "reason": a.reason,
                "comment": a.comment,
                "field": a.field,
                "start": a.start,
                "end": a.end,
                "quote": a.quote,
                "attachment_id": a.attachment_id,
                "image_x": a.image_x,
                "image_y": a.image_y,
                "image_width": a.image_width,
                "image_height": a.image_height,
            }
            for a in annotations
        ],
    }


async def _load_reviews_by_answer(
    session: AsyncSession, answer_ids: List[uuid.UUID]
) -> Dict[uuid.UUID, Review]:
    """Проверки по ответам попытки (со баллами и замечаниями) одним запросом."""
    if not answer_ids:
        return {}
    rows = (
        await session.execute(
            select(Review)
            .options(
                selectinload(Review.criterion_scores),
                selectinload(Review.annotations),
            )
            .where(Review.student_answer_id.in_(answer_ids))
        )
    ).scalars().all()
    return {review.student_answer_id: review for review in rows}


async def _attachment_counts(
    session: AsyncSession, answer_ids: List[uuid.UUID]
) -> Dict[uuid.UUID, int]:
    """Число вложений по каждому ответу (для проверки «ответ не пуст»)."""
    if not answer_ids:
        return {}
    rows = (
        await session.execute(
            select(AnswerAttachment.answer_id, func.count(AnswerAttachment.id))
            .where(AnswerAttachment.answer_id.in_(answer_ids))
            .group_by(AnswerAttachment.answer_id)
        )
    ).all()
    return {answer_id: int(count) for answer_id, count in rows}


async def _attempts_awaiting_review(
    session: AsyncSession, attempt_ids: List[uuid.UUID]
) -> set:
    """Подмножество попыток, у которых есть ответы Части 2 на проверке (ТЗ, 11)."""
    if not attempt_ids:
        return set()
    rows = await session.execute(
        select(StudentAnswer.attempt_id)
        .where(
            StudentAnswer.attempt_id.in_(attempt_ids),
            StudentAnswer.status == STATUS_AWAITING_REVIEW,
        )
        .distinct()
    )
    return set(rows.scalars().all())


async def _attempts_with_part2_answers(session: AsyncSession, attempt_ids: List[uuid.UUID]) -> set:
    """Попытки, в которых есть сохранённые ответы Части 2 (ручная проверка)."""
    if not attempt_ids:
        return set()
    rows = (
        await session.execute(
            select(StudentAnswer.attempt_id)
            .join(Task, Task.id == StudentAnswer.task_id)
            .where(
                StudentAnswer.attempt_id.in_(attempt_ids),
                Task.part == 2,
            )
            .distinct()
        )
    )
    return set(rows.scalars().all())


def _review_status_for(
    attempt: TestAttempt, pending: set, part2: set
) -> Optional[str]:
    """Статус проверки попытки: awaiting_review / reviewed / None (без Части 2)."""
    if attempt.id in pending:
        return "awaiting_review"
    if attempt.finished_at is not None and attempt.id in part2:
        return "reviewed"
    return None


def _stimulus_view(task: Task) -> Optional[dict]:
    """Общее условие задания для фронтенда (или ``None``).

    Ученику текст условия нужен, чтобы выполнить группу заданий (ТЗ, раздел 7).
    """
    stimulus = task.stimulus
    if stimulus is None:
        return None
    return {
        "id": str(stimulus.id),
        "kind": stimulus.kind,
        "title": stimulus.title,
        "numbers": stimulus.numbers,
        "content": stimulus.content,
    }


async def _template_max_score(session: AsyncSession, template_id: int) -> float:
    """Максимальный балл за вариант (учитывает каждую позицию, включая повторы)."""
    rows = (
        await session.execute(
            select(Task)
            .join(TestTemplateTask, TestTemplateTask.task_id == Task.id)
            .where(TestTemplateTask.test_template_id == template_id)
        )
    ).scalars().all()
    return float(sum(_task_max_points(task) for task in rows))


async def _test_score_for(
    session: AsyncSession,
    cache: Dict[tuple, Optional[int]],
    template: Optional[TestTemplate],
    score: Optional[float],
) -> Optional[int]:
    """Тестовый балл по шкале перевода (ТЗ, разделы 12, 18.5).

    Возвращает ``None``, если шкала не настроена или у варианта не задан год,
    а для предмета настроено несколько шкал. Если шкала одна, она применяется
    и к варианту без года. Кэш действует в пределах одного запроса.
    """
    if template is None or template.subject is None:
        return None
    if score is None:
        return None
    primary = int(round(score))
    key = (template.subject, template.year, primary)
    if key not in cache:
        cache[key] = await convert_primary_score(
            session, template.subject, template.year, primary
        )
    return cache[key]


async def _test_score_for_attempt(
    session: AsyncSession, attempt: TestAttempt
) -> Optional[int]:
    """Тестовый балл одной попытки (шаблон подтягивается по ``test_template_id``)."""
    template = (
        await session.execute(
            select(TestTemplate).where(TestTemplate.id == attempt.test_template_id)
        )
    ).scalar_one_or_none()
    return await _test_score_for(session, {}, template, attempt.score)


CODE_LANGUAGE_MAX = 32


def _clean_extras(
    config: dict,
    comment: Optional[str],
    code: Optional[str],
    code_language: Optional[str],
) -> tuple[Optional[str], Optional[str], Optional[str]]:
    """Нормализует и валидирует дополнительные каналы ответа.

    Возвращает значения для записи:
    - ``None`` — поле не передано, существующее значение надо сохранить;
    - ``""`` — поле явно очищено (в БД будет сохранён NULL);
    - непустая строка — новое значение.

    Лимиты берутся из эффективного конфига задания; без включённого канала
    непустое значение отклоняется, чтобы нельзя было обойти настройку задания.
    """
    if comment is None:
        cleaned_comment = None
    else:
        cleaned_comment = (comment or "").strip()
        comment_cfg = config.get("comment") or {}
        if cleaned_comment:
            if not comment_cfg.get("enabled"):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Это задание не принимает комментарий",
                )
            max_length = int(comment_cfg.get("max_length") or 2000)
            if len(cleaned_comment) > max_length:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Комментарий длиннее {max_length} символов",
                )

    if code is None:
        cleaned_code = None
        cleaned_language = (
            (code_language or "").strip()[:CODE_LANGUAGE_MAX]
            if code_language is not None
            else None
        )
    else:
        cleaned_code = code if code.strip() else ""
        code_cfg = config.get("code") or {}
        if cleaned_code:
            if not code_cfg.get("enabled"):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Это задание не принимает код",
                )
            max_bytes = int(code_cfg.get("max_bytes") or 131072)
            if len(cleaned_code.encode("utf-8")) > max_bytes:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Код больше {max_bytes} байт",
                )
            language = (code_language or code_cfg.get("language") or "python").strip()
            cleaned_language = language[:CODE_LANGUAGE_MAX] or "python"
        else:
            # Код очищен — язык без кода не имеет смысла.
            cleaned_language = ""

    return cleaned_comment, cleaned_code, cleaned_language


def _apply_answer(
    answer: StudentAnswer,
    task: Task,
    user_answer: str,
    payload: Optional[dict] = None,
    *,
    comment: Optional[str] = None,
    code: Optional[str] = None,
    code_language: Optional[str] = None,
    config: Optional[dict] = None,
) -> tuple[str, float]:
    """Проверяет ответ и записывает результат в строку StudentAnswer.

    Развёрнутые ответы Части 2 автоматически не оцениваются — им ставится
    статус ``на_проверке`` (ТЗ, раздел 6.2). Часть 1 проверяется всегда
    автоматически, даже при ``review_policy = manual`` в конфиге сдачи:
    дополнительные каналы не должны задерживать итоговый балл. Остальные
    задания проверяются по конфигурации задания, а без неё — легаси-логикой
    информатики.

    ``user_answer`` — текстовое представление ответа (обрезается до длины
    колонки), ``payload`` — структурированный ответ Части 2 (подполя, план).
    ``comment``/``code`` — необязательные каналы сдачи.
    """
    answer.user_answer = (user_answer or "")[:255]
    if payload is not None:
        answer.payload = payload
    if comment is not None:
        answer.comment = comment or None
    if code is not None:
        answer.code = code or None
    if code_language is not None:
        answer.code_language = code_language or None
    if _is_manual_review(task, config):
        answer.is_correct = False
        answer.status = STATUS_AWAITING_REVIEW
        answer.points = 0.0
    else:
        status, points = grade_task_answer(
            task.number,
            task.key,
            user_answer,
            max_score=task.max_score,
            scoring_config=task.scoring_config,
        )
        answer.is_correct = status == "correct"
        answer.status = status
        answer.points = points
    answer.answered_at = datetime.utcnow()
    return answer.status, answer.points


def _answer_values(
    attempt_id: uuid.UUID,
    task: Task,
    user_answer: str,
    payload: Optional[dict],
    *,
    comment: Optional[str] = None,
    code: Optional[str] = None,
    code_language: Optional[str] = None,
    config: Optional[dict] = None,
) -> dict:
    """Готовит значения для атомарного upsert ответа.

    Оценка считается в Python, а запись делает PostgreSQL через
    ``INSERT ... ON CONFLICT``. Так одновременные сохранения одного задания
    не создают дубли и не требуют блокировать всю попытку на время проверки.
    """
    candidate = StudentAnswer(
        attempt_id=attempt_id,
        task_id=task.id,
        user_answer=(user_answer or "")[:255],
        is_correct=False,
        status="incorrect",
        points=0.0,
        payload=payload,
    )
    _apply_answer(
        candidate,
        task,
        user_answer,
        payload,
        comment=comment,
        code=code,
        code_language=code_language,
        config=config,
    )
    return {
        "attempt_id": attempt_id,
        "task_id": task.id,
        "user_answer": candidate.user_answer,
        "is_correct": candidate.is_correct,
        "status": candidate.status,
        "points": candidate.points,
        "payload": payload,
        "comment": candidate.comment,
        "code": candidate.code,
        "code_language": candidate.code_language,
        "answered_at": candidate.answered_at,
    }


async def _upsert_answer(
    session: AsyncSession,
    values: dict,
    *,
    preserve_payload: bool = False,
    preserve_extras: bool = False,
) -> StudentAnswer:
    """Вставляет ответ или обновляет существующий по (attempt_id, task_id).

    ``preserve_payload``/``preserve_extras`` означают «поле не передано»:
    прежнее значение в БД сохраняется. Так ``/check`` в тренажёре не стирает
    код и комментарий, если клиент прислал только короткий ответ. Пустая
    строка для очистки приходит как явный ``""`` и перезаписывает значение.
    """
    stmt = pg_insert(StudentAnswer).values(**values)
    excluded = stmt.excluded
    payload_value = (
        func.coalesce(excluded.payload, StudentAnswer.payload)
        if preserve_payload
        else excluded.payload
    )
    comment_value = (
        func.coalesce(excluded.comment, StudentAnswer.comment)
        if preserve_extras
        else excluded.comment
    )
    code_value = (
        func.coalesce(excluded.code, StudentAnswer.code)
        if preserve_extras
        else excluded.code
    )
    code_language_value = (
        func.coalesce(excluded.code_language, StudentAnswer.code_language)
        if preserve_extras
        else excluded.code_language
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=[StudentAnswer.attempt_id, StudentAnswer.task_id],
        set_={
            "user_answer": excluded.user_answer,
            "is_correct": excluded.is_correct,
            "status": excluded.status,
            "points": excluded.points,
            "payload": payload_value,
            "comment": comment_value,
            "code": code_value,
            "code_language": code_language_value,
            "answered_at": excluded.answered_at,
        },
    ).returning(StudentAnswer)
    return (await session.execute(stmt)).scalar_one()


async def _sync_attempt_score(
    session: AsyncSession,
    attempt_id: uuid.UUID,
) -> float:
    """Пересчитывает score попытки одной SQL-командой.

    Advisory lock нужен, чтобы два параллельных ``/check`` не перезаписали
    итог устаревшим значением: второй ждёт первого и считает score уже после
    его коммита. Блокировка берётся только на короткий UPDATE, без заданий.
    """
    await session.execute(
        text(
            "SELECT pg_advisory_xact_lock("
            "hashtext('kege:attempt-score'), hashtext(:key))"
        ),
        {"key": str(attempt_id)},
    )
    score_subquery = (
        select(func.coalesce(func.sum(StudentAnswer.points), 0.0))
        .where(StudentAnswer.attempt_id == attempt_id)
        .scalar_subquery()
    )
    score = (
        await session.execute(
            update(TestAttempt)
            .where(TestAttempt.id == attempt_id)
            .values(score=score_subquery)
            .returning(TestAttempt.score)
        )
    ).scalar_one()
    return float(score)


# --- Эндпоинты ---


@router.post("/start", status_code=status.HTTP_201_CREATED)
async def start_test_attempt(
    data: StartAttemptRequest,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Начало прохождения теста учеником"""
    
    # 1. Проверяем существование назначения
    assignment_stmt = select(Assignment).where(Assignment.id == data.assignment_id)
    assignment_res = await session.execute(assignment_stmt)
    assignment = assignment_res.scalar_one_or_none()

    if not assignment:
        raise HTTPException(status_code=404, detail="Назначение не найдено")

    # 2. Проверяем, что назначение адресовано этому ученику
    user_roles = [role.name for role in current_user.roles]
    is_staff = ("teacher" in user_roles) or ("admin" in user_roles)
    if not is_staff:
        if assignment.student_id is not None and assignment.student_id != current_user.id:
            raise HTTPException(status_code=403, detail="Это назначение предназначено другому ученику")
        if assignment.group_id is not None:
            from app.models.models import group_students

            member = (
                await session.execute(
                    select(group_students.c.group_id).where(
                        group_students.c.group_id == assignment.group_id,
                        group_students.c.student_id == current_user.id,
                    )
                )
            ).first() is not None
            if not member:
                raise HTTPException(status_code=403, detail="Вы не состоите в группе этого назначения")

    # 3. Проверяем время открытия, если оно задано
    if assignment.start_time and datetime.utcnow() < assignment.start_time:
        raise HTTPException(status_code=400, detail="Этот вариант ещё не открыт для прохождения")

    # 4. Если время окончания уже прошло, сначала закрываем незавершённую
    #    попытку ученика (если она есть), затем не даём начать новую.
    await finalize_expired_attempts(
        session,
        assignment_ids=[assignment.id],
        student_ids=[current_user.id],
    )
    # Продолжение незавершённой попытки (в т.ч. trainer после дедлайна)
    # обрабатывается ниже, после поиска незавершённой попытки. Новая попытка
    # после истечения срока запрещается там же (в ветке создания новой).

    # 5. Получаем задачи варианта (TestTemplateTask) вместе с самими задачами (Task), отсортированные по порядку
    tasks_stmt = (
        select(Task, TestTemplateTask.order)
        .options(selectinload(Task.files), selectinload(Task.stimulus))  # Подгружаем файлы и условие сразу, иначе lazy-load упадёт в async-контексте
        .join(TestTemplateTask, TestTemplateTask.task_id == Task.id)
        .where(TestTemplateTask.test_template_id == assignment.test_template_id)
        .order_by(TestTemplateTask.order)
    )
    tasks_res = await session.execute(tasks_stmt)
    rows = tasks_res.all()

    if not rows:
        raise HTTPException(status_code=400, detail="В этом варианте пока нет задач")

    # 6. Параллельные start одного ученика не должны создать две незавершённые
    #    попытки. Advisory lock не блокирует строку попытки и живёт до commit:
    #    второй запрос дождётся первого и увидит уже созданную попытку.
    await session.execute(
        text(
            "SELECT pg_advisory_xact_lock("
            "hashtext('kege:attempt-start'), hashtext(:key))"
        ),
        {"key": f"{assignment.id}:{current_user.id}"},
    )

    # 7. Если у ученика уже есть незавершённая попытка по этому назначению —
    #    продолжаем её, а не создаём новую: так не теряются ответы и не
    #    расходуется лимит попыток.
    attempt = (
        await session.execute(
            select(TestAttempt)
            .where(
                TestAttempt.assignment_id == assignment.id,
                TestAttempt.student_id == current_user.id,
                TestAttempt.finished_at.is_(None),
            )
            .order_by(TestAttempt.started_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    resumed = attempt is not None

    # Отпускаем advisory lock до чтения ответов/сборки ответа. Для новой
    # попытки commit ниже сделает это сам.
    if (
        not resumed
        and getattr(assignment, "mode", None) == "simulation"
        and getattr(assignment, "full_simulation", False)
    ):
        num = getattr(data, "registration_blank_number", None)
        if not (isinstance(num, str) and re.fullmatch(r"[0-9]{13}", num)):
            raise HTTPException(
                status_code=400,
                detail="Номер бланка регистрации должен состоять из 13 цифр",
            )

    if resumed:
        await session.commit()

    if attempt is None:
        # Новая попытка после истечения крайнего срока запрещена единообразно
        # (deadline <= now). Незавершённая попытка (в т.ч. trainer) обрабатывается
        # выше как resumed и сюда не попадает.
        if assignment.deadline and datetime.utcnow() >= assignment.deadline:
            raise HTTPException(
                status_code=400,
                detail="Время окончания этого варианта уже истекло",
            )
        # 8. Считаем попытки ученика по этому назначению. Номер нужен и для
        #    лимита, и для настройки «решение с попытки N».
        attempts_made = (
            await session.execute(
                select(func.count())
                .select_from(TestAttempt)
                .where(
                    TestAttempt.assignment_id == assignment.id,
                    TestAttempt.student_id == current_user.id,
                )
            )
        ).scalar_one()
        if assignment.max_attempts is not None and attempts_made >= assignment.max_attempts:
            raise HTTPException(
                status_code=400,
                detail=f"Исчерпан лимит попыток ({assignment.max_attempts})",
            )

        # 9. Создаем попытку (TestAttempt)
        blank_number = None
        if getattr(assignment, "mode", None) == "simulation" and getattr(assignment, "full_simulation", False):
            blank_number = getattr(data, "registration_blank_number", None)
        attempt = TestAttempt(
            assignment_id=assignment.id,
            test_template_id=assignment.test_template_id,
            student_id=current_user.id,
            attempt_number=attempts_made + 1,
            started_at=datetime.utcnow(),
            registration_blank_number=blank_number,
        )
        session.add(attempt)
        await session.commit()
        await session.refresh(attempt)

        if (assignment.mode or "exam") == "trainer":
            last_attempt = (
                await session.execute(
                    select(TestAttempt)
                    .where(
                        TestAttempt.assignment_id == assignment.id,
                        TestAttempt.student_id == current_user.id,
                        TestAttempt.id != attempt.id,
                    )
                    .order_by(TestAttempt.started_at.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            if last_attempt is not None:
                prev_answers = (
                    await session.execute(
                        select(StudentAnswer).where(StudentAnswer.attempt_id == last_attempt.id)
                    )
                ).scalars().all()
                for prev in prev_answers:
                    session.add(
                        StudentAnswer(
                            attempt_id=attempt.id,
                            task_id=prev.task_id,
                            user_answer=(prev.user_answer or "")[:255],
                            is_correct=False,
                            status="incorrect",
                            points=0.0,
                            payload=prev.payload,
                            comment=prev.comment,
                            code=prev.code,
                            code_language=prev.code_language,
                            answered_at=prev.answered_at,
                        )
                    )
                if prev_answers:
                    await session.commit()
                    await session.refresh(attempt)

    # 10. Снимок конфига сдачи: правила не должны меняться, если учитель
    #     отредактирует вариант или задание, пока ученик пишет.
    rows_tasks = [task for task, _order in rows]
    variant_config = await _variant_submission_config(session, assignment.test_template_id)
    await _snapshot_task_configs(
        session, attempt.id, rows_tasks, variant_config=variant_config
    )
    await session.commit()
    configs = await _submission_configs(
        session,
        attempt.id,
        {task.id: task for task in rows_tasks},
        variant_config=variant_config,
    )

    # 11. Ранее сохранённые ответы — чтобы ученик продолжил с того же места
    answer_rows = (
        await session.execute(
            select(StudentAnswer).where(StudentAnswer.attempt_id == attempt.id)
        )
    ).scalars().all()
    answers_by_task = {row.task_id: row for row in answer_rows}
    attachments_by_answer = await _attachments_by_answer(
        session, [row.id for row in answer_rows]
    )

    # 12. Формируем список задач для ученика (скрываем правильные ответы!)
    tasks_for_student = []
    for task, order in rows:
        saved = answers_by_task.get(task.id)
        tasks_for_student.append({
            "order": order,
            "task_id": task.id,
            "number": task.number,  # Номер задания из ЕГЭ (1-27)
            "text": task.text,
            "part": task.part,
            "answer_type": task.answer_type,
            "answer_spec": task.answer_spec,
            "stimulus": _stimulus_view(task),
            "files": [{"id": f.id, "name": f.name, "relative_url": f.relative_url} for f in task.files],
            "submission_config": configs.get(task.id),
            "user_answer": saved.user_answer if saved else "",
            "payload": saved.payload if saved else None,
            "comment": saved.comment if saved else None,
            "code": saved.code if saved else None,
            "code_language": saved.code_language if saved else None,
            "attachments": attachments_by_answer.get(saved.id, []) if saved else [],
            "status": saved.status if saved else None,
        })

    log_event(
        "attempt_resumed" if resumed else "attempt_started",
        "ученик продолжил прохождение" if resumed else "ученик начал прохождение",
        attempt_id=str(attempt.id),
        assignment_id=assignment.id,
        test_template_id=assignment.test_template_id,
        mode=assignment.mode,
        student_id=str(current_user.id),
        username=current_user.username,
        tasks_total=len(tasks_for_student),
        resumed=resumed,
    )

    return {
        "attempt_id": attempt.id,
        "assignment_id": assignment.id,
        "test_template_id": assignment.test_template_id,
        "mode": assignment.mode,
        "attempt_number": attempt.attempt_number,
        "started_at": attempt.started_at,
        "resumed": resumed,
        "registration_blank_number": getattr(attempt, "registration_blank_number", None),
        "tasks": tasks_for_student
    }


@router.post("/{attempt_id}/submit")
async def submit_test_attempt(
    attempt_id: uuid.UUID,
    data: SubmitAttemptRequest,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Отправка ответов, автоматическая проверка и завершение попытки"""
    
    # 1. Сначала читаем попытку без блокировки и загружаем задания. Строку
    #    фиксируем только перед изменением ответов: так submit не держит
    #    блокировку на время чтения всех задач варианта.
    attempt = await _load_attempt(session, attempt_id)

    if attempt.student_id != current_user.id:
        raise HTTPException(status_code=403, detail="Это чужая попытка")

    # 2. Задачи варианта (нужны ключ и номер для проверки, в т.ч. частичной)
    tasks = await _variant_tasks(session, attempt.test_template_id)
    configs = await _submission_configs(session, attempt.id, tasks)

    # 3. Идемпотентность: если браузер не получил ответ на первый submit
    #    (или ученик нажал кнопку дважды), возвращаем уже сохранённый итог,
    #    а не ошибку «попытка уже завершена».
    if attempt.finished_at:
        existing_rows = (
            await session.execute(
                select(StudentAnswer).where(StudentAnswer.attempt_id == attempt.id)
            )
        ).scalars().all()
        return await _submit_result_payload(
            session,
            attempt,
            tasks,
            existing_rows,
            message="Тест уже был сдан",
        )

    # 4. Фиксируем строку. Сохранение/проверка держат FOR SHARE, поэтому
    #    submit дождётся их завершения и увидит последние ответы. Повторно
    #    проверяем finished_at: между чтением и блокировкой могла пройти сдача.
    attempt = await _load_attempt(session, attempt_id, for_update=True)
    if attempt.student_id != current_user.id:
        raise HTTPException(status_code=403, detail="Это чужая попытка")

    existing_rows = (
        await session.execute(
            select(StudentAnswer).where(StudentAnswer.attempt_id == attempt.id)
        )
    ).scalars().all()
    answers_by_task = {row.task_id: row for row in existing_rows}
    attachment_counts = await _attachment_counts(session, [row.id for row in existing_rows])

    if attempt.finished_at:
        return await _submit_result_payload(
            session,
            attempt,
            tasks,
            existing_rows,
            message="Тест уже был сдан",
        )

    # 5. Обрабатываем каждый присланный ответ (обновляем, создаём или удаляем).
    #    Фронтенд при завершении отправляет все поля, включая пустые: так
    #    очищенный ответ не останется в БД от предыдущего черновика.
    for ans in data.answers:
        task = tasks.get(ans.task_id)
        if task is None:
            continue  # Пропускаем чужие/несуществующие задачи

        config = configs.get(ans.task_id) or effective_submission_config(
            task.submission_config
        )
        extras_fields = {"comment", "code", "code_language"}
        extras_given = bool(extras_fields & ans.model_fields_set)
        raw_comment = ans.comment if "comment" in ans.model_fields_set else None
        raw_code = ans.code if "code" in ans.model_fields_set else None
        raw_code_language = ans.code_language if "code_language" in ans.model_fields_set else None
        comment, code, code_language = _clean_extras(
            config, raw_comment, raw_code, raw_code_language
        )

        row = answers_by_task.get(ans.task_id)
        # Не переданные в submit доп. поля не должны «обнулять» уже
        # сохранённые: для проверки наличия ответа берём значения из строки.
        effective_comment = comment if comment is not None else (row.comment if row else None)
        effective_code = code if code is not None else (row.code if row else None)
        if not answer_has_content(
            ans.user_answer,
            ans.payload,
            effective_comment,
            effective_code,
            attachment_counts.get(row.id, 0) if row is not None else 0,
        ):
            if row is not None:
                await session.delete(row)
                answers_by_task.pop(ans.task_id, None)
            continue

        if row is None:
            row = StudentAnswer(
                attempt_id=attempt.id,
                task_id=ans.task_id,
                user_answer=(ans.user_answer or "")[:255],
                is_correct=False,
                status="incorrect",
                points=0.0,
                payload=ans.payload,
            )
            session.add(row)
            answers_by_task[ans.task_id] = row

        _apply_answer(
            row,
            task,
            ans.user_answer,
            ans.payload,
            comment=comment,
            code=code,
            code_language=code_language,
            config=config,
        )

    # 5. Итоговый балл — сумма баллов за все сохранённые ответы
    await session.flush()
    attempt.score = await _attempt_score(session, attempt.id)
    attempt.finished_at = datetime.utcnow()
    attempt.checksum = attempt_checksum(tasks, list(answers_by_task.values()))

    # 6. Уведомляем учителя о сдаче (один раз на попытку), чтобы он мог
    # проверить Часть 2 и/или оставить комментарий к Части 1.
    if attempt.assignment_id is not None:
        assignment = (
            await session.execute(
                select(Assignment).where(Assignment.id == attempt.assignment_id)
            )
        ).scalar_one_or_none()
        if (
            assignment is not None
            and assignment.show_review
            and assignment.assigned_by
            and assignment.assigned_by != attempt.student_id
        ):
            existing_notification = (
                await session.execute(
                    select(Notification.id).where(
                        Notification.user_id == assignment.assigned_by,
                        Notification.kind == "attempt_submitted",
                        Notification.entity_type == "attempt",
                        Notification.entity_id == str(attempt.id),
                    )
                )
            ).scalar_one_or_none()
            if existing_notification is None:
                template_title = (
                    await session.execute(
                        select(TestTemplate.title).where(
                            TestTemplate.id == attempt.test_template_id
                        )
                    )
                ).scalar_one_or_none()
                variant_name = template_title or f"вариант #{attempt.test_template_id}"
                session.add(
                    Notification(
                        user_id=assignment.assigned_by,
                        kind="attempt_submitted",
                        title="Ученик сдал работу",
                        body=(
                            f"{current_user.username} сдал(а) вариант «{variant_name}». "
                            "Можно проверить работу и оставить комментарий."
                        ),
                        entity_type="attempt",
                        entity_id=str(attempt.id),
                    )
                )

    await session.commit()
    await session.refresh(attempt)

    payload = await _submit_result_payload(
        session,
        attempt,
        tasks,
        list(answers_by_task.values()),
        message="Тест успешно сдан",
    )

    log_event(
        "attempt_submitted",
        "попытка сдана",
        attempt_id=str(attempt.id),
        assignment_id=attempt.assignment_id,
        test_template_id=attempt.test_template_id,
        student_id=str(current_user.id),
        username=current_user.username,
        correct_answers=payload["correct_answers"],
        partial_answers=payload["partial_answers"],
        total_tasks=payload["total_tasks"],
        score=attempt.score,
        max_score=payload["max_score"],
    )

    return payload


@router.put("/{attempt_id}/answers")
async def save_attempt_answers(
    attempt_id: uuid.UUID,
    data: SaveAnswersRequest,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Промежуточное сохранение ответов (черновик) без проверки.

    Нужно для режима «Проверочная»: ответы сохраняются по ходу решения, чтобы
    ученик мог закрыть страницу и продолжить попытку без потери введённого.
    Начисление баллов происходит только при сдаче.

    Если назначение разрешает менять Часть 2 после сдачи
    (``allow_resubmit_part2``), завершённую попытку можно частично переписать:
    принимаются только развёрнутые ответы, их старые проверки удаляются, а ответ
    снова помечается как ``на_проверке`` (ТЗ, раздел 11).
    """
    attempt = await _load_attempt(session, attempt_id, for_share=True)

    if attempt.student_id != current_user.id:
        raise HTTPException(status_code=403, detail="Это чужая попытка")

    resubmit = False
    if attempt.finished_at:
        assignment = None
        if attempt.assignment_id is not None:
            assignment = (
                await session.execute(
                    select(Assignment).where(Assignment.id == attempt.assignment_id)
                )
            ).scalar_one_or_none()
        if assignment is None or not assignment.allow_resubmit_part2:
            raise HTTPException(status_code=400, detail="Эта попытка уже завершена")
        resubmit = True

    if not data.answers:
        return {"saved": 0, "resubmitted": resubmit}

    task_ids = {ans.task_id for ans in data.answers}
    existing_rows = (
        await session.execute(
            select(StudentAnswer).where(
                StudentAnswer.attempt_id == attempt.id,
                StudentAnswer.task_id.in_(task_ids),
            )
        )
    ).scalars().all()
    answers_by_task = {row.task_id: row for row in existing_rows}

    # Оцениваем черновик сразу (чтобы учитель видел результат в аналитике),
    # но запись делаем атомарным upsert: одновременные сохранения одного
    # задания не создают дубли и не требуют блокировать попытку целиком.
    tasks = await _variant_tasks(session, attempt.test_template_id)
    configs = await _submission_configs(session, attempt.id, tasks)
    saved = 0
    for ans in data.answers:
        task = tasks.get(ans.task_id)
        if task is None:
            continue  # Пропускаем чужие/несуществующие задачи
        config = configs.get(ans.task_id) or effective_submission_config(
            task.submission_config
        )
        if resubmit and not _is_manual_review(task, config):
            continue  # После сдачи можно менять только Часть 2 / ручную проверку

        extras_given = bool({"comment", "code", "code_language"} & ans.model_fields_set)
        raw_comment = ans.comment if "comment" in ans.model_fields_set else None
        raw_code = ans.code if "code" in ans.model_fields_set else None
        raw_code_language = ans.code_language if "code_language" in ans.model_fields_set else None
        comment, code, code_language = _clean_extras(
            config, raw_comment, raw_code, raw_code_language
        )

        existing = answers_by_task.get(ans.task_id)
        # payload — часть ответа: очистка поля должна убрать и структуру
        # развёрнутого ответа, иначе при возобновлении вернулся бы старый.
        effective_payload = ans.payload
        if effective_payload is None:
            if not (ans.user_answer or "").strip():
                effective_payload = None
            elif existing is not None:
                effective_payload = existing.payload

        row = await _upsert_answer(
            session,
            _answer_values(
                attempt.id,
                task,
                ans.user_answer,
                effective_payload,
                comment=comment,
                code=code,
                code_language=code_language,
                config=config,
            ),
            preserve_extras=not extras_given,
        )

        if resubmit and _is_manual_review(task, config):
            # Старая проверка устарела: снимаем итог, требуем проверку заново.
            await session.execute(delete(Review).where(Review.student_answer_id == row.id))
        saved += 1

    # Сначала фиксируем ответы и отпускаем FOR SHARE. Только после этого
    # пересчитываем score отдельной короткой транзакцией.
    await session.commit()

    if resubmit:
        attempt.score = await _sync_attempt_score(session, attempt.id)
        await session.commit()

    return {"saved": saved, "resubmitted": resubmit}


@router.post("/{attempt_id}/check")
async def check_task_answer(
    attempt_id: uuid.UUID,
    data: CheckAnswerRequest,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Проверка одного задания в режиме тренажёра.

    Ответ сохраняется в статистику сразу после проверки: учитель видит динамику
    решения учеником заданий (красный → зелёный). Ученик может менять ответ и
    отвечать заново — засчитывается последний вариант.
    """
    attempt = await _load_attempt(session, attempt_id, for_share=True)

    if attempt.student_id != current_user.id:
        raise HTTPException(status_code=403, detail="Это чужая попытка")

    if attempt.finished_at:
        raise HTTPException(status_code=400, detail="Эта попытка уже завершена")

    assignment = None
    if attempt.assignment_id is not None:
        assignment = (
            await session.execute(select(Assignment).where(Assignment.id == attempt.assignment_id))
        ).scalar_one_or_none()

    if assignment is None or assignment.mode != "trainer":
        raise HTTPException(
            status_code=400,
            detail="Проверка по одному заданию доступна только в режиме тренажёра",
        )

    tasks = await _variant_tasks(session, attempt.test_template_id)
    task = tasks.get(data.task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Задание не относится к этому варианту")

    config = (await _submission_configs(session, attempt.id, {task.id: task}))[task.id]
    comment, code, code_language = _clean_extras(
        config, data.comment, data.code, data.code_language
    )
    # Явно переданные каналы перезаписываются (пустая строка очищает);
    # непереданные — сохраняют прежнее значение.
    extras_given = bool({"comment", "code", "code_language"} & data.model_fields_set)

    # Атомарный upsert: два параллельных /check одного задания не создадут
    # дубль. payload не затирается, если в запросе его не передали.
    row = await _upsert_answer(
        session,
        _answer_values(
            attempt.id,
            task,
            data.user_answer,
            data.payload,
            comment=comment,
            code=code,
            code_language=code_language,
            config=config,
        ),
        preserve_payload=True,
        preserve_extras=not extras_given,
    )
    checked_count = (
        await session.execute(
            update(StudentAnswer)
            .where(StudentAnswer.id == row.id)
            .values(check_count=StudentAnswer.check_count + 1)
            .returning(StudentAnswer.check_count)
        )
    ).scalar_one()
    row.check_count = checked_count
    status, points = row.status, row.points
    solution_revealed = bool(
        assignment.show_solution
        and (
            status == "correct"
            or checked_count >= assignment.solution_from_attempt
        )
    )
    # Task.solve_text is deferred; load it explicitly while the async session is active.
    # Accessing this deferred attribute after commit triggers an implicit synchronous load
    # and raises MissingGreenlet with AsyncSession.
    solve_text = None
    if solution_revealed:
        solve_text = await session.scalar(
            select(Task.solve_text).where(Task.id == task.id)
        )
    max_points = _task_max_points(task)

    # Сначала коммитим ответ и отпускаем FOR SHARE, затем коротко пересчитываем
    # score под advisory lock. Иначе параллельные проверки сериализовались бы
    # на строке попытки на всё время запроса.
    await session.commit()
    attempt.score = await _sync_attempt_score(session, attempt.id)
    await session.commit()

    log_event(
        "answer_checked",
        "ответ проверен",
        attempt_id=str(attempt.id),
        task_id=str(task.id),
        task_number=task.number,
        status=status,
        points=points,
        student_id=str(current_user.id),
        score=attempt.score,
    )

    return {
        "task_id": task.id,
        "status": status,
        "is_correct": status == "correct",
        "points": points,
        "max_points": max_points,
        # Проверка сообщает только результат. Эталон доступен в разборе
        # завершённой попытки, если show_answers включён.
        "correct_key": None,
        "attempt_score": attempt.score,
        "solve_text": solve_text,
    }


# ------------------------------------------------------------------ история попыток


class AttemptSummary(BaseModel):
    attempt_id: uuid.UUID
    assignment_id: Optional[int]
    test_template_id: int
    variant_title: Optional[str] = None
    mode: Optional[str] = None
    attempt_number: int = 1
    is_finished: bool
    score: Optional[float] = None
    # Тестовый балл по шкале перевода (ТЗ, раздел 12); None, если шкалы нет.
    test_score: Optional[int] = None
    max_score: Optional[float] = None
    # awaiting_review — есть непроверенная Часть 2; reviewed — ручная проверка завершена.
    review_status: Optional[str] = None
    # Разрешено ли доучивать/переписывать ответы Части 2 после сдачи (ТЗ, 11).
    allow_resubmit_part2: bool = False
    started_at: datetime
    finished_at: Optional[datetime] = None
    checksum: Optional[str] = None


@router.get("/", response_model=List[AttemptSummary])
async def list_my_attempts(
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """История попыток текущего пользователя (новые сверху)."""
    # Закрываем попытки, время на которые уже истекло, чтобы после
    # перезагрузки страницы ученик увидел сданную работу, а не «вечный» черновик.
    await finalize_expired_attempts(session, student_ids=[current_user.id])
    rows = (
        await session.execute(
            select(TestAttempt)
            .where(TestAttempt.student_id == current_user.id)
            .order_by(TestAttempt.started_at.desc())
        )
    ).scalars().all()

    # Название варианта и максимальный балл считаем по шаблонам одним проходом.
    template_ids = {a.test_template_id for a in rows}
    titles: Dict[int, str] = {}
    max_scores: Dict[int, float] = {}
    templates: Dict[int, TestTemplate] = {}
    for template_id in template_ids:
        template = (
            await session.execute(
                select(TestTemplate).where(TestTemplate.id == template_id)
            )
        ).scalar_one_or_none()
        if template is not None:
            titles[template_id] = template.title
            templates[template_id] = template
        max_scores[template_id] = await _template_max_score(session, template_id)

    # Режим прохождения и разрешение дописать Часть 2 берём из назначения.
    assignment_ids = {a.assignment_id for a in rows if a.assignment_id is not None}
    modes: Dict[int, str] = {}
    resubmit: Dict[int, bool] = {}
    if assignment_ids:
        assignments = (
            await session.execute(
                select(Assignment).where(Assignment.id.in_(assignment_ids))
            )
        ).scalars().all()
        modes = {a.id: a.mode for a in assignments}
        resubmit = {a.id: a.allow_resubmit_part2 for a in assignments}

    # Статус ручной проверки Части 2 (ТЗ, раздел 11): вычисляем на лету.
    attempt_ids = [a.id for a in rows]
    pending_attempts = await _attempts_awaiting_review(session, attempt_ids)
    part2_attempts = await _attempts_with_part2_answers(session, attempt_ids)

    test_cache: Dict[tuple, Optional[int]] = {}
    summaries: List[AttemptSummary] = []
    for a in rows:
        test_score = await _test_score_for(
            session, test_cache, templates.get(a.test_template_id), a.score
        )
        summaries.append(
            AttemptSummary(
                attempt_id=a.id,
                assignment_id=a.assignment_id,
                test_template_id=a.test_template_id,
                variant_title=titles.get(a.test_template_id),
                mode=modes.get(a.assignment_id) if a.assignment_id is not None else None,
                attempt_number=a.attempt_number,
                is_finished=a.finished_at is not None,
                score=a.score,
                test_score=test_score,
                max_score=max_scores.get(a.test_template_id),
                review_status=_review_status_for(a, pending_attempts, part2_attempts),
                allow_resubmit_part2=(
                    resubmit.get(a.assignment_id, False) if a.assignment_id is not None else False
                ),
                started_at=a.started_at,
                finished_at=a.finished_at,
                checksum=a.checksum,
            )
        )
    return summaries


class AttemptFile(BaseModel):
    id: uuid.UUID
    name: str
    relative_url: str

    class Config:
        from_attributes = True


class AttemptTaskDetail(BaseModel):
    task_id: uuid.UUID
    order: int
    number: int
    text: str
    key: Optional[str] = None
    user_answer: Optional[str] = None
    is_correct: Optional[bool] = None
    status: Optional[str] = None
    points: Optional[float] = None
    max_points: float = 1
    part: int = 1
    answer_type: str = "text"
    answer_spec: Optional[dict] = None
    stimulus: Optional[dict] = None
    files: List[AttemptFile] = []
    # Структурированный ответ Части 2 (подполя, план).
    payload: Optional[dict] = None
    # Дополнительные каналы сдачи (docs/student-submissions.md).
    comment: Optional[str] = None
    code: Optional[str] = None
    code_language: Optional[str] = None
    attachments: List[AttachmentOut] = []
    submission_config: Optional[dict] = None
    # Результат ручной проверки Части 2 (ТЗ, раздел 10.4): баллы по критериям и
    # журнал замечаний. Ученик получает завершённую проверку; преподаватель —
    # также черновик.
    review: Optional[dict] = None
    # Эталонный ответ рубрики (ТЗ, раздел 10.4): ученику — только при ``show_answers``.
    reference_answer: Optional[str] = None
    # Авторское решение (Task.solve_text): ученику — только когда в назначении
    # включён ``show_solution`` и номер попытки достиг ``solution_from_attempt``.
    solve_text: Optional[str] = None


@router.get("/{attempt_id}")
async def get_attempt_details(
    attempt_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Подробный разбор попытки с правильными ответами.

    Ученик видит только свою и только после сдачи. Учитель — попытки своих учеников
    и участников своих групп; администратор — любую
    (см. ``app.api.access.can_access_student``).
    """
    attempt = (
        await session.execute(select(TestAttempt).where(TestAttempt.id == attempt_id))
    ).scalar_one_or_none()
    if not attempt:
        raise HTTPException(status_code=404, detail="Попытка не найдена")

    # Если время на вариант уже истекло, попытка должна считаться сданной
    # даже при прямом открытии разбора (без предварительного списка попыток).
    # Для уже завершённой попытки повторно ничего не закрываем: страница разбора
    # после сдачи не должна ждать фоновую обработку чужих дедлайнов.
    if attempt.finished_at is None:
        await finalize_expired_attempts(session, student_ids=[attempt.student_id])
        await session.refresh(attempt)

    user_roles = [role.name for role in current_user.roles]
    is_staff = ("teacher" in user_roles) or ("admin" in user_roles)
    is_owner = attempt.student_id == current_user.id

    if not is_owner and not await can_access_student(session, current_user, attempt.student_id):
        raise HTTPException(status_code=403, detail="Это чужая попытка")

    # Учитываем настройку назначения «показывать ли ответы ученику».
    # Учитель/админ всегда видят правильные ответы.
    reveal_answers = True
    # Учитываем настройку «показывать ли результаты ручной проверки Части 2».
    reveal_review = True
    # Авторское решение показывается отдельно от ключа и не раньше указанной
    # попытки. Преподавателю решение доступно всегда.
    reveal_solutions = is_staff
    assignment = None
    if is_owner and not is_staff:
        if attempt.assignment_id is not None:
            assignment = (
                await session.execute(
                    select(Assignment).where(Assignment.id == attempt.assignment_id)
                )
            ).scalar_one_or_none()
            if assignment is not None:
                if not assignment.show_answers:
                    reveal_answers = False
                if not assignment.show_review:
                    reveal_review = False
                reveal_solutions = bool(
                    assignment.show_solution
                    and assignment.mode != "trainer"
                    and attempt.attempt_number >= assignment.solution_from_attempt
                )
        # Незавершённую попытку ученик может открыть для разбора: он видит свои
        # ответы и задания, но не правильные ответы, эталон и отзыв учителя.
        if attempt.finished_at is None:
            reveal_answers = False
            reveal_review = False
            reveal_solutions = False

    # Задачи варианта
    rows = (
        await session.execute(
            select(Task, TestTemplateTask.order)
            .options(selectinload(Task.files), selectinload(Task.stimulus))
            .join(TestTemplateTask, TestTemplateTask.task_id == Task.id)
            .where(TestTemplateTask.test_template_id == attempt.test_template_id)
            .order_by(TestTemplateTask.order)
        )
    ).all()

    # Ответы ученика
    answer_rows = (
        await session.execute(select(StudentAnswer).where(StudentAnswer.attempt_id == attempt.id))
    ).scalars().all()
    answers_by_task = {a.task_id: a for a in answer_rows}
    attachments_by_answer = await _attachments_by_answer(
        session, [a.id for a in answer_rows]
    )
    configs = await _submission_configs(
        session, attempt.id, {task.id: task for task, _ in rows}
    )

    # Проверки Части 2 по ответам (баллы по критериям и журнал замечаний).
    reviews_by_answer = await _load_reviews_by_answer(session, [a.id for a in answer_rows])
    has_awaiting_review = any(a.status == STATUS_AWAITING_REVIEW for a in answer_rows)
    has_part2 = any(
        _is_manual_review(task, configs.get(task.id)) for task, _ in rows
    )
    pending_attempts = {attempt.id} if has_awaiting_review else set()
    part2_attempts = {attempt.id} if has_part2 else set()

    # Эталонные ответы рубрик (ТЗ, раздел 10.4). Нужны только для развёрнутых
    # заданий и только когда ученику разрешено видеть правильные ответы.
    reference_by_task: Dict[uuid.UUID, Optional[str]] = {}
    if reveal_answers:
        extended_ids = [
            task.id
            for task, _ in rows
            if _is_manual_review(task, configs.get(task.id))
        ]
        if extended_ids:
            rubric_rows = (
                await session.execute(
                    select(Rubric.task_id, Rubric.reference_answer).where(
                        Rubric.task_id.in_(extended_ids)
                    )
                )
            ).all()
            reference_by_task = {task_id: reference for task_id, reference in rubric_rows}

    tasks = []
    for task, order in rows:
        ans = answers_by_task.get(task.id)
        review_view = None
        if ans is not None:
            review_row = reviews_by_answer.get(ans.id)
            if review_row is not None:
                # Ученику — только завершённую проверку и лишь когда это разрешено;
                # преподавателю — и черновик, и завершённую.
                if is_staff or (reveal_review and review_row.status == "done"):
                    review_view = _review_view(review_row)
        tasks.append(
            AttemptTaskDetail(
                task_id=task.id,
                order=order,
                number=task.number,
                text=task.text,
                key=task.key if reveal_answers else None,
                user_answer=ans.user_answer if ans else None,
                # Где верно, а где нет — ученик видит всегда (даже если правильные
                # ответы скрыты). Сами правильные ответы — только при reveal_answers.
                is_correct=ans.is_correct if ans else None,
                status=ans.status if ans else None,
                points=ans.points if ans else None,
                max_points=_task_max_points(task),
                part=task.part,
                answer_type=task.answer_type,
                answer_spec=task.answer_spec,
                stimulus=_stimulus_view(task),
                files=[AttemptFile.model_validate(f) for f in task.files],
                payload=ans.payload if ans else None,
                comment=ans.comment if ans else None,
                code=ans.code if ans else None,
                code_language=ans.code_language if ans else None,
                attachments=(
                    attachments_by_answer.get(ans.id, []) if ans is not None else []
                ),
                submission_config=configs.get(task.id),
                review=review_view,
                reference_answer=reference_by_task.get(task.id),
                solve_text=(
                    task.solve_text
                    if reveal_solutions
                    or (
                        is_owner
                        and not is_staff
                        and assignment is not None
                        and assignment.mode == "trainer"
                        and assignment.show_solution
                        and ans is not None
                        and (ans.is_correct or ans.check_count >= assignment.solution_from_attempt)
                    )
                    else None
                ),
            )
        )

    correct_answers = sum(1 for a in answer_rows if a.is_correct)
    partial_answers = sum(1 for a in answer_rows if a.status == "partial")
    max_score = sum(_task_max_points(task) for task, _ in rows)

    return {
        "attempt_id": attempt.id,
        "assignment_id": attempt.assignment_id,
        "test_template_id": attempt.test_template_id,
        "is_finished": attempt.finished_at is not None,
        "score": attempt.score,
        "test_score": await _test_score_for_attempt(session, attempt),
        "correct_answers": correct_answers,
        "partial_answers": partial_answers,
        "total_tasks": len(tasks),
        "max_score": max_score,
        "answers_revealed": reveal_answers,
        "solutions_revealed": reveal_solutions,
        "review_revealed": reveal_review,
        "attempt_number": attempt.attempt_number,
        "solution_from_attempt": assignment.solution_from_attempt if assignment else 1,
        "review_status": _review_status_for(attempt, pending_attempts, part2_attempts),
        "started_at": attempt.started_at,
        "finished_at": attempt.finished_at,
        "checksum": attempt.checksum,
        "registration_blank_number": getattr(attempt, "registration_blank_number", None) if is_staff else None,
        "tasks": tasks,
    }