"""Динамический расчёт балансов кабинета репетитора.

Баланс нигде не хранится и не обновляется триггерами: каждый вызов считает
 ``effective_paid - deducted_lessons`` по текущим оплатам и занятиям. Это
 позволяет править оплаты/занятия задним числом без синхронизации счётчиков.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import TutorLesson, TutorPayment, TutorSettings
from app.schemas.tutor import (
    DEFAULT_DEDUCTING_STATUSES,
    EXPIRED_POLICIES,
    LESSON_STATUSES,
    TutorBalance,
)


async def get_tutor_settings(
    session: AsyncSession, teacher_id: uuid.UUID, *, create: bool = False
) -> Optional[TutorSettings]:
    """Возвращает настройки преподавателя.

    При ``create=True`` создаёт строку с значениями по умолчанию (используется
    PATCH-эндпоинтом). Обычный расчёт баланса работает и без строки: тогда
    применяются те же значения по умолчанию.
    """
    settings = (
        await session.execute(
            select(TutorSettings).where(TutorSettings.teacher_id == teacher_id)
        )
    ).scalar_one_or_none()
    if settings is None and create:
        settings = TutorSettings(
            teacher_id=teacher_id,
            expired_payment_policy="warning_only",
            deducting_statuses=list(DEFAULT_DEDUCTING_STATUSES),
        )
        session.add(settings)
        await session.flush()
    return settings


def _policy_and_statuses(settings: Optional[TutorSettings]) -> tuple[str, list[str]]:
    policy = settings.expired_payment_policy if settings else "warning_only"
    if policy not in EXPIRED_POLICIES:
        policy = "warning_only"
    statuses = settings.deducting_statuses if settings else DEFAULT_DEDUCTING_STATUSES
    return policy, [status for status in (statuses or []) if status in LESSON_STATUSES]


async def _balance(
    session: AsyncSession,
    teacher_id: uuid.UUID,
    *,
    student_id: Optional[uuid.UUID] = None,
    group_id: Optional[int] = None,
    as_of: Optional[datetime] = None,
) -> TutorBalance:
    """Общая часть расчёта для индивидуального и группового баланса."""
    reference = as_of or datetime.utcnow()
    policy, deducting_statuses = _policy_and_statuses(
        await get_tutor_settings(session, teacher_id)
    )

    target = (
        (TutorPayment.student_id == student_id)
        if student_id is not None
        else (TutorPayment.group_id == group_id)
    )
    payment_filters = [
        TutorPayment.teacher_id == teacher_id,
        target,
        TutorPayment.paid_at <= reference,
    ]
    not_expired = or_(
        TutorPayment.valid_until.is_(None),
        TutorPayment.valid_until >= reference,
    )
    paid, active_paid = (
        await session.execute(
            select(
                func.coalesce(func.sum(TutorPayment.lessons_count), 0),
                func.coalesce(
                    func.sum(
                        case((not_expired, TutorPayment.lessons_count), else_=0)
                    ),
                    0,
                ),
            ).where(*payment_filters)
        )
    ).one()
    paid = int(paid or 0)
    active_paid = int(active_paid or 0)
    expired_paid = paid - active_paid

    # warning_only оставляет истёкшие оплаты доступными для списания; остальные
    # режимы исключают их из доступных занятий. block_deduction при этом
    # продолжает показывать их в «Оплачено», а ignore_in_balance — нет.
    effective_paid = paid if policy == "warning_only" else active_paid
    displayed_paid = active_paid if policy == "ignore_in_balance" else paid

    lesson_target = (
        (TutorLesson.student_id == student_id)
        if student_id is not None
        else (TutorLesson.group_id == group_id)
    )
    deducted = 0
    if deducting_statuses:
        deducted = int(
            (
                await session.execute(
                    select(func.count(TutorLesson.id)).where(
                        TutorLesson.teacher_id == teacher_id,
                        lesson_target,
                        TutorLesson.lesson_type == "репетиторское",
                        TutorLesson.status.in_(deducting_statuses),
                        TutorLesson.starts_at <= reference,
                    )
                )
            ).scalar_one()
            or 0
        )

    remaining = effective_paid - deducted
    return TutorBalance(
        paid=displayed_paid,
        effective_paid=effective_paid,
        deducted=deducted,
        remaining=remaining,
        debt=max(0, -remaining),
        expired_paid=expired_paid,
    )


async def get_student_balance(
    session: AsyncSession,
    teacher_id: uuid.UUID,
    student_id: uuid.UUID,
    *,
    as_of: Optional[datetime] = None,
) -> TutorBalance:
    """Индивидуальный баланс ученика ``student_id`` преподавателя ``teacher_id``."""
    return await _balance(
        session, teacher_id, student_id=student_id, as_of=as_of
    )


async def get_group_balance(
    session: AsyncSession,
    teacher_id: uuid.UUID,
    group_id: int,
    *,
    as_of: Optional[datetime] = None,
) -> TutorBalance:
    """Групповой баланс группы ``group_id`` преподавателя ``teacher_id``."""
    return await _balance(session, teacher_id, group_id=group_id, as_of=as_of)
