"""Кабинет репетитора (MVP): занятия, оплаты, пакеты, ДЗ и балансы.

Все записи принадлежат преподавателю (``teacher_id``). Учитель видит только
свой кабинет; администратор работает по обычным admin-правилам системы. Баланс
не хранится — он считается сервисом :mod:`app.services.tutor_balance` после
любых правок оплат и занятий.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, time, timedelta
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import Response
from sqlalchemy import and_, delete, or_, select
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
    Group,
    MediaAsset,
    TestTemplate,
    TutorAttendance,
    TutorHomework,
    TutorLesson,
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
from app.services.media_service import MediaValidationError, delete_media_file, read_media, store_media
from app.services.tutor_balance import (
    get_group_balance,
    get_student_balance,
    get_tutor_settings,
)

router = APIRouter(prefix="/api/v1/tutor", tags=["Tutor cabinet"])

OVERVIEW_LIMIT = 10


# ---------------------------------------------------------------------------
# Общие хелперы доступа и ответов
# ---------------------------------------------------------------------------

def _not_found(detail: str = "Запись не найдена") -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=detail)


def _forbidden(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)


def _bad_request(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)


def _ensure_owner(resource, current_user: User) -> None:
    """Скрывает чужую запись от учителя; admin видит все записи."""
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
    """Границы фильтра по дате: ``date_to`` включается целиком."""
    start = datetime.combine(date_from, time.min) if date_from else None
    end = datetime.combine(date_to + timedelta(days=1), time.min) if date_to else None
    return start, end


def _payment_valid_until(package: TutorPackage, paid_at: datetime) -> Optional[datetime]:
    """Вычисляет срок оплаты из пакета (наивное UTC, как и все даты БД)."""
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


async def _attendance_out(
    session: AsyncSession, attendance: TutorAttendance
) -> TutorAttendanceResponse:
    response = TutorAttendanceResponse.model_validate(attendance, from_attributes=True)
    if attendance.student_id is not None:
        response.student_username = await session.scalar(
            select(User.username).where(User.id == attendance.student_id)
        )
    return response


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


async def _lesson_out(
    session: AsyncSession,
    lesson: TutorLesson,
    cache: dict,
) -> TutorLessonResponse:
    response = TutorLessonResponse.model_validate(lesson, from_attributes=True)
    response.balance_type = "group" if lesson.group_id is not None else "individual"
    response.student_name, response.group_name = await _resolve_target_names(
        session, student_id=lesson.student_id, group_id=lesson.group_id, cache=cache
    )
    response.balance_remaining = await _balance_remaining(
        session,
        lesson.teacher_id,
        student_id=lesson.student_id,
        group_id=lesson.group_id,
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
    owner = await session.scalar(
        select(TutorPayment.teacher_id).where(condition).limit(1)
    )
    if owner is None:
        lesson_condition = (
            TutorLesson.student_id == student_id
            if student_id is not None
            else TutorLesson.group_id == group_id
        )
        owner = await session.scalar(
            select(TutorLesson.teacher_id).where(lesson_condition).limit(1)
        )
    return owner or current_user.id


def _apply_target_update(
    payload,
    current,
    student_field: str = "student_id",
    group_field: str = "group_id",
) -> tuple[Optional[uuid.UUID], Optional[int]]:
    """Считает итоговую цель после частичного PATCH."""
    fields = payload.model_fields_set
    student_id = getattr(payload, student_field) if student_field in fields else current.student_id
    group_id = getattr(payload, group_field) if group_field in fields else current.group_id
    if (student_id is None) == (group_id is None):
        raise _bad_request("Укажите ровно одну цель: ученика или группу")
    return student_id, group_id


# ---------------------------------------------------------------------------
# Настройки
# ---------------------------------------------------------------------------

@router.get("/settings", response_model=TutorSettingsResponse)
async def get_tutor_settings_endpoint(
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Личные правила преподавателя; при отсутствии записи — значения по умолчанию."""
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
    """Создаёт или обновляет настройки текущего преподавателя."""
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
    # Если дата оплаты изменилась, а срок был подставлен из пакета — сдвигаем его.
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
# Занятия и посещаемость
# ---------------------------------------------------------------------------

async def _create_attendance_for_group(
    session: AsyncSession, lesson: TutorLesson, group_id: int
) -> None:
    """Фиксирует текущий состав группы; прошлая история не переписывается."""
    student_ids = (
        await session.execute(
            select(group_students.c.student_id).where(group_students.c.group_id == group_id)
        )
    ).scalars().all()
    session.add_all(
        TutorAttendance(
            teacher_id=lesson.teacher_id,
            lesson_id=lesson.id,
            student_id=student_id,
            attendance="не отмечен",
        )
        for student_id in student_ids
    )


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

    stmt = select(TutorLesson)
    if not is_admin(current_user):
        stmt = stmt.where(TutorLesson.teacher_id == current_user.id)
    if student_id is not None:
        stmt = stmt.where(TutorLesson.student_id == student_id)
    if group_id is not None:
        stmt = stmt.where(TutorLesson.group_id == group_id)
    if status_filter is not None:
        stmt = stmt.where(TutorLesson.status == status_filter)
    if lesson_type is not None:
        stmt = stmt.where(TutorLesson.lesson_type == lesson_type)
    start, end = _date_bounds(date_from, date_to)
    if start is not None:
        stmt = stmt.where(TutorLesson.starts_at >= start)
    if end is not None:
        stmt = stmt.where(TutorLesson.starts_at < end)
    lessons = (
        await session.execute(stmt.order_by(TutorLesson.starts_at.desc()))
    ).scalars().all()
    cache: dict = {}
    return [await _lesson_out(session, lesson, cache) for lesson in lessons]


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
    lesson = TutorLesson(
        teacher_id=current_user.id,
        student_id=payload.student_id,
        group_id=payload.group_id,
        starts_at=payload.starts_at,
        duration_minutes=payload.duration_minutes,
        lesson_type=payload.lesson_type,
        status=payload.status,
        topic=payload.topic,
        comment=payload.comment,
    )
    session.add(lesson)
    await session.flush()
    if lesson.group_id is not None:
        await _create_attendance_for_group(session, lesson, lesson.group_id)
    await session.commit()
    await session.refresh(lesson)
    return await _lesson_out(session, lesson, {})


@router.patch("/lessons/{lesson_id}", response_model=TutorLessonResponse)
async def update_tutor_lesson(
    lesson_id: uuid.UUID,
    payload: TutorLessonUpdate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    lesson = (
        await session.execute(select(TutorLesson).where(TutorLesson.id == lesson_id))
    ).scalar_one_or_none()
    if lesson is None:
        raise _not_found("Занятие не найдено")
    _ensure_owner(lesson, current_user)

    student_id, group_id = _apply_target_update(payload, lesson)
    await _check_targets(session, current_user, student_id=student_id, group_id=group_id)
    target_changed = student_id != lesson.student_id or group_id != lesson.group_id
    data = payload.model_dump(exclude_unset=True)
    for field in (
        "starts_at", "duration_minutes", "lesson_type", "status", "topic", "comment"
    ):
        if field in data:
            setattr(lesson, field, data[field])
    lesson.student_id = student_id
    lesson.group_id = group_id

    # Явная смена цели пересобирает отметки по актуальному составу. Смена
    # статуса/даты или состава группы исторические отметки не трогает.
    if target_changed:
        await session.execute(
            delete(TutorAttendance).where(TutorAttendance.lesson_id == lesson.id)
        )
        if group_id is not None:
            await _create_attendance_for_group(session, lesson, group_id)

    await session.commit()
    await session.refresh(lesson)
    return await _lesson_out(session, lesson, {})


@router.delete("/lessons/{lesson_id}")
async def delete_tutor_lesson(
    lesson_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    lesson = (
        await session.execute(select(TutorLesson).where(TutorLesson.id == lesson_id))
    ).scalar_one_or_none()
    if lesson is None:
        raise _not_found("Занятие не найдено")
    _ensure_owner(lesson, current_user)
    await session.delete(lesson)
    await session.commit()
    return {"deleted": True, "detail": "Занятие удалено, остаток пересчитан"}


@router.get("/lessons/{lesson_id}/attendance", response_model=list[TutorAttendanceResponse])
async def get_tutor_lesson_attendance(
    lesson_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    lesson = (
        await session.execute(select(TutorLesson).where(TutorLesson.id == lesson_id))
    ).scalar_one_or_none()
    if lesson is None:
        raise _not_found("Занятие не найдено")
    _ensure_owner(lesson, current_user)
    if lesson.group_id is None:
        return []
    rows = (
        await session.execute(
            select(TutorAttendance, User.username)
            .outerjoin(User, User.id == TutorAttendance.student_id)
            .where(TutorAttendance.lesson_id == lesson_id)
            .order_by(User.username)
        )
    ).all()
    return [
        TutorAttendanceResponse.model_validate(
            attendance, from_attributes=True
        ).model_copy(update={"student_username": username})
        for attendance, username in rows
    ]


@router.put("/lessons/{lesson_id}/attendance", response_model=list[TutorAttendanceResponse])
async def update_tutor_lesson_attendance(
    lesson_id: uuid.UUID,
    payload: TutorAttendanceBulkUpdate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    lesson = (
        await session.execute(select(TutorLesson).where(TutorLesson.id == lesson_id))
    ).scalar_one_or_none()
    if lesson is None:
        raise _not_found("Занятие не найдено")
    _ensure_owner(lesson, current_user)
    if lesson.group_id is None:
        raise _bad_request("Посещаемость ведётся для групповых занятий")

    current_members = set(
        (
            await session.execute(
                select(group_students.c.student_id).where(
                    group_students.c.group_id == lesson.group_id
                )
            )
        ).scalars().all()
    )
    existing = {
        row.student_id: row
        for row in (
            await session.execute(
                select(TutorAttendance).where(TutorAttendance.lesson_id == lesson_id)
            )
        ).scalars().all()
    }

    for item in payload.items:
        attendance = existing.get(item.student_id)
        if attendance is None:
            if item.student_id not in current_members:
                raise _bad_request("Ученик не состоит в группе занятия")
            attendance = TutorAttendance(
                teacher_id=lesson.teacher_id,
                lesson_id=lesson.id,
                student_id=item.student_id,
            )
            session.add(attendance)
        attendance.attendance = item.attendance
        attendance.comment = item.comment
    await session.commit()

    rows = (
        await session.execute(
            select(TutorAttendance, User.username)
            .outerjoin(User, User.id == TutorAttendance.student_id)
            .where(TutorAttendance.lesson_id == lesson_id)
            .order_by(User.username)
        )
    ).all()
    return [
        TutorAttendanceResponse.model_validate(
            attendance, from_attributes=True
        ).model_copy(update={"student_username": username})
        for attendance, username in rows
    ]


# ---------------------------------------------------------------------------
# Домашние задания
# ---------------------------------------------------------------------------


async def _resolve_homework_target(
    session: AsyncSession,
    current_user: User,
    *,
    student_id: Optional[uuid.UUID],
    group_id: Optional[int],
    lesson_id: Optional[uuid.UUID],
) -> tuple[Optional[uuid.UUID], Optional[int], Optional[TutorLesson]]:
    """Определяет цель ДЗ. Если указан lesson_id - цель берётся из занятия."""
    if student_id is not None and group_id is not None:
        raise _bad_request("ДЗ может быть привязано только к одной цели")
    lesson = None
    if lesson_id is not None:
        lesson = (
            await session.execute(select(TutorLesson).where(TutorLesson.id == lesson_id))
        ).scalar_one_or_none()
        if lesson is None:
            raise _not_found("Занятие не найдено")
        _ensure_owner(lesson, current_user)
        if student_id is not None:
            if lesson.student_id is None or lesson.student_id != student_id:
                raise _bad_request("Выбранное занятие относится к другому ученику")
        if group_id is not None:
            if lesson.group_id is None or lesson.group_id != group_id:
                raise _bad_request("Выбранное занятие относится к другой группе")
        if lesson.student_id is not None:
            return lesson.student_id, None, lesson
        return None, lesson.group_id, lesson
    if student_id is None and group_id is None:
        raise _bad_request("Нужно указать ученика, группу или занятие")
    await _check_targets(session, current_user, student_id=student_id, group_id=group_id)
    return student_id, group_id, None


async def _load_homework_attachments(
    session: AsyncSession, homework_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[TutorHomeworkAttachmentResponse]]:
    if not homework_ids:
        return {}
    rows = (
        await session.execute(
            select(MediaAsset)
            .where(
                MediaAsset.tutor_homework_id.in_(homework_ids),
                MediaAsset.scope == "tutor_homework",
            )
            .order_by(MediaAsset.created_at.asc())
        )
    ).scalars().all()
    result: dict[uuid.UUID, list[TutorHomeworkAttachmentResponse]] = {hid: [] for hid in homework_ids}
    for asset in rows:
        if asset.tutor_homework_id is None:
            continue
        result.setdefault(asset.tutor_homework_id, []).append(
            TutorHomeworkAttachmentResponse(
                id=asset.id,
                filename=asset.filename,
                content_type=asset.content_type,
                size=asset.size,
                url=f"/api/v1/tutor/homework/{asset.tutor_homework_id}/attachments/{asset.id}",
            )
        )
    return result


async def _homework_out(
    session: AsyncSession,
    homework: TutorHomework,
    attachments_map: dict | None = None,
    cache: dict | None = None,
) -> TutorHomeworkResponse:
    response = TutorHomeworkResponse.model_validate(homework, from_attributes=True)
    if attachments_map is None:
        attachments_map = await _load_homework_attachments(session, [homework.id])
    response.attachments = attachments_map.get(homework.id, [])
    if cache is None:
        cache = {}
    response.student_name, response.group_name = await _resolve_target_names(
        session, student_id=homework.student_id, group_id=homework.group_id, cache=cache
    )
    if homework.lesson_id is not None:
        key = ("lesson_title", str(homework.lesson_id))
        if key not in cache:
            lesson = (
                await session.execute(
                    select(TutorLesson.topic, TutorLesson.starts_at).where(TutorLesson.id == homework.lesson_id)
                )
            ).first()
            if lesson is None:
                cache[key] = None
            else:
                topic, starts_at = lesson
                cache[key] = topic or (starts_at.strftime("%d.%m.%Y %H:%M") if starts_at else None)
        response.lesson_title = cache[key]
    if homework.assignment_id is not None:
        key = ("assignment_title", int(homework.assignment_id))
        if key not in cache:
            row = (
                await session.execute(
                    select(Assignment.id, TestTemplate.title)
                    .select_from(Assignment)
                    .outerjoin(TestTemplate, Assignment.test_template_id == TestTemplate.id)
                    .where(Assignment.id == homework.assignment_id)
                )
            ).first()
            if row is None:
                cache[key] = None
            else:
                assignment_id, variant_title = row
                cache[key] = variant_title or f"Назначение №{assignment_id}"
        response.assignment_title = cache[key]
    return response


async def _homework_out_many(
    session: AsyncSession, items: list[TutorHomework]
) -> list[TutorHomeworkResponse]:
    attachments_map = await _load_homework_attachments(session, [item.id for item in items])
    cache: dict = {}
    return [await _homework_out(session, item, attachments_map, cache) for item in items]


async def _assignment_target_ok(
    session: AsyncSession,
    assignment: Assignment,
    *,
    student_id: Optional[uuid.UUID],
    group_id: Optional[int],
) -> bool:
    """Проверяет, что назначение относится к цели ДЗ."""
    if group_id is not None:
        return assignment.group_id == group_id
    if student_id is not None:
        if assignment.student_id == student_id:
            return True
        if assignment.group_id is not None:
            member = await session.scalar(
                select(group_students.c.student_id).where(
                    group_students.c.group_id == assignment.group_id,
                    group_students.c.student_id == student_id,
                )
            )
            return member is not None
    return False


async def _validate_homework_assignment(
    session: AsyncSession,
    current_user: User,
    *,
    assignment_id: Optional[int],
    student_id: Optional[uuid.UUID],
    group_id: Optional[int],
) -> None:
    if assignment_id is None:
        return
    assignment = (
        await session.execute(select(Assignment).where(Assignment.id == assignment_id))
    ).scalar_one_or_none()
    if assignment is None:
        raise _not_found("Назначение не найдено")
    if not is_admin(current_user) and assignment.assigned_by != current_user.id:
        raise _not_found("Назначение не найдено")
    if not await _assignment_target_ok(
        session, assignment, student_id=student_id, group_id=group_id
    ):
        raise _bad_request("Назначение не относится к выбранной цели")


async def _require_homework(
    session: AsyncSession, current_user: User, homework_id: uuid.UUID
) -> TutorHomework:
    homework = (
        await session.execute(select(TutorHomework).where(TutorHomework.id == homework_id))
    ).scalar_one_or_none()
    if homework is None:
        raise _not_found("ДЗ не найдено")
    _ensure_owner(homework, current_user)
    return homework


@router.get("/assignments", response_model=list[dict])
async def list_tutor_assignment_options(
    student_id: Optional[uuid.UUID] = Query(None),
    group_id: Optional[int] = Query(None),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Список назначений преподавателя для привязки к ДЗ (фильтр по цели)."""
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

    stmt = select(TutorHomework)
    if not is_admin(current_user):
        stmt = stmt.where(TutorHomework.teacher_id == current_user.id)
    if student_id is not None:
        stmt = stmt.where(TutorHomework.student_id == student_id)
    if group_id is not None:
        stmt = stmt.where(TutorHomework.group_id == group_id)
    if status_filter is not None:
        stmt = stmt.where(TutorHomework.status == status_filter)
    start, end = _date_bounds(date_from, date_to)
    if start is not None:
        stmt = stmt.where(TutorHomework.due_at >= start)
    if end is not None:
        stmt = stmt.where(TutorHomework.due_at < end)
    homework = (await session.execute(stmt.order_by(TutorHomework.due_at.desc()))).scalars().all()
    return await _homework_out_many(session, list(homework))


@router.post("/homework", response_model=TutorHomeworkResponse, status_code=status.HTTP_201_CREATED)
async def create_tutor_homework(
    payload: TutorHomeworkCreate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    student_id, group_id, _lesson = await _resolve_homework_target(
        session, current_user,
        student_id=payload.student_id,
        group_id=payload.group_id,
        lesson_id=payload.lesson_id,
    )
    await _validate_homework_assignment(
        session, current_user,
        assignment_id=payload.assignment_id,
        student_id=student_id,
        group_id=group_id,
    )
    homework = TutorHomework(
        teacher_id=current_user.id,
        student_id=student_id,
        group_id=group_id,
        lesson_id=payload.lesson_id,
        text=payload.text,
        assignment_id=payload.assignment_id,
        due_at=payload.due_at,
        status=payload.status,
        comment=payload.comment,
    )
    session.add(homework)
    await session.commit()
    await session.refresh(homework)
    return await _homework_out(session, homework)


@router.patch("/homework/{homework_id}", response_model=TutorHomeworkResponse)
async def update_tutor_homework(
    homework_id: uuid.UUID,
    payload: TutorHomeworkUpdate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    homework = await _require_homework(session, current_user, homework_id)

    data = payload.model_dump(exclude_unset=True)
    lesson_id = data.get("lesson_id", homework.lesson_id)
    student_id = data.get("student_id", homework.student_id)
    group_id = data.get("group_id", homework.group_id)
    resolved_student, resolved_group, _lesson = await _resolve_homework_target(
        session, current_user,
        student_id=student_id, group_id=group_id, lesson_id=lesson_id,
    )

    assignment_id = data.get("assignment_id", homework.assignment_id)
    await _validate_homework_assignment(
        session, current_user,
        assignment_id=assignment_id,
        student_id=resolved_student,
        group_id=resolved_group,
    )

    for field in ("text", "due_at", "status", "comment"):
        if field in data:
            setattr(homework, field, data[field])
    homework.student_id = resolved_student
    homework.group_id = resolved_group
    homework.lesson_id = lesson_id
    homework.assignment_id = assignment_id
    await session.commit()
    await session.refresh(homework)
    return await _homework_out(session, homework)


@router.delete("/homework/{homework_id}")
async def delete_tutor_homework(
    homework_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    homework = await _require_homework(session, current_user, homework_id)
    assets = (
        await session.execute(
            select(MediaAsset).where(
                MediaAsset.tutor_homework_id == homework.id,
                MediaAsset.scope == "tutor_homework",
            )
        )
    ).scalars().all()
    for asset in assets:
        try:
            await delete_media_file(asset)
        except Exception:
            pass
        await session.delete(asset)
    await session.delete(homework)
    await session.commit()
    return {"deleted": True, "detail": "ДЗ удалено"}


@router.get("/homework/{homework_id}/attachments", response_model=list[TutorHomeworkAttachmentResponse])
async def list_tutor_homework_attachments(
    homework_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    await _require_homework(session, current_user, homework_id)
    attachments_map = await _load_homework_attachments(session, [homework_id])
    return attachments_map.get(homework_id, [])


@router.post(
    "/homework/{homework_id}/attachments",
    response_model=TutorHomeworkAttachmentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_tutor_homework_attachment(
    homework_id: uuid.UUID,
    file: UploadFile = File(...),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Загрузка вложения к ДЗ (только кабинет преподавателя)."""
    homework = await _require_homework(session, current_user, homework_id)
    data = await file.read()
    try:
        asset = await store_media(
            filename=file.filename or "file",
            content_type=file.content_type or "application/octet-stream",
            data=data,
            author_id=current_user.id,
            scope="tutor_homework",
        )
    except MediaValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    asset.tutor_homework_id = homework.id
    session.add(asset)
    await session.commit()
    await session.refresh(asset)
    return TutorHomeworkAttachmentResponse(
        id=asset.id,
        filename=asset.filename,
        content_type=asset.content_type,
        size=asset.size,
        url=f"/api/v1/tutor/homework/{homework.id}/attachments/{asset.id}",
    )


@router.get("/homework/{homework_id}/attachments/{media_id}")
async def download_tutor_homework_attachment(
    homework_id: uuid.UUID,
    media_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    await _require_homework(session, current_user, homework_id)
    asset = (
        await session.execute(
            select(MediaAsset).where(
                MediaAsset.id == media_id,
                MediaAsset.tutor_homework_id == homework_id,
                MediaAsset.scope == "tutor_homework",
            )
        )
    ).scalar_one_or_none()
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
    homework_id: uuid.UUID,
    media_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    await _require_homework(session, current_user, homework_id)
    asset = (
        await session.execute(
            select(MediaAsset).where(
                MediaAsset.id == media_id,
                MediaAsset.tutor_homework_id == homework_id,
                MediaAsset.scope == "tutor_homework",
            )
        )
    ).scalar_one_or_none()
    if not asset:
        raise _not_found("Вложение не найдено")
    try:
        await delete_media_file(asset)
    except Exception:
        pass
    await session.delete(asset)
    await session.commit()
    return {"deleted": True}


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


@router.get("/students/{student_id}/overview", response_model=TutorStudentOverviewResponse)
async def get_student_tutor_overview(
    student_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    student = await _require_student(session, current_user, student_id)
    owner = await _owner_teacher_id(session, current_user, student_id=student_id)
    balance = await get_student_balance(session, owner, student_id)
    cache: dict = {("student", student_id): balance.remaining}

    lesson_rows = (
        await session.execute(
            select(TutorLesson)
            .where(TutorLesson.teacher_id == owner, TutorLesson.student_id == student_id)
            .order_by(TutorLesson.starts_at.desc())
            .limit(OVERVIEW_LIMIT)
        )
    ).scalars().all()
    payment_rows = (
        await session.execute(
            select(TutorPayment)
            .where(TutorPayment.teacher_id == owner, TutorPayment.student_id == student_id)
            .order_by(TutorPayment.paid_at.desc())
            .limit(OVERVIEW_LIMIT)
        )
    ).scalars().all()
    homework_rows = (
        await session.execute(
            select(TutorHomework)
            .where(TutorHomework.teacher_id == owner, TutorHomework.student_id == student_id)
            .order_by(TutorHomework.due_at.desc())
            .limit(OVERVIEW_LIMIT)
        )
    ).scalars().all()
    attendance_rows = (
        await session.execute(
            select(TutorAttendance, User.username)
            .join(TutorLesson, TutorLesson.id == TutorAttendance.lesson_id)
            .outerjoin(User, User.id == TutorAttendance.student_id)
            .where(
                TutorLesson.teacher_id == owner,
                or_(
                    TutorLesson.student_id == student_id,
                    TutorAttendance.student_id == student_id,
                ),
            )
            .order_by(TutorLesson.starts_at.desc())
            .limit(OVERVIEW_LIMIT)
        )
    ).all()

    return TutorStudentOverviewResponse(
        student_id=student_id,
        student_username=student.username,
        balance=balance,
        lessons=[await _lesson_out(session, item, cache) for item in lesson_rows],
        payments=[await _payment_out(session, item, cache) for item in payment_rows],
        homework=await _homework_out_many(session, list(homework_rows)),
        attendance=[
            TutorAttendanceResponse.model_validate(
                attendance, from_attributes=True
            ).model_copy(update={"student_username": username})
            for attendance, username in attendance_rows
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
    members = (
        await session.execute(
            select(User)
            .join(group_students, group_students.c.student_id == User.id)
            .where(group_students.c.group_id == group_id)
            .order_by(User.username)
        )
    ).scalars().all()
    balance = await get_group_balance(session, owner, group_id)
    cache: dict = {("group", group_id): balance.remaining}

    lesson_rows = (
        await session.execute(
            select(TutorLesson)
            .where(TutorLesson.teacher_id == owner, TutorLesson.group_id == group_id)
            .order_by(TutorLesson.starts_at.desc())
            .limit(OVERVIEW_LIMIT)
        )
    ).scalars().all()
    payment_rows = (
        await session.execute(
            select(TutorPayment)
            .where(TutorPayment.teacher_id == owner, TutorPayment.group_id == group_id)
            .order_by(TutorPayment.paid_at.desc())
            .limit(OVERVIEW_LIMIT)
        )
    ).scalars().all()
    homework_rows = (
        await session.execute(
            select(TutorHomework)
            .where(TutorHomework.teacher_id == owner, TutorHomework.group_id == group_id)
            .order_by(TutorHomework.due_at.desc())
            .limit(OVERVIEW_LIMIT)
        )
    ).scalars().all()
    attendance_rows = (
        await session.execute(
            select(TutorAttendance, User.username)
            .join(TutorLesson, TutorLesson.id == TutorAttendance.lesson_id)
            .outerjoin(User, User.id == TutorAttendance.student_id)
            .where(TutorLesson.teacher_id == owner, TutorLesson.group_id == group_id)
            .order_by(TutorLesson.starts_at.desc())
            .limit(OVERVIEW_LIMIT)
        )
    ).all()

    return TutorGroupOverviewResponse(
        group_id=group_id,
        group_name=group.name,
        members=[TutorGroupMember(id=item.id, username=item.username) for item in members],
        balance=balance,
        lessons=[await _lesson_out(session, item, cache) for item in lesson_rows],
        payments=[await _payment_out(session, item, cache) for item in payment_rows],
        homework=await _homework_out_many(session, list(homework_rows)),
        attendance=[
            TutorAttendanceResponse.model_validate(
                attendance, from_attributes=True
            ).model_copy(update={"student_username": username})
            for attendance, username in attendance_rows
        ],
    )
