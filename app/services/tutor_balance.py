"""Динамический расчёт балансов кабинета репетитора.

Баланс нигде не хранится: каждый вызов считает ``effective_paid - deducted_lessons``
по текущим оплатам и календарным вхождениям занятий. Это позволяет править
оплаты/занятия задним числом без синхронизации счётчиков.

Списание считается по календарю (CalendarEvent/Override) — единый источник истины.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import CalendarEvent, CalendarEventOverride, TutorPayment, TutorSettings
from app.schemas.tutor import (
    DEFAULT_DEDUCTING_STATUSES,
    EXPIRED_POLICIES,
    LESSON_STATUSES,
    TutorBalance,
)
from app.services.calendar_occurrences import iter_occurrences_until, occurrence_start_for


async def get_tutor_settings(
    session: AsyncSession, teacher_id: uuid.UUID, *, create: bool = False
) -> Optional[TutorSettings]:
    """Возвращает настройки преподавателя."""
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


def _effective_lesson_value(event: CalendarEvent, override: CalendarEventOverride | None, field: str):
    if override is not None:
        val = getattr(override, field, None)
        if val is not None:
            return val
    return getattr(event, field, None)


async def _count_deducted_lessons(
    session: AsyncSession,
    teacher_id: uuid.UUID,
    *,
    student_id: Optional[uuid.UUID] = None,
    group_id: Optional[int] = None,
    as_of: datetime,
    deducting_statuses: list[str],
) -> int:
    if not deducting_statuses:
        return 0

    conditions = [
        CalendarEvent.created_by == teacher_id,
        CalendarEvent.event_type == "Занятие",
    ]
    if student_id is not None:
        conditions.append(CalendarEvent.student_id == student_id)
    else:
        conditions.append(CalendarEvent.group_id == group_id)

    # Candidate events: non-recurring before/on as_of, or any recurring series that started <= as_of.
    conditions.append(
        or_(
            CalendarEvent.recurrence_unit.is_(None),
            CalendarEvent.starts_at <= as_of,
        )
    )
    events = (await session.execute(select(CalendarEvent).where(*conditions))).scalars().all()
    if not events:
        return 0

    event_ids = [e.id for e in events]
    overrides = (
        await session.execute(
            select(CalendarEventOverride).where(CalendarEventOverride.event_id.in_(event_ids))
        )
    ).scalars().all()
    overrides_by_event: dict[int, dict[datetime, CalendarEventOverride]] = {}
    for ov in overrides:
        overrides_by_event.setdefault(ov.event_id, {})[ov.occurrence_start] = ov

    deducted = 0
    for event in events:
        event_overrides = overrides_by_event.get(event.id, {})
        for occ_start, _occ_end in iter_occurrences_until(event, as_of):
            if occ_start > as_of:
                continue
            ov = event_overrides.get(occ_start)
            if ov is not None and ov.is_cancelled:
                continue
            lesson_type = _effective_lesson_value(event, ov, "lesson_type")
            lesson_status = _effective_lesson_value(event, ov, "lesson_status")
            if lesson_type != "репетиторское":
                continue
            if lesson_status not in deducting_statuses:
                continue
            deducted += 1
    return deducted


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

    effective_paid = paid if policy == "warning_only" else active_paid
    displayed_paid = active_paid if policy == "ignore_in_balance" else paid

    deducted = await _count_deducted_lessons(
        session,
        teacher_id,
        student_id=student_id,
        group_id=group_id,
        as_of=reference,
        deducting_statuses=deducting_statuses,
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
