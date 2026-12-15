"""Общая проверка наличия содержимого в ответе ученика.

Вынесена в отдельный модуль без зависимостей от API и других сервисов,
чтобы аналитика, журнал, отчёты и финализатор использовали одну семантику
без циклических импортов.
"""
import uuid
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import AnswerAttachment, StudentAnswer


def value_has_content(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, dict):
        return any(value_has_content(item) for item in value.values())
    if isinstance(value, (list, tuple, set)):
        return any(value_has_content(item) for item in value)
    return True


def answer_fields_have_content(
    user_answer: Optional[str] = None,
    payload: Optional[dict] = None,
    comment: Optional[str] = None,
    code: Optional[str] = None,
    attachments: int = 0,
) -> bool:
    """Есть ли содержимое в полях ответа (текст, JSON, комментарий, код, файлы)."""
    return (
        bool((user_answer or "").strip())
        or value_has_content(payload)
        or bool((comment or "").strip())
        or bool((code or "").strip())
        or attachments > 0
    )


def answer_has_content(
    answer: Optional[StudentAnswer],
    *,
    has_attachments: bool = False,
) -> bool:
    """Есть ли у ответа фактическое содержимое (не пустой черновик).

    Учитываются текстовый ответ, код, комментарий, непустой payload, вложения,
    а также выставленные баллы/вердикт оценки — оценённый ответ не должен
    маскироваться под «нет ответа».
    """
    if answer is None:
        return False
    if answer_fields_have_content(
        answer.user_answer,
        answer.payload,
        answer.comment,
        answer.code,
        1 if has_attachments else 0,
    ):
        return True
    if (answer.points or 0) > 0:
        return True
    if answer.is_correct:
        return True
    if answer.status in ("correct", "partial"):
        return True
    return False


async def fetch_answer_attachment_flags(
    session: AsyncSession,
    answer_ids: list[uuid.UUID],
) -> set[uuid.UUID]:
    """id ответов, у которых есть вложения (один запрос, без N+1)."""
    if not answer_ids:
        return set()
    rows = await session.execute(
        select(AnswerAttachment.answer_id)
        .where(AnswerAttachment.answer_id.in_(answer_ids))
        .distinct()
    )
    return set(rows.scalars().all())
