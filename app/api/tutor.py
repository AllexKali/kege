"""Кабинет репетитора: занятия/ДЗ — поверх календаря, оплаты/пакеты/настройки — свои.

Занятия, посещаемость и домашние задания используют единый источник истины
календаря (`calendar_events`/`calendar_event_overrides`/`calendar_lesson_records`/
`calendar_homework`). Финансы (`tutor_payments`/`tutor_packages`/`tutor_settings`)
остаются отдельными сущностями.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, time, timedelta
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import Response
from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.access import (
    can_access_group,
    can_access_student,
    can_access_variant,
    is_admin,
)
from app.api.deps import require_role
from app.core.database import get_db
from app.models.models import (
    Assignment,
    CalendarEvent,
    CalendarEventOverride,
    CalendarHomework,
    CalendarLessonRecord,
    Group,
    MediaAsset,
    TestTemplate,
    TutorPackage,
    TutorPayment,
    User,
    group_students,
)
from app.schemas.tutor import (
    TutorAttendanceBulkUpdate,
    TutorAttendanceResponse,
    TutorBalanceResponse,
    TutorGroupMember,
    TutorGroupOverviewResponse,
    TutorHomeworkAttachmentResponse,
    TutorHomeworkCreate,
    TutorHomeworkResponse,
    TutorHomeworkUpdate,
    TutorLessonCreate,
    TutorLessonResponse,
    TutorLessonUpdate,
    TutorPackageCreate,
    TutorPackageResponse,
    TutorPackageUpdate,
    TutorPaymentCreate,
    TutorPaymentResponse,
    TutorPaymentUpdate,
    TutorSettingsResponse,
    TutorSettingsUpdate,
    TutorStudentOverviewResponse,
    validate_validity,
)
from app.services.calendar_occurrences import iter_occurrences_until, occurrence_index, occurrence_start_for
from app.services.media_service import MediaValidationError, delete_media_file, read_media, store_media
from app.services.tutor_balance import (
    get_group_balance,
    get_student_balance,
    get_tutor_settings,
)

router = APIRouter(prefix="/api/v1/tutor", tags=["Tutor cabinet"])

OVERVIEW_LIMIT = 10
ATTENDANCE_CANONICAL = {"present", "absent", "late", "excused", "sick", "not_marked"}
ATTENDANCE_ALIASES = {
    "был": "present",
    "не был": "absent",
    "предупредил_уважительная_причина": "excused",
    "болеет": "sick",
    "не отмечен": "not_marked",
}


# ---------------------------------------------------------------------------
# Общие хелперы
# ---------------------------------------------------------------------------

def _not_found(detail: str = "Запись не найдена") -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=detail)


def _forbidden(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)


def _bad_request(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)


def _ensure_owner(resource, current_user: User) -> None:
    if not is_admin(current_user) and resource.teacher_id != current_user.id:
        raise _not_found()


async def _require_student(
    session: AsyncSession, current_user: User, student_id: uuid.UUID
) -> User:
    student = (
        await session.execute(
            select(User)
            .options(selectinload(User.roles))
            .where(User.id == student_id)
        )
    ).scalar_one_or_none()
    if student is None or not any(role.name == "student" for role in student.roles):
        raise _not_found("Ученик не найден")
    if not await can_access_student(session, current_user, student_id):
        raise _forbidden("Нет доступа к ученику")
    return student


async def _require_group(
    session: AsyncSession, current_user: User, group_id: int
) -> Group:
    group = (
        await session.execute(select(Group).where(Group.id == group_id))
    ).scalar_one_or_none()
    if group is None:
        raise _not_found("Группа не найдена")
    if not await can_access_group(session, current_user, group_id):
        raise _forbidden("Нет доступа к группе")
    return group


async def _require_package(
    session: AsyncSession,
    current_user: User,
    package_id: uuid.UUID,
    *,
    for_new_payment: bool = False,
) -> TutorPackage:
    package = (
        await session.execute(select(TutorPackage).where(TutorPackage.id == package_id))
    ).scalar_one_or_none()
    if package is None:
        raise _not_found("Пакет не найден")
    _ensure_owner(package, current_user)
    if for_new_payment and not package.is_active:
        raise _bad_request("Неактивный пакет нельзя выбрать для новой оплаты")
    return package


async def _require_variant(
    session: AsyncSession, current_user: User, variant_id: int
) -> TestTemplate:
    variant = (
        await session.execute(select(TestTemplate).where(TestTemplate.id == variant_id))
    ).scalar_one_or_none()
    if variant is None or not await can_access_variant(session, current_user, variant):
        raise _not_found("Вариант не найден")
    return variant


async def _require_assignment(
    session: AsyncSession, current_user: User, assignment_id: int
) -> Assignment:
    assignment = (
        await session.execute(select(Assignment).where(Assignment.id == assignment_id))
    ).scalar_one_or_none()
    if assignment is None:
        raise _not_found("Назначение не найдено")
    if is_admin(current_user) or assignment.assigned_by == current_user.id:
        return assignment
    if assignment.group_id and await can_access_group(session, current_user, assignment.group_id):
        return assignment
    if assignment.student_id and await can_access_student(session, current_user, assignment.student_id):
        return assignment
    raise _not_found("Назначение не найдено")


async def _check_targets(
    session: AsyncSession,
    current_user: User,
    *,
    student_id: Optional[uuid.UUID],
    group_id: Optional[int],
) -> None:
    if (student_id is None) == (group_id is None):
        raise _bad_request("Укажите ровно одну цель: ученика или группу")
    if student_id is not None:
        await _require_student(session, current_user, student_id)
    else:
        await _require_group(session, current_user, group_id)


def _date_bounds(
    date_from: Optional[date], date_to: Optional[date]
) -> tuple[Optional[datetime], Optional[datetime]]:
    start = datetime.combine(date_from, time.min) if date_from else None
    end = datetime.combine(date_to + timedelta(days=1), time.min) if date_to else None
    return start, end


def _payment_valid_until(package: TutorPackage, paid_at: datetime) -> Optional[datetime]:
    if package.validity_type == "unlimited" or not package.validity_value:
        return None
    if package.validity_type == "days":
        return paid_at + timedelta(days=package.validity_value)
    month = paid_at.month - 1 + package.validity_value
    year = paid_at.year + month // 12
    month = month % 12 + 1
    day = min(paid_at.day, [31, 29 if year % 4 == 0 and (year % 100 != 0 or year % 400 == 0) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][month - 1])
    return paid_at.replace(year=year, month=month, day=day)


async def _balance_remaining(
    session: AsyncSession,
    teacher_id: uuid.UUID,
    *,
    student_id: Optional[uuid.UUID],
    group_id: Optional[int],
    cache: dict,
) -> int:
    key = ("student", student_id) if student_id is not None else ("group", group_id)
    if key not in cache:
        balance = (
            await get_student_balance(session, teacher_id, student_id)
            if student_id is not None
            else await get_group_balance(session, teacher_id, group_id)
        )
        cache[key] = balance.remaining
    return cache[key]


def _package_out(package: TutorPackage) -> TutorPackageResponse:
    return TutorPackageResponse.model_validate(package, from_attributes=True)


async def _resolve_target_names(
    session: AsyncSession,
    *,
    student_id: Optional[uuid.UUID],
    group_id: Optional[int],
    cache: dict,
) -> tuple[Optional[str], Optional[str]]:
    student_name = None
    group_name = None
    if student_id is not None:
        key = ("student_name", str(student_id))
        if key not in cache:
            cache[key] = await session.scalar(select(User.username).where(User.id == student_id))
        student_name = cache[key]
    if group_id is not None:
        key = ("group_name", int(group_id))
        if key not in cache:
            cache[key] = await session.scalar(select(Group.name).where(Group.id == group_id))
        group_name = cache[key]
    return student_name, group_name


async def _payment_out(
    session: AsyncSession,
    payment: TutorPayment,
    cache: dict,
) -> TutorPaymentResponse:
    response = TutorPaymentResponse.model_validate(payment, from_attributes=True)
    response.balance_type = "group" if payment.group_id is not None else "individual"
    response.is_expired = (
        payment.valid_until is not None and payment.valid_until < datetime.utcnow()
    )
    response.student_name, response.group_name = await _resolve_target_names(
        session, student_id=payment.student_id, group_id=payment.group_id, cache=cache
    )
    response.balance_remaining = await _balance_remaining(
        session,
        payment.teacher_id,
        student_id=payment.student_id,
        group_id=payment.group_id,
        cache=cache,
    )
    return response


async def _owner_teacher_id(
    session: AsyncSession,
    current_user: User,
    *,
    student_id: Optional[uuid.UUID] = None,
    group_id: Optional[int] = None,
    group: Optional[Group] = None,
) -> uuid.UUID:
    """Чей кабинет показывать admin: владельца записей цели."""
    if not is_admin(current_user):
        return current_user.id
    if group is not None:
        return group.teacher_id
    condition = (
        TutorPayment.student_id == student_id
        if student_id is not None
        else TutorPayment.group_id == group_id
    )
    owner = await session.scalar(select(TutorPayment.teacher_id).where(condition).limit(1))
    if owner is None:
        lesson_condition = (
            CalendarEvent.student_id == student_id
            if student_id is not None
            else CalendarEvent.group_id == group_id
        )
        owner = await session.scalar(
            select(CalendarEvent.created_by).where(
                lesson_condition,
                CalendarEvent.event_type == "Занятие",
            ).limit(1)
        )
    return owner or current_user.id


def _apply_target_update(
    payload,
    current,
    student_field: str = "student_id",
    group_field: str = "group_id",
) -> tuple[Optional[uuid.UUID], Optional[int]]:
    fields = payload.model_fields_set
    student_id = getattr(payload, student_field) if student_field in fields else current.student_id
    group_id = getattr(payload, group_field) if group_field in fields else current.group_id
    if (student_id is None) == (group_id is None):
        raise _bad_request("Укажите ровно одну цель: ученика или группу")
    return student_id, group_id
# ---------------------------------------------------------------------------
# Идентификаторы уроков (calendar-backed)
# ---------------------------------------------------------------------------

def _lesson_id(event_id: int, occurrence_start: datetime) -> str:
    return f"evt_{event_id}_{occurrence_start.isoformat()}"


def _parse_lesson_id(lesson_id: str) -> tuple[int, datetime]:
    if not lesson_id.startswith("evt_"):
        raise _bad_request("Некорректный идентификатор занятия")
    rest = lesson_id[4:]
    try:
        event_part, occ_part = rest.split("_", 1)
        event_id = int(event_part)
        occ = datetime.fromisoformat(occ_part)
    except Exception:
        raise _bad_request("Некорректный идентификатор занятия")
    return event_id, occ


def _effective_event_value(event: CalendarEvent, override: CalendarEventOverride | None, field: str):
    if override is not None:
        val = getattr(override, field, None)
        if val is not None:
            return val
    return getattr(event, field, None)


async def _get_calendar_event_for_teacher(
    session: AsyncSession, current_user: User, event_id: int
) -> CalendarEvent:
    event = (await session.execute(select(CalendarEvent).where(CalendarEvent.id == event_id))).scalar_one_or_none()
    if event is None:
        raise _not_found("Занятие не найдено")
    if not is_admin(current_user) and event.created_by != current_user.id:
        raise _not_found("Занятие не найдено")
    return event


async def _get_override(
    session: AsyncSession, event_id: int, occurrence_start: datetime
) -> CalendarEventOverride | None:
    return (
        await session.execute(
            select(CalendarEventOverride).where(
                CalendarEventOverride.event_id == event_id,
                CalendarEventOverride.occurrence_start == occurrence_start,
            )
        )
    ).scalar_one_or_none()


async def _lesson_out_from_occurrence(
    session: AsyncSession,
    event: CalendarEvent,
    occurrence_start: datetime,
    override: CalendarEventOverride | None,
    cache: dict,
) -> TutorLessonResponse:
    starts_at = override.starts_at if (override and override.starts_at is not None) else occurrence_start
    if override is not None and override.ends_at is not None:
        ends_at = override.ends_at
    elif event.starts_at is not None and event.ends_at is not None:
        ends_at = starts_at + (event.ends_at - event.starts_at)
    else:
        ends_at = None
    duration = _effective_event_value(event, override, "duration_minutes") or event.duration_minutes
    if duration is None and ends_at is not None and starts_at is not None:
        delta = ends_at - starts_at
        duration = max(1, int(delta.total_seconds() // 60))
    if duration is None:
        duration = 60
    lesson_type = _effective_event_value(event, override, "lesson_type")
    lesson_status = _effective_event_value(event, override, "lesson_status")
    # Контейнер ДЗ (не учебное занятие) — не подставляем репетиторские дефолты.
    is_hw_container = (
        event.event_type == "Домашнее задание"
        or (
            event.lesson_type is None
            and event.lesson_status == "проведено"
            and event.title == "Домашнее задание"
        )
    )
    if is_hw_container:
        lesson_type = lesson_type or ""
        lesson_status = lesson_status or ""
    else:
        lesson_type = lesson_type or "индивидуальное"
        lesson_status = lesson_status or "запланировано"
    topic = _effective_event_value(event, override, "title") or event.title
    comment = override.comment if override and override.comment is not None else event.comment
    student_name, group_name = await _resolve_target_names(
        session, student_id=event.student_id, group_id=event.group_id, cache=cache
    )
    balance_remaining = await _balance_remaining(
        session,
        event.created_by,
        student_id=event.student_id,
        group_id=event.group_id,
        cache=cache,
    )
    return TutorLessonResponse(
        id=_lesson_id(event.id, occurrence_start),
        teacher_id=event.created_by,
        student_id=event.student_id,
        student_name=student_name,
        group_id=event.group_id,
        group_name=group_name,
        balance_type="group" if event.group_id is not None else "individual",
        starts_at=starts_at,
        duration_minutes=duration,
        lesson_type=lesson_type,
        status=lesson_status,
        topic=topic,
        comment=comment,
        balance_remaining=balance_remaining,
        created_at=event.created_at,
        updated_at=event.created_at,
        event_id=event.id,
        occurrence_start=occurrence_start,
        recurrence_unit=event.recurrence_unit,
    )



def _homework_container_condition():
    """Контейнерное событие ДЗ, которое не должно показываться как занятие.

    Старые контейнеры (миграция b8c9d0e1f2a3): event_type='Занятие',
    lesson_type IS NULL, lesson_status='проведено', title='Домашнее задание'.
    Новые контейнеры: event_type='Домашнее задание'.
    """
    return or_(
        CalendarEvent.event_type == "Домашнее задание",
        and_(
            CalendarEvent.lesson_type.is_(None),
            CalendarEvent.lesson_status == "проведено",
            CalendarEvent.title == "Домашнее задание",
        ),
    )

def _normalize_attendance(value: str) -> str:
    if value in ATTENDANCE_CANONICAL:
        return value
    mapped = ATTENDANCE_ALIASES.get(value)
    if mapped:
        return mapped
    raise _bad_request("Недопустимый статус посещаемости")

# ---------------------------------------------------------------------------
# Настройки
# ---------------------------------------------------------------------------

@router.get("/settings", response_model=TutorSettingsResponse)
async def get_tutor_settings_endpoint(
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    settings = await get_tutor_settings(session, current_user.id)
    return (
        TutorSettingsResponse.model_validate(settings, from_attributes=True)
        if settings
        else TutorSettingsResponse()
    )


@router.patch("/settings", response_model=TutorSettingsResponse)
async def update_tutor_settings(
    payload: TutorSettingsUpdate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    data = payload.model_dump(exclude_unset=True)
    settings = await get_tutor_settings(session, current_user.id, create=True)
    for field, value in data.items():
        setattr(settings, field, value)
    await session.commit()
    await session.refresh(settings)
    return TutorSettingsResponse.model_validate(settings, from_attributes=True)


# ---------------------------------------------------------------------------
# Пакеты
# ---------------------------------------------------------------------------

@router.get("/packages", response_model=list[TutorPackageResponse])
async def list_tutor_packages(
    include_inactive: bool = Query(True, description="Показывать неактивные пакеты"),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    stmt = select(TutorPackage)
    if not is_admin(current_user):
        stmt = stmt.where(TutorPackage.teacher_id == current_user.id)
    if not include_inactive:
        stmt = stmt.where(TutorPackage.is_active.is_(True))
    packages = (await session.execute(stmt.order_by(TutorPackage.name))).scalars().all()
    return [_package_out(package) for package in packages]


@router.post("/packages", response_model=TutorPackageResponse, status_code=status.HTTP_201_CREATED)
async def create_tutor_package(
    payload: TutorPackageCreate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    package = TutorPackage(teacher_id=current_user.id, **payload.model_dump())
    session.add(package)
    await session.commit()
    await session.refresh(package)
    return _package_out(package)


@router.patch("/packages/{package_id}", response_model=TutorPackageResponse)
async def update_tutor_package(
    package_id: uuid.UUID,
    payload: TutorPackageUpdate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    package = (
        await session.execute(select(TutorPackage).where(TutorPackage.id == package_id))
    ).scalar_one_or_none()
    if package is None:
        raise _not_found("Пакет не найден")
    _ensure_owner(package, current_user)

    data = payload.model_dump(exclude_unset=True)
    try:
        validate_validity(
            data.get("validity_type", package.validity_type),
            data.get("validity_value", package.validity_value),
        )
    except ValueError as exc:
        raise _bad_request(str(exc))
    for field, value in data.items():
        setattr(package, field, value)
    await session.commit()
    await session.refresh(package)
    return _package_out(package)


@router.delete("/packages/{package_id}")
async def delete_tutor_package(
    package_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    package = (
        await session.execute(select(TutorPackage).where(TutorPackage.id == package_id))
    ).scalar_one_or_none()
    if package is None:
        raise _not_found("Пакет не найден")
    _ensure_owner(package, current_user)
    await session.delete(package)
    await session.commit()
    return {"deleted": True, "detail": "Пакет удалён"}


# ---------------------------------------------------------------------------
# Оплаты
# ---------------------------------------------------------------------------

@router.get("/payments", response_model=list[TutorPaymentResponse])
async def list_tutor_payments(
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    student_id: Optional[uuid.UUID] = None,
    group_id: Optional[int] = None,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    if student_id is not None and group_id is not None:
        raise _bad_request("Укажите только одну цель фильтра")
    if student_id is not None:
        await _require_student(session, current_user, student_id)
    if group_id is not None:
        await _require_group(session, current_user, group_id)

    stmt = select(TutorPayment)
    if not is_admin(current_user):
        stmt = stmt.where(TutorPayment.teacher_id == current_user.id)
    if student_id is not None:
        stmt = stmt.where(TutorPayment.student_id == student_id)
    if group_id is not None:
        stmt = stmt.where(TutorPayment.group_id == group_id)
    start, end = _date_bounds(date_from, date_to)
    if start is not None:
        stmt = stmt.where(TutorPayment.paid_at >= start)
    if end is not None:
        stmt = stmt.where(TutorPayment.paid_at < end)
    payments = (
        await session.execute(stmt.order_by(TutorPayment.paid_at.desc()))
    ).scalars().all()
    cache: dict = {}
    return [await _payment_out(session, payment, cache) for payment in payments]


@router.post("/payments", response_model=TutorPaymentResponse, status_code=status.HTTP_201_CREATED)
async def create_tutor_payment(
    payload: TutorPaymentCreate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    await _check_targets(
        session, current_user,
        student_id=payload.student_id, group_id=payload.group_id,
    )
    data = payload.model_dump(exclude_unset=True)
    package = None
    if payload.package_id is not None:
        package = await _require_package(
            session, current_user, payload.package_id, for_new_payment=True
        )
        expected_type = "individual" if payload.student_id is not None else "group"
        if package.balance_type != expected_type:
            raise _bad_request("Тип пакета не соответствует цели оплаты")

    lessons_count = data.get("lessons_count")
    amount = data.get("amount")
    valid_until = data.get("valid_until")
    if package is not None:
        if "lessons_count" not in data:
            lessons_count = package.lessons_count
        if "amount" not in data:
            amount = package.package_price
        if "valid_until" not in data:
            valid_until = _payment_valid_until(package, payload.paid_at)

    payment = TutorPayment(
        teacher_id=current_user.id,
        student_id=payload.student_id,
        group_id=payload.group_id,
        package_id=package.id if package else None,
        package_name=package.name if package else None,
        paid_at=payload.paid_at,
        lessons_count=lessons_count,
        amount=amount,
        valid_until=valid_until,
        comment=payload.comment,
    )
    session.add(payment)
    await session.commit()
    await session.refresh(payment)
    return await _payment_out(session, payment, {})


@router.patch("/payments/{payment_id}", response_model=TutorPaymentResponse)
async def update_tutor_payment(
    payment_id: uuid.UUID,
    payload: TutorPaymentUpdate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    payment = (
        await session.execute(select(TutorPayment).where(TutorPayment.id == payment_id))
    ).scalar_one_or_none()
    if payment is None:
        raise _not_found("Оплата не найдена")
    _ensure_owner(payment, current_user)

    student_id, group_id = _apply_target_update(payload, payment)
    await _check_targets(session, current_user, student_id=student_id, group_id=group_id)
    data = payload.model_dump(exclude_unset=True)
    paid_at = data.get("paid_at", payment.paid_at)

    if "package_id" in data:
        if data["package_id"] is None:
            payment.package_id = None
            payment.package_name = None
        else:
            changing_package = data["package_id"] != payment.package_id
            package = await _require_package(
                session, current_user, data["package_id"], for_new_payment=changing_package
            )
            expected_type = "individual" if student_id is not None else "group"
            if package.balance_type != expected_type:
                raise _bad_request("Тип пакета не соответствует цели оплаты")
            payment.package_id = package.id
            payment.package_name = package.name
            if changing_package:
                if "lessons_count" not in data:
                    payment.lessons_count = package.lessons_count
                if "amount" not in data:
                    payment.amount = package.package_price
                if "valid_until" not in data:
                    payment.valid_until = _payment_valid_until(package, paid_at)

    payment.student_id = student_id
    payment.group_id = group_id
    for field in ("paid_at", "lessons_count", "amount", "valid_until", "comment"):
        if field in data:
            setattr(payment, field, data[field])
    if (
        "paid_at" in data
        and payment.package_id is not None
        and "valid_until" not in data
    ):
        package = await _require_package(session, current_user, payment.package_id)
        payment.valid_until = _payment_valid_until(package, paid_at)

    await session.commit()
    await session.refresh(payment)
    return await _payment_out(session, payment, {})


@router.delete("/payments/{payment_id}")
async def delete_tutor_payment(
    payment_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    payment = (
        await session.execute(select(TutorPayment).where(TutorPayment.id == payment_id))
    ).scalar_one_or_none()
    if payment is None:
        raise _not_found("Оплата не найдена")
    _ensure_owner(payment, current_user)
    await session.delete(payment)
    await session.commit()
    return {"deleted": True, "detail": "Оплата удалена, остаток пересчитан"}

# ---------------------------------------------------------------------------
# Занятия (calendar-backed)
# ---------------------------------------------------------------------------

async def _ensure_group_attendance_records(
    session: AsyncSession,
    *,
    teacher_id: uuid.UUID,
    event: CalendarEvent,
    occurrence_start: datetime,
) -> None:
    if event.group_id is None:
        return
    student_ids = (
        await session.execute(
            select(group_students.c.student_id).where(group_students.c.group_id == event.group_id)
        )
    ).scalars().all()
    existing = {
        sid for (sid,) in (
            await session.execute(
                select(CalendarLessonRecord.student_id).where(
                    CalendarLessonRecord.calendar_event_id == event.id,
                    CalendarLessonRecord.occurrence_start == occurrence_start,
                )
            )
        ).all()
    }
    for student_id in student_ids:
        if student_id in existing:
            continue
        session.add(CalendarLessonRecord(
            calendar_event_id=event.id,
            occurrence_start=occurrence_start,
            student_id=student_id,
            teacher_id=teacher_id,
            attendance="not_marked",
        ))


def _event_matches_filters(
    event: CalendarEvent,
    override: CalendarEventOverride | None,
    *,
    student_id: Optional[uuid.UUID],
    group_id: Optional[int],
    status_filter: Optional[str],
    lesson_type: Optional[str],
) -> bool:
    if student_id is not None and event.student_id != student_id:
        return False
    if group_id is not None and event.group_id != group_id:
        return False
    effective_status = _effective_event_value(event, override, "lesson_status")
    effective_type = _effective_event_value(event, override, "lesson_type")
    if status_filter is not None and effective_status != status_filter:
        return False
    if lesson_type is not None and effective_type != lesson_type:
        return False
    return True


@router.get("/lessons", response_model=list[TutorLessonResponse])
async def list_tutor_lessons(
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    student_id: Optional[uuid.UUID] = None,
    group_id: Optional[int] = None,
    status_filter: Optional[str] = Query(None, alias="status"),
    lesson_type: Optional[str] = None,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    if student_id is not None and group_id is not None:
        raise _bad_request("Укажите только одну цель фильтра")
    if student_id is not None:
        await _require_student(session, current_user, student_id)
    if group_id is not None:
        await _require_group(session, current_user, group_id)

    stmt = select(CalendarEvent).where(
        CalendarEvent.event_type == "Занятие",
        ~_homework_container_condition(),
    )
    if not is_admin(current_user):
        stmt = stmt.where(CalendarEvent.created_by == current_user.id)
    if student_id is not None:
        stmt = stmt.where(CalendarEvent.student_id == student_id)
    if group_id is not None:
        stmt = stmt.where(CalendarEvent.group_id == group_id)
    events = (await session.execute(stmt.order_by(CalendarEvent.starts_at.desc()))).scalars().all()
    if not events:
        return []

    event_ids = [e.id for e in events]
    overrides = (await session.execute(
        select(CalendarEventOverride).where(CalendarEventOverride.event_id.in_(event_ids))
    )).scalars().all()
    overrides_by_event: dict[int, dict[datetime, CalendarEventOverride]] = {}
    for ov in overrides:
        overrides_by_event.setdefault(ov.event_id, {})[ov.occurrence_start] = ov

    start, end = _date_bounds(date_from, date_to)
    # default window for recurring expansion: if no range given, show recent/past+future reasonable window
    range_start = start or datetime(2000, 1, 1)
    range_end = end or datetime(2100, 1, 1)

    cache: dict = {}
    items: list[TutorLessonResponse] = []
    for event in events:
        event_overrides = overrides_by_event.get(event.id, {})
        for occ_start, occ_end in iter_occurrences_until(event, range_end - timedelta(microseconds=1)):
            ov = event_overrides.get(occ_start)
            if ov is not None and ov.is_cancelled:
                continue
            effective_start = (ov.starts_at if ov and ov.starts_at else occ_start)
            if effective_start < range_start or effective_start >= range_end:
                continue
            if not _event_matches_filters(event, ov, student_id=student_id, group_id=group_id, status_filter=status_filter, lesson_type=lesson_type):
                continue
            items.append(await _lesson_out_from_occurrence(session, event, occ_start, ov, cache))
    items.sort(key=lambda x: x.starts_at, reverse=True)
    return items


@router.post("/lessons", response_model=TutorLessonResponse, status_code=status.HTTP_201_CREATED)
async def create_tutor_lesson(
    payload: TutorLessonCreate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    await _check_targets(
        session, current_user,
        student_id=payload.student_id, group_id=payload.group_id,
    )
    starts_at = payload.starts_at
    duration = payload.duration_minutes or 60
    ends_at = starts_at + timedelta(minutes=duration)
    event = CalendarEvent(
        created_by=current_user.id,
        group_id=payload.group_id,
        student_id=payload.student_id,
        title=payload.topic or "Занятие",
        event_type="Занятие",
        starts_at=starts_at,
        ends_at=ends_at,
        comment=payload.comment,
        color="blue",
        lesson_type=payload.lesson_type or "репетиторское",
        lesson_status=payload.status or "запланировано",
        duration_minutes=duration,
    )
    session.add(event)
    await session.flush()
    if event.group_id is not None:
        await _ensure_group_attendance_records(
            session, teacher_id=event.created_by, event=event, occurrence_start=event.starts_at
        )
    await session.commit()
    await session.refresh(event)
    return await _lesson_out_from_occurrence(session, event, event.starts_at, None, {})


@router.patch("/lessons/{lesson_id}", response_model=TutorLessonResponse)
async def update_tutor_lesson(
    lesson_id: str,
    payload: TutorLessonUpdate,
    occurrence_start: Optional[datetime] = Query(None),
    scope: str = Query("occurrence"),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    event_id, occ_start = _parse_lesson_id(lesson_id)
    event = await _get_calendar_event_for_teacher(session, current_user, event_id)
    effective_scope = scope or payload.scope or "occurrence"
    occ_start = occurrence_start or payload.occurrence_start or occ_start
    if occurrence_index(event, occ_start) is None:
        # For non-recurring events the client may hold an old id after starts_at changed.
        if event.recurrence_unit is None:
            occ_start = event.starts_at
        else:
            raise _not_found("Занятие не найдено")

    data = payload.model_dump(exclude_unset=True)
    target_changed = False
    student_id = data.get("student_id", event.student_id)
    group_id = data.get("group_id", event.group_id)
    if "student_id" in data or "group_id" in data:
        if (student_id is None) == (group_id is None):
            raise _bad_request("Укажите ровно одну цель: ученик или группа")
        await _check_targets(session, current_user, student_id=student_id, group_id=group_id)
        target_changed = (student_id != event.student_id or group_id != event.group_id)

    # If recurring and no explicit target/series change requested, write override for one occurrence.
    is_recurring = event.recurrence_unit is not None
    if is_recurring and not target_changed and effective_scope != "series":
        ov = await _get_override(session, event.id, occ_start)
        if ov is None:
            ov = CalendarEventOverride(event_id=event.id, occurrence_start=occ_start)
            session.add(ov)
        if "starts_at" in data and data["starts_at"] is not None:
            ov.starts_at = data["starts_at"]
            # keep end in sync if duration known
            dur = data.get("duration_minutes") or _effective_event_value(event, ov, "duration_minutes") or event.duration_minutes
            if dur:
                ov.ends_at = ov.starts_at + timedelta(minutes=int(dur))
        if "duration_minutes" in data and data["duration_minutes"] is not None:
            ov.duration_minutes = data["duration_minutes"]
            base_start = ov.starts_at or occ_start
            ov.ends_at = base_start + timedelta(minutes=int(data["duration_minutes"]))
        if "lesson_type" in data and data["lesson_type"] is not None:
            ov.lesson_type = data["lesson_type"]
        if "status" in data and data["status"] is not None:
            ov.lesson_status = data["status"]
        if "topic" in data:
            ov.title = data["topic"] or event.title
        if "comment" in data:
            ov.comment = data["comment"]
        await session.commit()
        await session.refresh(event)
        ov = await _get_override(session, event.id, occ_start)
        return await _lesson_out_from_occurrence(session, event, occ_start, ov, {})

    # Non-recurring, scope=series, or explicit target change: update base event
    if "starts_at" in data and data["starts_at"] is not None:
        event.starts_at = data["starts_at"]
    if "duration_minutes" in data and data["duration_minutes"] is not None:
        event.duration_minutes = data["duration_minutes"]
    if "lesson_type" in data and data["lesson_type"] is not None:
        event.lesson_type = data["lesson_type"]
    if "status" in data and data["status"] is not None:
        event.lesson_status = data["status"]
    if "topic" in data:
        event.title = data["topic"] or event.title
    if "comment" in data:
        event.comment = data["comment"]
    if event.duration_minutes:
        event.ends_at = event.starts_at + timedelta(minutes=int(event.duration_minutes))
    if "student_id" in data or "group_id" in data:
        event.student_id = student_id
        event.group_id = group_id

    if target_changed:
        # Rebuild attendance for base occurrence only (simple behavior)
        await session.execute(
            delete(CalendarLessonRecord).where(
                CalendarLessonRecord.calendar_event_id == event.id,
                CalendarLessonRecord.occurrence_start == event.starts_at,
            )
        )
        if event.group_id is not None:
            await _ensure_group_attendance_records(
                session, teacher_id=event.created_by, event=event, occurrence_start=event.starts_at
            )
    await session.commit()
    await session.refresh(event)
    ov = await _get_override(session, event.id, event.starts_at)
    return await _lesson_out_from_occurrence(session, event, event.starts_at, ov, {})


@router.delete("/lessons/{lesson_id}")
async def delete_tutor_lesson(
    lesson_id: str,
    occurrence_start: Optional[datetime] = Query(None),
    scope: str = Query("occurrence"),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    event_id, occ_start = _parse_lesson_id(lesson_id)
    event = await _get_calendar_event_for_teacher(session, current_user, event_id)
    occ_start = occurrence_start or occ_start
    if occurrence_index(event, occ_start) is None:
        # For non-recurring events the client may hold an old id after starts_at changed.
        if event.recurrence_unit is None:
            occ_start = event.starts_at
        else:
            raise _not_found("Занятие не найдено")

    is_recurring = event.recurrence_unit is not None
    if is_recurring and scope != "series":
        ov = await _get_override(session, event.id, occ_start)
        if ov is None:
            ov = CalendarEventOverride(event_id=event.id, occurrence_start=occ_start)
            session.add(ov)
        ov.is_cancelled = True
        await session.commit()
        return {"deleted": True, "detail": "Занятие удалено, остаток пересчитан"}

    homework_ids = (
        await session.execute(
            select(CalendarHomework.id).where(CalendarHomework.event_id == event.id)
        )
    ).scalars().all()
    if homework_ids:
        assets = (
            await session.execute(
                select(MediaAsset).where(
                    MediaAsset.calendar_homework_id.in_(homework_ids),
                    MediaAsset.scope == "calendar_homework",
                )
            )
        ).scalars().all()
        for asset in assets:
            try:
                await delete_media_file(asset)
            except Exception:
                pass
            await session.delete(asset)
    await session.execute(
        delete(CalendarLessonRecord).where(CalendarLessonRecord.calendar_event_id == event.id)
    )
    await session.delete(event)
    await session.commit()
    return {"deleted": True, "detail": "Занятие удалено, остаток пересчитан"}

# ---------------------------------------------------------------------------
# Посещаемость (calendar_lesson_records)
# ---------------------------------------------------------------------------

@router.get("/lessons/{lesson_id}/attendance", response_model=list[TutorAttendanceResponse])
async def get_tutor_lesson_attendance(
    lesson_id: str,
    occurrence_start: Optional[datetime] = Query(None),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    event_id, occ_start = _parse_lesson_id(lesson_id)
    event = await _get_calendar_event_for_teacher(session, current_user, event_id)
    occ_start = occurrence_start or occ_start
    if occurrence_index(event, occ_start) is None:
        # For non-recurring events the client may hold an old id after starts_at changed.
        if event.recurrence_unit is None:
            occ_start = event.starts_at
        else:
            raise _not_found("Занятие не найдено")
    if event.group_id is None:
        return []

    # Lazy creation: only on first open (no records yet) create for current members.
    existing_count = await session.scalar(
        select(func.count(CalendarLessonRecord.id)).where(
            CalendarLessonRecord.calendar_event_id == event.id,
            CalendarLessonRecord.occurrence_start == occ_start,
        )
    )
    if not existing_count:
        await _ensure_group_attendance_records(
            session, teacher_id=event.created_by, event=event, occurrence_start=occ_start
        )
        await session.commit()

    rows = (
        await session.execute(
            select(CalendarLessonRecord, User.username)
            .outerjoin(User, User.id == CalendarLessonRecord.student_id)
            .where(
                CalendarLessonRecord.calendar_event_id == event.id,
                CalendarLessonRecord.occurrence_start == occ_start,
            )
            .order_by(User.username)
        )
    ).all()
    return [
        TutorAttendanceResponse(
            id=record.id,
            teacher_id=record.teacher_id,
            lesson_id=_lesson_id(event.id, occ_start),
            student_id=record.student_id,
            student_username=username,
            attendance=record.attendance,
            comment=record.comment,
            created_at=record.created_at,
            updated_at=record.updated_at,
        )
        for record, username in rows
    ]


@router.put("/lessons/{lesson_id}/attendance", response_model=list[TutorAttendanceResponse])
async def update_tutor_lesson_attendance(
    lesson_id: str,
    payload: TutorAttendanceBulkUpdate,
    occurrence_start: Optional[datetime] = Query(None),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    event_id, occ_start = _parse_lesson_id(lesson_id)
    event = await _get_calendar_event_for_teacher(session, current_user, event_id)
    occ_start = occurrence_start or occ_start
    if occurrence_index(event, occ_start) is None:
        # For non-recurring events the client may hold an old id after starts_at changed.
        if event.recurrence_unit is None:
            occ_start = event.starts_at
        else:
            raise _not_found("Занятие не найдено")
    if event.group_id is None:
        raise _bad_request("Посещаемость ведётся для групповых занятий")

    current_members = set(
        (
            await session.execute(
                select(group_students.c.student_id).where(
                    group_students.c.group_id == event.group_id
                )
            )
        ).scalars().all()
    )
    existing = {
        row.student_id: row
        for row in (
            await session.execute(
                select(CalendarLessonRecord).where(
                    CalendarLessonRecord.calendar_event_id == event.id,
                    CalendarLessonRecord.occurrence_start == occ_start,
                )
            )
        ).scalars().all()
    }

    for item in payload.items:
        attendance = existing.get(item.student_id)
        if attendance is None:
            if item.student_id not in current_members:
                raise _bad_request("Ученик не состоит в группе занятия")
            attendance = CalendarLessonRecord(
                calendar_event_id=event.id,
                occurrence_start=occ_start,
                student_id=item.student_id,
                teacher_id=event.created_by,
                attendance="not_marked",
            )
            session.add(attendance)
            existing[item.student_id] = attendance
        attendance.attendance = _normalize_attendance(item.attendance)
        attendance.comment = item.comment
    await session.commit()

    rows = (
        await session.execute(
            select(CalendarLessonRecord, User.username)
            .outerjoin(User, User.id == CalendarLessonRecord.student_id)
            .where(
                CalendarLessonRecord.calendar_event_id == event.id,
                CalendarLessonRecord.occurrence_start == occ_start,
            )
            .order_by(User.username)
        )
    ).all()
    return [
        TutorAttendanceResponse(
            id=record.id,
            teacher_id=record.teacher_id,
            lesson_id=_lesson_id(event.id, occ_start),
            student_id=record.student_id,
            student_username=username,
            attendance=record.attendance,
            comment=record.comment,
            created_at=record.created_at,
            updated_at=record.updated_at,
        )
        for record, username in rows
    ]

# ---------------------------------------------------------------------------
# Балансы
# ---------------------------------------------------------------------------

@router.get("/balances/students/{student_id}", response_model=TutorBalanceResponse)
async def get_student_tutor_balance(
    student_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    await _require_student(session, current_user, student_id)
    owner = await _owner_teacher_id(session, current_user, student_id=student_id)
    return await get_student_balance(session, owner, student_id)


@router.get("/balances/groups/{group_id}", response_model=TutorBalanceResponse)
async def get_group_tutor_balance(
    group_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    await _require_group(session, current_user, group_id)
    owner = await _owner_teacher_id(session, current_user, group_id=group_id)
    return await get_group_balance(session, owner, group_id)


# ---------------------------------------------------------------------------
# Домашние задания (calendar_homework, calendar-backed)
# ---------------------------------------------------------------------------

async def _get_calendar_homework(
    session: AsyncSession, current_user: User, homework_id: int
) -> CalendarHomework:
    hw = (await session.execute(select(CalendarHomework).where(CalendarHomework.id == homework_id))).scalar_one_or_none()
    if hw is None:
        raise _not_found("ДЗ не найдено")
    event = await session.get(CalendarEvent, hw.event_id)
    if event is None:
        raise _not_found("ДЗ не найдено")
    if not is_admin(current_user) and event.created_by != current_user.id:
        raise _not_found("ДЗ не найдено")
    return hw


async def _load_calendar_hw_attachments(session: AsyncSession, homework_ids: list[int]) -> dict[int, list[TutorHomeworkAttachmentResponse]]:
    if not homework_ids:
        return {}
    rows = (await session.execute(
        select(MediaAsset).where(
            MediaAsset.calendar_homework_id.in_(homework_ids),
            MediaAsset.scope == "calendar_homework",
        ).order_by(MediaAsset.created_at.asc())
    )).scalars().all()
    result: dict[int, list[TutorHomeworkAttachmentResponse]] = {hid: [] for hid in homework_ids}
    for asset in rows:
        if asset.calendar_homework_id is None:
            continue
        result.setdefault(asset.calendar_homework_id, []).append(TutorHomeworkAttachmentResponse(
            id=asset.id,
            filename=asset.filename,
            content_type=asset.content_type,
            size=asset.size,
            url=f"/api/v1/tutor/homework/{asset.calendar_homework_id}/attachments/{asset.id}",
        ))
    return result


async def _homework_out(session: AsyncSession, hw: CalendarHomework, cache: dict | None = None, attachments_map: dict | None = None) -> TutorHomeworkResponse:
    if cache is None:
        cache = {}
    event = await session.get(CalendarEvent, hw.event_id)
    student_id = event.student_id if event else None
    group_id = event.group_id if event else None
    student_name, group_name = await _resolve_target_names(session, student_id=student_id, group_id=group_id, cache=cache)
    if attachments_map is None:
        attachments_map = await _load_calendar_hw_attachments(session, [hw.id])
    lesson_id = _lesson_id(event.id, hw.occurrence_start) if event else None
    lesson_title = event.title if event else None
    assignment_title = None
    if hw.assignment_id is not None:
        cache_key = ("assignment_title", hw.assignment_id)
        if cache_key not in cache:
            cache[cache_key] = await session.scalar(
                select(TestTemplate.title)
                .join(Assignment, Assignment.test_template_id == TestTemplate.id)
                .where(Assignment.id == hw.assignment_id)
            )
        assignment_title = cache[cache_key]
    return TutorHomeworkResponse(
        id=hw.id,
        teacher_id=event.created_by if event else (hw.teacher_id or uuid.UUID(int=0)),
        student_id=student_id,
        student_name=student_name,
        group_id=group_id,
        group_name=group_name,
        lesson_id=lesson_id,
        lesson_title=lesson_title,
        text=hw.text or hw.title or "",
        assignment_id=hw.assignment_id,
        assignment_title=assignment_title,
        due_at=hw.due_at or hw.occurrence_start,
        status=hw.status or "задано",
        comment=hw.comment,
        attachments=attachments_map.get(hw.id, []),
        created_at=hw.created_at,
        updated_at=hw.created_at,
    )


async def _homework_out_many(session: AsyncSession, items: list[CalendarHomework]) -> list[TutorHomeworkResponse]:
    attachments_map = await _load_calendar_hw_attachments(session, [item.id for item in items])
    cache: dict = {}
    return [await _homework_out(session, item, cache, attachments_map) for item in items]


async def _resolve_homework_event(
    session: AsyncSession,
    current_user: User,
    *,
    student_id: Optional[uuid.UUID],
    group_id: Optional[int],
    lesson_id: Optional[str],
) -> tuple[CalendarEvent, datetime]:
    if lesson_id:
        event_id, occ_start = _parse_lesson_id(lesson_id)
        event = await _get_calendar_event_for_teacher(session, current_user, event_id)
        if occurrence_index(event, occ_start) is None:
            raise _not_found("Занятие не найдено")
        if student_id is not None and event.student_id != student_id:
            raise _bad_request("Выбранное занятие относится к другому ученику")
        if group_id is not None and event.group_id != group_id:
            raise _bad_request("Выбранное занятие относится к другой группе")
        return event, occ_start
    if (student_id is None) == (group_id is None):
        raise _bad_request("Нужно указать ученика, группу или занятие")
    await _check_targets(session, current_user, student_id=student_id, group_id=group_id)
    # container event
    occ = datetime.utcnow()
    event = CalendarEvent(
        created_by=current_user.id,
        student_id=student_id,
        group_id=group_id,
        title="Домашнее задание",
        event_type="Домашнее задание",
        starts_at=occ,
        ends_at=occ,
        color="blue",
        lesson_type=None,
        lesson_status=None,
    )
    session.add(event)
    await session.flush()
    return event, occ


@router.get("/homework", response_model=list[TutorHomeworkResponse])
async def list_tutor_homework(
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    student_id: Optional[uuid.UUID] = None,
    group_id: Optional[int] = None,
    status_filter: Optional[str] = Query(None, alias="status"),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    if student_id is not None and group_id is not None:
        raise _bad_request("Нужно указать только одну цель фильтра")
    if student_id is not None:
        await _require_student(session, current_user, student_id)
    if group_id is not None:
        await _require_group(session, current_user, group_id)

    stmt = select(CalendarHomework).join(CalendarEvent, CalendarEvent.id == CalendarHomework.event_id)
    if not is_admin(current_user):
        stmt = stmt.where(CalendarEvent.created_by == current_user.id)
    if student_id is not None:
        stmt = stmt.where(CalendarEvent.student_id == student_id)
    if group_id is not None:
        stmt = stmt.where(CalendarEvent.group_id == group_id)
    if status_filter is not None:
        stmt = stmt.where(CalendarHomework.status == status_filter)
    start, end = _date_bounds(date_from, date_to)
    if start is not None:
        stmt = stmt.where(CalendarHomework.due_at >= start)
    if end is not None:
        stmt = stmt.where(CalendarHomework.due_at < end)
    homework = (await session.execute(stmt.order_by(CalendarHomework.created_at.desc()))).scalars().all()
    return await _homework_out_many(session, list(homework))



async def _validate_homework_assignment(
    session: AsyncSession,
    current_user: User,
    assignment_id: int,
    *,
    student_id: Optional[uuid.UUID],
    group_id: Optional[int],
) -> Assignment:
    assignment = await _require_assignment(session, current_user, assignment_id)
    if group_id is not None:
        if assignment.group_id != group_id:
            raise _bad_request("Назначение не относится к выбранной группе")
    if student_id is not None:
        if assignment.student_id == student_id:
            return assignment
        if assignment.group_id is not None:
            in_group = await session.scalar(
                select(group_students.c.student_id).where(
                    group_students.c.group_id == assignment.group_id,
                    group_students.c.student_id == student_id,
                )
            )
            if in_group is not None:
                return assignment
        raise _bad_request("Назначение не относится к выбранному ученику")
    return assignment

@router.post("/homework", response_model=TutorHomeworkResponse, status_code=status.HTTP_201_CREATED)
async def create_tutor_homework(
    payload: TutorHomeworkCreate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    event, occ_start = await _resolve_homework_event(
        session, current_user,
        student_id=payload.student_id, group_id=payload.group_id, lesson_id=payload.lesson_id,
    )
    if payload.assignment_id is not None:
        await _validate_homework_assignment(
            session, current_user, payload.assignment_id,
            student_id=event.student_id, group_id=event.group_id,
        )
    hw = CalendarHomework(
        event_id=event.id,
        occurrence_start=occ_start,
        assignment_id=payload.assignment_id,
        variant_id=None,
        title=(payload.text[:200] if payload.text else None),
        text=payload.text,
        comment=payload.comment,
        due_at=payload.due_at or occ_start,
        status=payload.status or "задано",
        sort_order=0,
        teacher_id=current_user.id,
    )
    session.add(hw)
    await session.commit()
    await session.refresh(hw)
    return await _homework_out(session, hw)



@router.patch("/homework/{homework_id}", response_model=TutorHomeworkResponse)
async def update_tutor_homework(
    homework_id: int,
    payload: TutorHomeworkUpdate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    hw = await _get_calendar_homework(session, current_user, homework_id)
    data = payload.model_dump(exclude_unset=True)

    target_event = None
    target_occ_start = None
    target_fields = {"student_id", "group_id", "lesson_id"}
    if target_fields.intersection(data.keys()):
        # Resolve new target/lesson. For unspecified fields, keep current event target.
        current_event = await session.get(CalendarEvent, hw.event_id)
        lesson_id_explicit = "lesson_id" in data
        lesson_id = (data.get("lesson_id") or None) if lesson_id_explicit else None

        # If lesson_id is explicitly set, it defines the target.
        # If lesson_id is explicitly cleared or not provided but student/group changed,
        # resolve by student/group.
        if lesson_id:
            student_id = None
            group_id = None
        else:
            student_id = data.get("student_id") if "student_id" in data else (current_event.student_id if current_event else None)
            group_id = data.get("group_id") if "group_id" in data else (current_event.group_id if current_event else None)
            # If one side was explicitly changed, clear the other to avoid invalid combo.
            if "student_id" in data and "group_id" not in data:
                group_id = None
            if "group_id" in data and "student_id" not in data:
                student_id = None
            # If only lesson_id was cleared but no student/group provided, keep current target.
            if student_id is None and group_id is None and not lesson_id_explicit:
                lesson_id = _lesson_id(current_event.id, hw.occurrence_start) if current_event else None
            elif student_id is None and group_id is None:
                raise _bad_request("Укажите ученика, группу или занятие")

        target_event, target_occ_start = await _resolve_homework_event(
            session, current_user,
            student_id=student_id,
            group_id=group_id,
            lesson_id=lesson_id,
        )
        hw.event_id = target_event.id
        hw.occurrence_start = target_occ_start
        if not hw.due_at:
            hw.due_at = target_occ_start

    if "assignment_id" in data:
        if data["assignment_id"] is not None:
            event = target_event or await session.get(CalendarEvent, hw.event_id)
            await _validate_homework_assignment(
                session, current_user, data["assignment_id"],
                student_id=event.student_id if event else None,
                group_id=event.group_id if event else None,
            )
        hw.assignment_id = data["assignment_id"]

    if "text" in data and data["text"] is not None:
        hw.text = data["text"]
        hw.title = data["text"][:200]
    if "comment" in data:
        hw.comment = data["comment"]
    if "status" in data and data["status"] is not None:
        hw.status = data["status"]
    if "due_at" in data:
        hw.due_at = data["due_at"]

    await session.commit()
    await session.refresh(hw)
    return await _homework_out(session, hw)



@router.delete("/homework/{homework_id}")
async def delete_tutor_homework(
    homework_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    hw = await _get_calendar_homework(session, current_user, homework_id)
    assets = (await session.execute(
        select(MediaAsset).where(
            MediaAsset.calendar_homework_id == hw.id,
            MediaAsset.scope == "calendar_homework",
        )
    )).scalars().all()
    for asset in assets:
        try:
            await delete_media_file(asset)
        except Exception:
            pass
        await session.delete(asset)
    await session.delete(hw)
    await session.commit()
    return {"deleted": True, "detail": "ДЗ удалено"}


@router.get("/homework/{homework_id}/attachments", response_model=list[TutorHomeworkAttachmentResponse])
async def list_tutor_homework_attachments(
    homework_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    await _get_calendar_homework(session, current_user, homework_id)
    return (await _load_calendar_hw_attachments(session, [homework_id])).get(homework_id, [])


@router.post("/homework/{homework_id}/attachments", response_model=TutorHomeworkAttachmentResponse, status_code=status.HTTP_201_CREATED)
async def upload_tutor_homework_attachment(
    homework_id: int,
    file: UploadFile = File(...),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    hw = await _get_calendar_homework(session, current_user, homework_id)
    data = await file.read()
    try:
        asset = await store_media(
            filename=file.filename or "file",
            content_type=file.content_type or "application/octet-stream",
            data=data,
            author_id=current_user.id,
            scope="calendar_homework",
        )
    except MediaValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    asset.calendar_homework_id = hw.id
    session.add(asset)
    await session.commit()
    await session.refresh(asset)
    return TutorHomeworkAttachmentResponse(
        id=asset.id,
        filename=asset.filename,
        content_type=asset.content_type,
        size=asset.size,
        url=f"/api/v1/tutor/homework/{hw.id}/attachments/{asset.id}",
    )


@router.get("/homework/{homework_id}/attachments/{media_id}")
async def download_tutor_homework_attachment(
    homework_id: int,
    media_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    await _get_calendar_homework(session, current_user, homework_id)
    asset = (await session.execute(
        select(MediaAsset).where(
            MediaAsset.id == media_id,
            MediaAsset.calendar_homework_id == homework_id,
            MediaAsset.scope == "calendar_homework",
        )
    )).scalar_one_or_none()
    if not asset:
        raise _not_found("Вложение не найдено")
    try:
        content = await read_media(asset)
    except FileNotFoundError:
        raise _not_found("Файл не найден")
    return Response(
        content=content,
        media_type=asset.content_type or "application/octet-stream",
        headers={
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f"inline; filename*=UTF-8''{quote(asset.filename or 'file')}",
        },
    )


@router.delete("/homework/{homework_id}/attachments/{media_id}")
async def delete_tutor_homework_attachment(
    homework_id: int,
    media_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    await _get_calendar_homework(session, current_user, homework_id)
    asset = (await session.execute(
        select(MediaAsset).where(
            MediaAsset.id == media_id,
            MediaAsset.calendar_homework_id == homework_id,
            MediaAsset.scope == "calendar_homework",
        )
    )).scalar_one_or_none()
    if not asset:
        raise _not_found("Вложение не найдено")
    try:
        await delete_media_file(asset)
    except Exception:
        pass
    await session.delete(asset)
    await session.commit()
    return {"deleted": True}

@router.get("/students/{student_id}/overview", response_model=TutorStudentOverviewResponse)
async def get_student_tutor_overview(
    student_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    student = await _require_student(session, current_user, student_id)
    owner = await _owner_teacher_id(session, current_user, student_id=student_id)
    balance = await get_student_balance(session, owner, student_id)

    # recent lessons (non-expanded simple: last N events/occurrences by starts_at desc)
    events = (await session.execute(
        select(CalendarEvent).where(
            CalendarEvent.created_by == owner,
            CalendarEvent.student_id == student_id,
            CalendarEvent.event_type == "Занятие",
            ~_homework_container_condition(),
        ).order_by(CalendarEvent.starts_at.desc()).limit(OVERVIEW_LIMIT)
    )).scalars().all()
    cache: dict = {("student", student_id): balance.remaining}
    lessons = [await _lesson_out_from_occurrence(session, e, e.starts_at, None, cache) for e in events]

    payment_rows = (await session.execute(
        select(TutorPayment).where(
            TutorPayment.teacher_id == owner, TutorPayment.student_id == student_id
        ).order_by(TutorPayment.paid_at.desc()).limit(OVERVIEW_LIMIT)
    )).scalars().all()

    hw_rows = (await session.execute(
        select(CalendarHomework)
        .join(CalendarEvent, CalendarEvent.id == CalendarHomework.event_id)
        .where(CalendarEvent.created_by == owner, CalendarEvent.student_id == student_id)
        .order_by(CalendarHomework.created_at.desc()).limit(OVERVIEW_LIMIT)
    )).scalars().all()

    att_rows = (await session.execute(
        select(CalendarLessonRecord, User.username, CalendarEvent)
        .join(CalendarEvent, CalendarEvent.id == CalendarLessonRecord.calendar_event_id)
        .outerjoin(User, User.id == CalendarLessonRecord.student_id)
        .where(CalendarLessonRecord.teacher_id == owner, CalendarLessonRecord.student_id == student_id)
        .order_by(CalendarLessonRecord.occurrence_start.desc()).limit(OVERVIEW_LIMIT)
    )).all()

    return TutorStudentOverviewResponse(
        student_id=student_id,
        student_username=student.username,
        balance=balance,
        lessons=lessons,
        payments=[await _payment_out(session, item, cache) for item in payment_rows],
        homework=await _homework_out_many(session, list(hw_rows)),
        attendance=[
            TutorAttendanceResponse(
                id=record.id,
                teacher_id=record.teacher_id,
                lesson_id=_lesson_id(event.id, record.occurrence_start),
                student_id=record.student_id,
                student_username=username,
                attendance=record.attendance,
                comment=record.comment,
                created_at=record.created_at,
                updated_at=record.updated_at,
            )
            for record, username, event in att_rows
        ],
    )


@router.get("/groups/{group_id}/overview", response_model=TutorGroupOverviewResponse)
async def get_group_tutor_overview(
    group_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    group = await _require_group(session, current_user, group_id)
    owner = await _owner_teacher_id(session, current_user, group_id=group_id, group=group)
    balance = await get_group_balance(session, owner, group_id)
    cache: dict = {("group", group_id): balance.remaining}

    member_rows = (await session.execute(
        select(User.id, User.username)
        .join(group_students, group_students.c.student_id == User.id)
        .where(group_students.c.group_id == group_id)
        .order_by(User.username)
    )).all()

    events = (await session.execute(
        select(CalendarEvent).where(
            CalendarEvent.created_by == owner,
            CalendarEvent.group_id == group_id,
            CalendarEvent.event_type == "Занятие",
            ~_homework_container_condition(),
        ).order_by(CalendarEvent.starts_at.desc()).limit(OVERVIEW_LIMIT)
    )).scalars().all()
    lessons = [await _lesson_out_from_occurrence(session, e, e.starts_at, None, cache) for e in events]

    payment_rows = (await session.execute(
        select(TutorPayment).where(
            TutorPayment.teacher_id == owner, TutorPayment.group_id == group_id
        ).order_by(TutorPayment.paid_at.desc()).limit(OVERVIEW_LIMIT)
    )).scalars().all()

    hw_rows = (await session.execute(
        select(CalendarHomework)
        .join(CalendarEvent, CalendarEvent.id == CalendarHomework.event_id)
        .where(CalendarEvent.created_by == owner, CalendarEvent.group_id == group_id)
        .order_by(CalendarHomework.created_at.desc()).limit(OVERVIEW_LIMIT)
    )).scalars().all()

    att_rows = (await session.execute(
        select(CalendarLessonRecord, User.username, CalendarEvent)
        .join(CalendarEvent, CalendarEvent.id == CalendarLessonRecord.calendar_event_id)
        .outerjoin(User, User.id == CalendarLessonRecord.student_id)
        .where(CalendarEvent.created_by == owner, CalendarEvent.group_id == group_id)
        .order_by(CalendarLessonRecord.occurrence_start.desc()).limit(OVERVIEW_LIMIT)
    )).all()

    return TutorGroupOverviewResponse(
        group_id=group_id,
        group_name=group.name,
        members=[TutorGroupMember(id=uid, username=name) for uid, name in member_rows],
        balance=balance,
        lessons=lessons,
        payments=[await _payment_out(session, item, cache) for item in payment_rows],
        homework=await _homework_out_many(session, list(hw_rows)),
        attendance=[
            TutorAttendanceResponse(
                id=record.id,
                teacher_id=record.teacher_id,
                lesson_id=_lesson_id(event.id, record.occurrence_start),
                student_id=record.student_id,
                student_username=username,
                attendance=record.attendance,
                comment=record.comment,
                created_at=record.created_at,
                updated_at=record.updated_at,
            )
            for record, username, event in att_rows
        ],
    )


@router.get("/assignments", response_model=list[dict])
async def list_tutor_assignment_options(
    student_id: Optional[uuid.UUID] = Query(None),
    group_id: Optional[int] = Query(None),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    if (student_id is None) == (group_id is None):
        raise _bad_request("Нужно указать ровно одну цель: ученика или группу")

    if student_id is not None:
        await _require_student(session, current_user, student_id)
        group_ids = (
            await session.execute(
                select(group_students.c.group_id).where(group_students.c.student_id == student_id)
            )
        ).scalars().all()
        conditions = [Assignment.student_id == student_id]
        if group_ids:
            conditions.append(Assignment.group_id.in_(group_ids))
        target_filter = or_(*conditions)
    else:
        await _require_group(session, current_user, group_id)
        target_filter = Assignment.group_id == group_id

    stmt = (
        select(Assignment, TestTemplate.title)
        .join(TestTemplate, TestTemplate.id == Assignment.test_template_id)
        .where(target_filter)
    )
    if not is_admin(current_user):
        stmt = stmt.where(Assignment.assigned_by == current_user.id)
    stmt = stmt.order_by(Assignment.created_at.desc()).limit(200)

    rows = (await session.execute(stmt)).all()
    return [
        {
            "id": assignment.id,
            "variant_id": assignment.test_template_id,
            "test_template_id": assignment.test_template_id,
            "variant_title": title,
            "title": title,
            "mode": assignment.mode,
            "deadline": assignment.deadline,
            "group_id": assignment.group_id,
            "student_id": str(assignment.student_id) if assignment.student_id else None,
        }
        for assignment, title in rows
    ]
