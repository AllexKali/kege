"""API кабинета репетитора: ученик, прогресс, уроки, ДЗ и отчёт родителю.

MVP-фаза 1. Данные читаются из существующих ``users``, ``calendar_events``,
``assignments`` и новых таблиц кабинета. Публичный отчёт — единственный
эндпоинт без JWT: доступ выдаётся одноразово показанным токеном, в БД лежит
только его SHA-256.
"""
from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.access import can_access_student, is_admin
from app.api.calendar import _event_occurrences, _occurrence_index
from app.api.deps import get_current_user, require_role
from app.core.business_log import log_event
from app.core.database import get_db
from app.models.models import (
    CalendarEvent,
    CalendarEventOverride,
    Group,
    LessonRecord,
    ReportShareLink,
    Role,
    StudentGoal,
    StudentPackage,
    StudentPlanItem,
    StudentProfile,
    StudentProgressEntry,
    StudentTask,
    Subject,
    User,
    group_students,
    user_roles,
)
from app.schemas.tutor_cabinet import (
    CabinetProfile,
    CabinetResponse,
    GoalCreate,
    GoalResponse,
    GoalUpdate,
    LessonRecordUpdate,
    LessonResponse,
    PackageCreate,
    PackageResponse,
    PackageUpdate,
    PlanItemCreate,
    PlanItemResponse,
    PlanItemUpdate,
    ProgressCreate,
    ProgressPoint,
    ProgressResponse,
    ProgressSeries,
    PublicGoal,
    PublicReport,
    PublicReportHomework,
    PublicReportLesson,
    PublicReportLessons,
    PublicReportStudent,
    ReportShareLinkCreate,
    ReportShareLinkCreated,
    ReportShareLinkResponse,
    StudentCabinetResponse,
    StudentTaskCreate,
    StudentTaskResponse,
    StudentTaskSubmit,
    StudentTaskUpdate,
    StudentResource,
    TeacherCabinetProfile,
    TutorOverview,
    TutorOverviewStudent,
    TutorProfileUpdate,
)

router = APIRouter(prefix="/api/v1", tags=["Tutor cabinet"])

_DEFAULT_SECTIONS = ("progress", "goals", "lessons", "homework")
_ALLOWED_SECTIONS = set(_DEFAULT_SECTIONS)


def _now() -> datetime:
    return datetime.utcnow()


def _clean(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    value = value.strip()
    return value or None


def _month_start(value: date) -> date:
    if value.day != 1:
        raise HTTPException(status_code=400, detail="Месяц маршрута должен быть первым числом месяца")
    return value


async def _load_student(
    session: AsyncSession, student_id: uuid.UUID, current_user: User
) -> User:
    target = (
        await session.execute(
            select(User).options(selectinload(User.roles)).where(User.id == student_id)
        )
    ).scalar_one_or_none()
    if target is None or not any(role.name == "student" for role in target.roles):
        raise HTTPException(status_code=404, detail="Ученик не найден")
    if not await can_access_student(session, current_user, student_id):
        raise HTTPException(status_code=403, detail="Нет доступа к этому ученику")
    return target


async def _load_profile(
    session: AsyncSession, student_id: uuid.UUID
) -> Optional[StudentProfile]:
    return (
        await session.execute(
            select(StudentProfile)
            .options(selectinload(StudentProfile.source))
            .where(StudentProfile.student_id == student_id)
        )
    ).scalar_one_or_none()


def _profile_response(
    student: User, profile: Optional[StudentProfile], *, teacher: bool
) -> TeacherCabinetProfile | CabinetProfile:
    resources = []
    if profile and profile.resources:
        for item in profile.resources:
            if not isinstance(item, dict):
                continue
            try:
                resources.append(StudentResource.model_validate(item))
            except Exception:
                continue
    base = CabinetProfile(
        id=student.id,
        display_name=(profile.display_name if profile else None) or student.username,
        username=student.username,
        subject_code=profile.subject_code if profile else None,
        subject_name=profile.subject.name if profile and profile.subject else None,
        status=(profile.status if profile else None) or "active",
        start_level=profile.start_level if profile else None,
        lesson_format=profile.lesson_format if profile else None,
        parent_name=profile.parent_name if profile else None,
        parent_phone=profile.parent_phone if profile else None,
        parent_summary=profile.parent_summary if profile else None,
        meeting_url=profile.meeting_url if profile else None,
        board_url=profile.board_url if profile else None,
        resources=resources,
        started_at=profile.started_at if profile else None,
    )
    if not teacher:
        return base
    return TeacherCabinetProfile(
        **base.model_dump(),
        teacher_note=profile.teacher_note if profile else None,
    )


def _goal_response(goal: StudentGoal) -> GoalResponse:
    return GoalResponse.model_validate(goal)


def _plan_response(item: StudentPlanItem) -> PlanItemResponse:
    return PlanItemResponse(
        id=item.id,
        student_id=item.student_id,
        month=item.month,
        title=item.title,
        description=item.description,
        goal_id=item.goal_id,
        goal_title=item.goal.title if item.goal else None,
        status=item.status,
        order=item.order,
        created_at=item.created_at,
        updated_at=item.updated_at,
    )


def _task_response(task: StudentTask) -> StudentTaskResponse:
    return StudentTaskResponse.model_validate(task)


def _student_task_response(task: StudentTask) -> StudentTaskResponse:
    """Задание глазами ученика: комментарий преподавателя только после проверки."""
    data = _task_response(task)
    if task.status != "reviewed":
        data.feedback = None
    return data


async def _package_usage(
    session: AsyncSession, student_id: uuid.UUID, package_ids: list[int]
) -> dict[int, int]:
    if not package_ids:
        return {}
    rows = (
        await session.execute(
            select(LessonRecord.package_id, func.count(LessonRecord.id))
            .join(CalendarEvent, CalendarEvent.id == LessonRecord.event_id)
            .where(
                CalendarEvent.student_id == student_id,
                LessonRecord.paid_status == "included",
                LessonRecord.package_id.in_(package_ids),
            )
            .group_by(LessonRecord.package_id)
        )
    ).all()
    return {package_id: int(count) for package_id, count in rows if package_id is not None}


def _package_response(package: StudentPackage, used: int) -> PackageResponse:
    return PackageResponse(
        id=package.id,
        student_id=package.student_id,
        title=package.title,
        lessons_total=package.lessons_total,
        lessons_used=used,
        lessons_remaining=max(0, package.lessons_total - used),
        amount=package.amount,
        paid_at=package.paid_at,
        starts_on=package.starts_on,
        ends_on=package.ends_on,
        status=package.status,
        note=package.note,
        created_at=package.created_at,
        updated_at=package.updated_at,
    )


def _progress_series(entries: list[StudentProgressEntry]) -> list[ProgressSeries]:
    by_metric: dict[str, list[StudentProgressEntry]] = {}
    for entry in entries:
        by_metric.setdefault(entry.metric_key, []).append(entry)
    result: list[ProgressSeries] = []
    for metric_key, values in by_metric.items():
        values.sort(key=lambda item: (item.measured_at, item.id))
        latest = values[-1]
        previous = values[-2] if len(values) > 1 else None
        result.append(
            ProgressSeries(
                metric_key=metric_key,
                label=latest.label,
                unit=latest.unit,
                direction=latest.direction,
                target_value=latest.target_value,
                latest=ProgressPoint(value=latest.value, measured_at=latest.measured_at),
                previous=(
                    ProgressPoint(value=previous.value, measured_at=previous.measured_at)
                    if previous
                    else None
                ),
            )
        )
    result.sort(
        key=lambda item: item.latest.measured_at if item.latest else date.min,
        reverse=True,
    )
    return result


async def _progress_entries(
    session: AsyncSession, student_id: uuid.UUID
) -> list[StudentProgressEntry]:
    return list(
        (
            await session.execute(
                select(StudentProgressEntry)
                .where(StudentProgressEntry.student_id == student_id)
                .order_by(StudentProgressEntry.measured_at, StudentProgressEntry.id)
            )
        ).scalars().all()
    )


async def _student_lessons(
    session: AsyncSession,
    student_id: uuid.UUID,
    start: datetime,
    end: datetime,
    *,
    include_teacher_note: bool,
) -> list[LessonResponse]:
    if end <= start:
        raise HTTPException(status_code=400, detail="Конец диапазона должен быть позже начала")
    if (end - start).days > 370:
        raise HTTPException(status_code=400, detail="Диапазон уроков слишком большой")

    events = list(
        (
            await session.execute(
                select(CalendarEvent)
                .where(
                    CalendarEvent.student_id == student_id,
                    CalendarEvent.starts_at < end,
                    or_(
                        CalendarEvent.recurrence_unit.is_not(None),
                        CalendarEvent.ends_at.is_(None),
                        CalendarEvent.ends_at >= start,
                    ),
                )
                .order_by(CalendarEvent.starts_at)
            )
        ).scalars().all()
    )
    if not events:
        return []

    event_ids = [event.id for event in events]
    overrides_by_event: dict[int, dict[datetime, CalendarEventOverride]] = {}
    for override in (
        await session.execute(
            select(CalendarEventOverride).where(CalendarEventOverride.event_id.in_(event_ids))
        )
    ).scalars().all():
        overrides_by_event.setdefault(override.event_id, {})[override.occurrence_start] = override

    records = {
        (record.event_id, record.occurrence_start): record
        for record in (
            await session.execute(
                select(LessonRecord).where(LessonRecord.event_id.in_(event_ids))
            )
        ).scalars().all()
    }

    result: list[LessonResponse] = []
    for event in events:
        overrides = overrides_by_event.get(event.id, {})
        for occurrence_start, occurrence_end in _event_occurrences(event, start, end):
            override = overrides.get(occurrence_start)
            if override and override.is_cancelled:
                continue
            display_start = override.starts_at if override and override.starts_at else occurrence_start
            display_end = override.ends_at if override else occurrence_end
            if display_end is not None:
                if display_start >= end or display_end < start:
                    continue
            elif not (start <= display_start < end):
                continue
            record = records.get((event.id, occurrence_start))
            result.append(
                LessonResponse(
                    id=record.id if record else None,
                    event_id=event.id,
                    occurrence_start=occurrence_start,
                    title=override.title if override and override.title else event.title,
                    starts_at=display_start,
                    ends_at=display_end,
                    meeting_url=(
                        override.meeting_url if override and override.meeting_url else event.meeting_url
                    ),
                    topic=record.topic if record else None,
                    status=record.status if record else "planned",
                    paid_status=record.paid_status if record else "unpaid",
                    package_id=record.package_id if record else None,
                    price=record.price if record else None,
                    paid_at=record.paid_at if record else None,
                    homework_text=record.homework_text if record else None,
                    mastery=record.mastery if record else None,
                    teacher_note=(
                        record.teacher_note if record and include_teacher_note else None
                    ),
                )
            )
    result.sort(key=lambda item: item.starts_at)
    return result


async def _unpaid_lessons(
    session: AsyncSession, student_id: uuid.UUID, *, include_teacher_note: bool
) -> list[LessonResponse]:
    rows = (
        await session.execute(
            select(LessonRecord, CalendarEvent)
            .join(CalendarEvent, CalendarEvent.id == LessonRecord.event_id)
            .where(
                CalendarEvent.student_id == student_id,
                LessonRecord.paid_status == "unpaid",
                LessonRecord.occurrence_start < _now(),
            )
            .order_by(LessonRecord.occurrence_start)
        )
    ).all()
    result = []
    for record, event in rows:
        result.append(
            LessonResponse(
                id=record.id,
                event_id=event.id,
                occurrence_start=record.occurrence_start,
                title=event.title,
                starts_at=record.occurrence_start,
                ends_at=event.ends_at,
                meeting_url=event.meeting_url,
                topic=record.topic,
                status=record.status,
                paid_status=record.paid_status,
                package_id=record.package_id,
                price=record.price if include_teacher_note else None,
                paid_at=record.paid_at if include_teacher_note else None,
                homework_text=record.homework_text,
                mastery=record.mastery,
                teacher_note=record.teacher_note if include_teacher_note else None,
            )
        )
    return result


async def _goals(session: AsyncSession, student_id: uuid.UUID) -> list[StudentGoal]:
    return list(
        (
            await session.execute(
                select(StudentGoal)
                .where(StudentGoal.student_id == student_id)
                .order_by(StudentGoal.order, StudentGoal.created_at)
            )
        ).scalars().all()
    )


async def _plan_items(session: AsyncSession, student_id: uuid.UUID) -> list[StudentPlanItem]:
    return list(
        (
            await session.execute(
                select(StudentPlanItem)
                .options(selectinload(StudentPlanItem.goal))
                .where(StudentPlanItem.student_id == student_id)
                .order_by(StudentPlanItem.month, StudentPlanItem.order, StudentPlanItem.created_at)
            )
        ).scalars().all()
    )


async def _packages(session: AsyncSession, student_id: uuid.UUID) -> list[PackageResponse]:
    packages = list(
        (
            await session.execute(
                select(StudentPackage)
                .where(StudentPackage.student_id == student_id)
                .order_by(StudentPackage.created_at.desc())
            )
        ).scalars().all()
    )
    usage = await _package_usage(session, student_id, [package.id for package in packages])
    return [_package_response(package, usage.get(package.id, 0)) for package in packages]


async def _tasks(session: AsyncSession, student_id: uuid.UUID) -> list[StudentTask]:
    return list(
        (
            await session.execute(
                select(StudentTask)
                .where(StudentTask.student_id == student_id)
                .order_by(StudentTask.created_at.desc())
            )
        ).scalars().all()
    )


async def _report_links(session: AsyncSession, student_id: uuid.UUID) -> list[ReportShareLink]:
    return list(
        (
            await session.execute(
                select(ReportShareLink)
                .where(ReportShareLink.student_id == student_id)
                .order_by(ReportShareLink.created_at.desc())
            )
        ).scalars().all()
    )


# --------------------------------------------------------------------- обзор


@router.get("/tutor/overview", response_model=TutorOverview)
async def tutor_overview(
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    student_ids_stmt = select(User.id).join(user_roles, user_roles.c.user_id == User.id).join(
        Role, Role.id == user_roles.c.role_id
    ).where(Role.name == "student")
    if not is_admin(current_user):
        group_ids = select(group_students.c.student_id).join(
            Group, Group.id == group_students.c.group_id
        ).where(Group.teacher_id == current_user.id)
        student_ids_stmt = student_ids_stmt.where(
            or_(User.created_by_id == current_user.id, User.id.in_(group_ids))
        )
    student_ids = list((await session.execute(student_ids_stmt)).scalars().all())
    students: list[TutorOverviewStudent] = []
    today = _now().date()
    today_lessons = 0
    unpaid_total = 0
    overdue_total = 0
    without_progress = 0

    for student_id in student_ids:
        student = (
            await session.execute(
                select(User).options(selectinload(User.roles)).where(User.id == student_id)
            )
        ).scalar_one_or_none()
        if student is None:
            continue
        profile = await _load_profile(session, student_id)
        upcoming = await _student_lessons(
            session, student_id, _now() - timedelta(days=1), _now() + timedelta(days=90),
            include_teacher_note=False,
        )
        future = [lesson for lesson in upcoming if lesson.starts_at >= _now()]
        next_lesson = future[0] if future else None
        today_lessons += sum(1 for lesson in upcoming if lesson.starts_at.date() == today)
        unpaid = await _unpaid_lessons(session, student_id, include_teacher_note=False)
        overdue = await session.scalar(
            select(func.count(StudentTask.id)).where(
                StudentTask.student_id == student_id,
                StudentTask.status == "assigned",
                StudentTask.due_at.is_not(None),
                StudentTask.due_at < _now(),
            )
        ) or 0
        last_progress = await session.scalar(
            select(func.max(StudentProgressEntry.measured_at)).where(
                StudentProgressEntry.student_id == student_id
            )
        )
        days_without = (today - last_progress).days if last_progress else None
        if days_without is None or days_without > 30:
            without_progress += 1
        unpaid_total += len(unpaid)
        overdue_total += int(overdue)
        students.append(
            TutorOverviewStudent(
                id=student.id,
                display_name=(profile.display_name if profile else None) or student.username,
                username=student.username,
                subject_name=profile.subject.name if profile and profile.subject else None,
                status=(profile.status if profile else None) or "active",
                next_lesson_at=next_lesson.starts_at if next_lesson else None,
                unpaid_lessons=len(unpaid),
                overdue_tasks=int(overdue),
                days_without_progress=days_without,
            )
        )
    students.sort(key=lambda item: (item.next_lesson_at is None, item.next_lesson_at or datetime.max))
    return TutorOverview(
        students=students,
        today_lessons=today_lessons,
        unpaid_lessons=unpaid_total,
        overdue_tasks=overdue_total,
        students_without_progress=without_progress,
    )


# --------------------------------------------------------------------- кабинет


@router.get("/students/{student_id}/cabinet", response_model=CabinetResponse)
async def get_student_cabinet(
    student_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    student = await _load_student(session, student_id, current_user)
    profile = await _load_profile(session, student.id)
    progress = _progress_series(await _progress_entries(session, student.id))
    lessons = await _student_lessons(
        session, student.id, _now() - timedelta(days=1), _now() + timedelta(days=90),
        include_teacher_note=True,
    )
    next_lessons = [lesson for lesson in lessons if lesson.starts_at >= _now()][:10]
    return CabinetResponse(
        student=_profile_response(student, profile, teacher=True),
        goals=[_goal_response(goal) for goal in await _goals(session, student.id)],
        progress=progress,
        plan=[_plan_response(item) for item in await _plan_items(session, student.id)],
        next_lessons=next_lessons,
        unpaid_lessons=await _unpaid_lessons(session, student.id, include_teacher_note=True),
        packages=await _packages(session, student.id),
        tasks=[_task_response(task) for task in await _tasks(session, student.id)],
        report_links=[
            ReportShareLinkResponse.model_validate(link)
            for link in await _report_links(session, student.id)
        ],
    )


@router.patch("/students/{student_id}/cabinet/profile", response_model=TeacherCabinetProfile)
async def update_cabinet_profile(
    student_id: uuid.UUID,
    data: TutorProfileUpdate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    student = await _load_student(session, student_id, current_user)
    if data.subject_code is not None:
        subject = await session.get(Subject, data.subject_code)
        if subject is None:
            raise HTTPException(status_code=400, detail="Предмет не найден")
    profile = await _load_profile(session, student.id)
    if profile is None:
        profile = StudentProfile(student_id=student.id)
        session.add(profile)

    updates = data.model_dump(exclude_unset=True)
    for field in (
        "display_name", "subject_code", "status", "start_level", "lesson_format",
        "parent_name", "parent_phone", "parent_summary", "meeting_url", "board_url",
        "teacher_note", "started_at",
    ):
        if field in updates:
            value = updates[field]
            if isinstance(value, str):
                value = _clean(value)
            setattr(profile, field, value)
    if "resources" in updates:
        profile.resources = [
            item.model_dump() if isinstance(item, StudentResource) else item
            for item in (data.resources or [])
        ]
    await session.commit()
    await session.refresh(profile)
    log_event(
        "tutor_cabinet_profile_updated",
        "Обновлён профиль кабинета ученика",
        username=current_user.username,
        student_username=student.username,
    )
    profile = await _load_profile(session, student.id)
    return _profile_response(student, profile, teacher=True)


# --------------------------------------------------------------------- цели


@router.get("/students/{student_id}/goals", response_model=list[GoalResponse])
async def list_goals(
    student_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    student = await _load_student(session, student_id, current_user)
    return [_goal_response(goal) for goal in await _goals(session, student.id)]


@router.post(
    "/students/{student_id}/goals",
    response_model=GoalResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_goal(
    student_id: uuid.UUID,
    data: GoalCreate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    student = await _load_student(session, student_id, current_user)
    goal = StudentGoal(
        student_id=student.id,
        title=data.title.strip(),
        current_value=_clean(data.current_value),
        target_value=_clean(data.target_value),
        unit=_clean(data.unit),
        deadline=data.deadline,
        status=data.status,
        order=data.order,
    )
    session.add(goal)
    await session.commit()
    await session.refresh(goal)
    log_event("student_goal_created", "Создана цель ученика", username=current_user.username, student_username=student.username)
    return _goal_response(goal)


async def _load_goal(session: AsyncSession, goal_id: int, current_user: User) -> StudentGoal:
    goal = await session.get(StudentGoal, goal_id)
    if goal is None:
        raise HTTPException(status_code=404, detail="Цель не найдена")
    await _load_student(session, goal.student_id, current_user)
    return goal


@router.patch("/goals/{goal_id}", response_model=GoalResponse)
async def update_goal(
    goal_id: int,
    data: GoalUpdate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    goal = await _load_goal(session, goal_id, current_user)
    for field, value in data.model_dump(exclude_unset=True).items():
        if isinstance(value, str):
            value = _clean(value)
        setattr(goal, field, value)
    await session.commit()
    await session.refresh(goal)
    return _goal_response(goal)


@router.delete("/goals/{goal_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_goal(
    goal_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    goal = await _load_goal(session, goal_id, current_user)
    await session.delete(goal)
    await session.commit()


# --------------------------------------------------------------------- прогресс


@router.get("/students/{student_id}/progress", response_model=list[ProgressResponse])
async def list_progress(
    student_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    student = await _load_student(session, student_id, current_user)
    return [
        ProgressResponse.model_validate(entry)
        for entry in await _progress_entries(session, student.id)
    ]


@router.post(
    "/students/{student_id}/progress",
    response_model=ProgressResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_progress(
    student_id: uuid.UUID,
    data: ProgressCreate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    student = await _load_student(session, student_id, current_user)
    duplicate = await session.scalar(
        select(StudentProgressEntry.id).where(
            StudentProgressEntry.student_id == student.id,
            StudentProgressEntry.metric_key == data.metric_key,
            StudentProgressEntry.measured_at == data.measured_at,
        )
    )
    if duplicate is not None:
        raise HTTPException(status_code=400, detail="Замер этой метрики на дату уже существует")
    entry = StudentProgressEntry(
        student_id=student.id,
        metric_key=data.metric_key.strip(),
        label=data.label.strip(),
        unit=_clean(data.unit),
        direction=data.direction,
        target_value=data.target_value,
        value=data.value,
        measured_at=data.measured_at,
        note=data.note,
    )
    session.add(entry)
    await session.commit()
    await session.refresh(entry)
    log_event("student_progress_created", "Добавлен замер прогресса", username=current_user.username, student_username=student.username)
    return ProgressResponse.model_validate(entry)


async def _load_progress(
    session: AsyncSession, entry_id: int, current_user: User
) -> StudentProgressEntry:
    entry = await session.get(StudentProgressEntry, entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="Замер не найден")
    await _load_student(session, entry.student_id, current_user)
    return entry


@router.delete("/progress/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_progress(
    entry_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    entry = await _load_progress(session, entry_id, current_user)
    await session.delete(entry)
    await session.commit()


# --------------------------------------------------------------------- маршрут


@router.get("/students/{student_id}/plan", response_model=list[PlanItemResponse])
async def list_plan(
    student_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    student = await _load_student(session, student_id, current_user)
    return [_plan_response(item) for item in await _plan_items(session, student.id)]


@router.post(
    "/students/{student_id}/plan",
    response_model=PlanItemResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_plan_item(
    student_id: uuid.UUID,
    data: PlanItemCreate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    student = await _load_student(session, student_id, current_user)
    if data.goal_id is not None:
        goal = await session.get(StudentGoal, data.goal_id)
        if goal is None or goal.student_id != student.id:
            raise HTTPException(status_code=400, detail="Цель не принадлежит ученику")
    item = StudentPlanItem(
        student_id=student.id,
        month=_month_start(data.month),
        title=data.title.strip(),
        description=data.description,
        goal_id=data.goal_id,
        status=data.status,
        order=data.order,
    )
    session.add(item)
    await session.commit()
    item = (
        await session.execute(
            select(StudentPlanItem)
            .options(selectinload(StudentPlanItem.goal))
            .where(StudentPlanItem.id == item.id)
        )
    ).scalar_one()
    log_event("student_plan_created", "Добавлен пункт маршрута", username=current_user.username, student_username=student.username)
    return _plan_response(item)


async def _load_plan_item(
    session: AsyncSession, item_id: int, current_user: User
) -> StudentPlanItem:
    item = (
        await session.execute(
            select(StudentPlanItem)
            .options(selectinload(StudentPlanItem.goal))
            .where(StudentPlanItem.id == item_id)
        )
    ).scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="Пункт маршрута не найден")
    await _load_student(session, item.student_id, current_user)
    return item


@router.patch("/plan/{item_id}", response_model=PlanItemResponse)
async def update_plan_item(
    item_id: int,
    data: PlanItemUpdate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    item = await _load_plan_item(session, item_id, current_user)
    updates = data.model_dump(exclude_unset=True)
    if "goal_id" in updates and updates["goal_id"] is not None:
        goal = await session.get(StudentGoal, updates["goal_id"])
        if goal is None or goal.student_id != item.student_id:
            raise HTTPException(status_code=400, detail="Цель не принадлежит ученику")
    if "month" in updates and updates["month"] is not None:
        updates["month"] = _month_start(updates["month"])
    if "title" in updates and updates["title"] is not None:
        updates["title"] = updates["title"].strip()
    for field, value in updates.items():
        setattr(item, field, value)
    await session.commit()
    item = await _load_plan_item(session, item_id, current_user)
    return _plan_response(item)


@router.delete("/plan/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_plan_item(
    item_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    item = await _load_plan_item(session, item_id, current_user)
    await session.delete(item)
    await session.commit()


# --------------------------------------------------------------------- уроки


@router.get("/students/{student_id}/lessons", response_model=list[LessonResponse])
async def list_student_lessons(
    student_id: uuid.UUID,
    from_: Optional[datetime] = Query(None, alias="from"),
    to: Optional[datetime] = Query(None),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    student = await _load_student(session, student_id, current_user)
    start = from_ or (_now() - timedelta(days=30))
    end = to or (_now() + timedelta(days=90))
    return await _student_lessons(session, student.id, start, end, include_teacher_note=True)


async def _load_lesson_event(
    session: AsyncSession, event_id: int, current_user: User
) -> CalendarEvent:
    event = await session.get(CalendarEvent, event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="Урок не найден")
    if event.student_id is None:
        raise HTTPException(status_code=400, detail="Запись урока доступна только для индивидуального занятия")
    await _load_student(session, event.student_id, current_user)
    return event


@router.put("/lessons/{event_id}/{occurrence_start}", response_model=LessonResponse)
async def upsert_lesson_record(
    event_id: int,
    occurrence_start: datetime,
    data: LessonRecordUpdate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    event = await _load_lesson_event(session, event_id, current_user)
    if _occurrence_index(event, occurrence_start) is None:
        raise HTTPException(status_code=400, detail="Это время не является вхождением события")
    if data.paid_status == "included" and data.package_id is None:
        raise HTTPException(status_code=400, detail="Для оплаты из пакета выберите пакет")
    package: Optional[StudentPackage] = None
    if data.package_id is not None:
        package = await session.get(StudentPackage, data.package_id)
        if package is None or package.student_id != event.student_id:
            raise HTTPException(status_code=400, detail="Пакет не принадлежит ученику")
    record = (
        await session.execute(
            select(LessonRecord).where(
                LessonRecord.event_id == event.id,
                LessonRecord.occurrence_start == occurrence_start,
            )
        )
    ).scalar_one_or_none()
    if record is None:
        record = LessonRecord(event_id=event.id, occurrence_start=occurrence_start)
        session.add(record)
    record.topic = _clean(data.topic)
    record.status = data.status
    record.paid_status = data.paid_status
    record.package_id = package.id if package else None
    record.price = data.price
    record.paid_at = data.paid_at
    if data.paid_status == "paid" and record.paid_at is None:
        record.paid_at = _now()
    record.homework_text = data.homework_text
    record.mastery = data.mastery
    record.teacher_note = data.teacher_note
    await session.commit()
    await session.refresh(record)
    log_event(
        "lesson_record_updated",
        "Обновлена запись урока",
        username=current_user.username,
        event_id=event.id,
        occurrence_start=occurrence_start.isoformat(),
    )
    return LessonResponse(
        id=record.id,
        event_id=event.id,
        occurrence_start=record.occurrence_start,
        title=event.title,
        starts_at=record.occurrence_start,
        ends_at=event.ends_at,
        meeting_url=event.meeting_url,
        topic=record.topic,
        status=record.status,
        paid_status=record.paid_status,
        package_id=record.package_id,
        price=record.price,
        paid_at=record.paid_at,
        homework_text=record.homework_text,
        mastery=record.mastery,
        teacher_note=record.teacher_note,
    )


# --------------------------------------------------------------------- пакеты


@router.get("/students/{student_id}/packages", response_model=list[PackageResponse])
async def list_packages(
    student_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    student = await _load_student(session, student_id, current_user)
    return await _packages(session, student.id)


@router.post(
    "/students/{student_id}/packages",
    response_model=PackageResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_package(
    student_id: uuid.UUID,
    data: PackageCreate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    student = await _load_student(session, student_id, current_user)
    package = StudentPackage(
        student_id=student.id,
        title=data.title.strip(),
        lessons_total=data.lessons_total,
        amount=data.amount,
        paid_at=data.paid_at,
        starts_on=data.starts_on,
        ends_on=data.ends_on,
        status=data.status,
        note=data.note,
    )
    session.add(package)
    await session.commit()
    await session.refresh(package)
    log_event("student_package_created", "Создан пакет уроков", username=current_user.username, student_username=student.username)
    return _package_response(package, 0)


async def _load_package(
    session: AsyncSession, package_id: int, current_user: User
) -> StudentPackage:
    package = await session.get(StudentPackage, package_id)
    if package is None:
        raise HTTPException(status_code=404, detail="Пакет не найден")
    await _load_student(session, package.student_id, current_user)
    return package


@router.patch("/packages/{package_id}", response_model=PackageResponse)
async def update_package(
    package_id: int,
    data: PackageUpdate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    package = await _load_package(session, package_id, current_user)
    updates = data.model_dump(exclude_unset=True)
    if "title" in updates and updates["title"] is not None:
        updates["title"] = updates["title"].strip()
    for field, value in updates.items():
        setattr(package, field, value)
    await session.commit()
    usage = await _package_usage(session, package.student_id, [package.id])
    return _package_response(package, usage.get(package.id, 0))


@router.delete("/packages/{package_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_package(
    package_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    package = await _load_package(session, package_id, current_user)
    await session.delete(package)
    await session.commit()


# --------------------------------------------------------------------- задания


@router.get("/students/{student_id}/tasks", response_model=list[StudentTaskResponse])
async def list_student_tasks(
    student_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    student = await _load_student(session, student_id, current_user)
    return [_task_response(task) for task in await _tasks(session, student.id)]


@router.post(
    "/students/{student_id}/tasks",
    response_model=StudentTaskResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_student_task(
    student_id: uuid.UUID,
    data: StudentTaskCreate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    student = await _load_student(session, student_id, current_user)
    if data.lesson_id is not None:
        lesson = await session.get(LessonRecord, data.lesson_id)
        if lesson is None:
            raise HTTPException(status_code=400, detail="Урок не найден")
        event = await session.get(CalendarEvent, lesson.event_id)
        if event is None or event.student_id != student.id:
            raise HTTPException(status_code=400, detail="Урок не принадлежит ученику")
    task = StudentTask(
        student_id=student.id,
        lesson_id=data.lesson_id,
        kind=data.kind,
        title=data.title.strip(),
        description=data.description,
        steps=list(data.steps),
        due_at=data.due_at,
        status=data.status,
    )
    session.add(task)
    await session.commit()
    await session.refresh(task)
    log_event("student_task_created", "Создано задание ученику", username=current_user.username, student_username=student.username)
    return _task_response(task)


async def _load_student_task(
    session: AsyncSession, task_id: int, current_user: User
) -> StudentTask:
    task = await session.get(StudentTask, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Задание не найдено")
    await _load_student(session, task.student_id, current_user)
    return task


@router.patch("/student-tasks/{task_id}", response_model=StudentTaskResponse)
async def update_student_task(
    task_id: int,
    data: StudentTaskUpdate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    task = await _load_student_task(session, task_id, current_user)
    updates = data.model_dump(exclude_unset=True)
    if "lesson_id" in updates and updates["lesson_id"] is not None:
        lesson = await session.get(LessonRecord, updates["lesson_id"])
        if lesson is None:
            raise HTTPException(status_code=400, detail="Урок не найден")
        event = await session.get(CalendarEvent, lesson.event_id)
        if event is None or event.student_id != task.student_id:
            raise HTTPException(status_code=400, detail="Урок не принадлежит ученику")
    if "title" in updates and updates["title"] is not None:
        updates["title"] = updates["title"].strip()
    if "steps" in updates and updates["steps"] is not None:
        updates["steps"] = list(updates["steps"])
    for field, value in updates.items():
        setattr(task, field, value)
    if task.status == "reviewed" and task.reviewed_at is None:
        task.reviewed_at = _now()
    elif task.status != "reviewed":
        task.reviewed_at = None
    await session.commit()
    await session.refresh(task)
    return _task_response(task)


@router.delete("/student-tasks/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_student_task(
    task_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    task = await _load_student_task(session, task_id, current_user)
    await session.delete(task)
    await session.commit()


# --------------------------------------------------------------------- отчёт родителю


@router.get("/students/{student_id}/report-links", response_model=list[ReportShareLinkResponse])
async def list_report_links(
    student_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    student = await _load_student(session, student_id, current_user)
    return [
        ReportShareLinkResponse.model_validate(link)
        for link in await _report_links(session, student.id)
    ]


@router.post(
    "/students/{student_id}/report-links",
    response_model=ReportShareLinkCreated,
    status_code=status.HTTP_201_CREATED,
)
async def create_report_link(
    student_id: uuid.UUID,
    data: ReportShareLinkCreate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    student = await _load_student(session, student_id, current_user)
    sections = list(dict.fromkeys(data.sections))
    if not sections:
        raise HTTPException(status_code=400, detail="Выберите хотя бы один раздел отчёта")
    if any(section not in _ALLOWED_SECTIONS for section in sections):
        raise HTTPException(status_code=400, detail="Неизвестный раздел отчёта")
    token = secrets.token_urlsafe(32)
    link = ReportShareLink(
        student_id=student.id,
        created_by_id=current_user.id,
        token_hash=hashlib.sha256(token.encode("utf-8")).hexdigest(),
        label=_clean(data.label),
        sections=sections,
        expires_at=_now() + timedelta(days=data.expires_in_days),
    )
    session.add(link)
    await session.commit()
    await session.refresh(link)
    log_event(
        "report_link_created",
        "Создана публичная ссылка на отчёт",
        username=current_user.username,
        student_username=student.username,
        link_id=link.id,
        sections=sections,
    )
    return ReportShareLinkCreated(
        **ReportShareLinkResponse.model_validate(link).model_dump(),
        token=token,
        url=f"/r#{token}",
    )


@router.delete("/report-links/{link_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_report_link(
    link_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    link = await session.get(ReportShareLink, link_id)
    if link is None:
        raise HTTPException(status_code=404, detail="Ссылка не найдена")
    await _load_student(session, link.student_id, current_user)
    link.revoked_at = _now()
    await session.commit()
    log_event(
        "report_link_revoked",
        "Отозвана публичная ссылка на отчёт",
        username=current_user.username,
        link_id=link.id,
    )


# --------------------------------------------------------------------- ученик


@router.get("/me/cabinet", response_model=StudentCabinetResponse)
async def get_my_cabinet(
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not any(role.name == "student" for role in current_user.roles):
        raise HTTPException(status_code=403, detail="Кабинет доступен только ученику")
    profile = await _load_profile(session, current_user.id)
    lessons = await _student_lessons(
        session, current_user.id, _now() - timedelta(days=1), _now() + timedelta(days=90),
        include_teacher_note=False,
    )
    return StudentCabinetResponse(
        student=_profile_response(current_user, profile, teacher=False),
        goals=[_goal_response(goal) for goal in await _goals(session, current_user.id)],
        progress=_progress_series(await _progress_entries(session, current_user.id)),
        plan=[_plan_response(item) for item in await _plan_items(session, current_user.id)],
        next_lessons=[lesson for lesson in lessons if lesson.starts_at >= _now()][:10],
        packages=await _packages(session, current_user.id),
        tasks=[_student_task_response(task) for task in await _tasks(session, current_user.id)],
    )


@router.get("/me/lessons", response_model=list[LessonResponse])
async def list_my_lessons(
    from_: Optional[datetime] = Query(None, alias="from"),
    to: Optional[datetime] = Query(None),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not any(role.name == "student" for role in current_user.roles):
        raise HTTPException(status_code=403, detail="Расписание доступно только ученику")
    start = from_ or (_now() - timedelta(days=30))
    end = to or (_now() + timedelta(days=90))
    return await _student_lessons(
        session, current_user.id, start, end, include_teacher_note=False
    )


@router.post("/me/tasks/{task_id}/submit", response_model=StudentTaskResponse)
async def submit_my_task(
    task_id: int,
    data: StudentTaskSubmit,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not any(role.name == "student" for role in current_user.roles):
        raise HTTPException(status_code=403, detail="Сдать задание может только ученик")
    task = await session.get(StudentTask, task_id)
    if task is None or task.student_id != current_user.id:
        raise HTTPException(status_code=404, detail="Задание не найдено")
    if task.status == "cancelled":
        raise HTTPException(status_code=400, detail="Задание отменено")
    if task.status == "reviewed":
        raise HTTPException(status_code=400, detail="Задание уже проверено")
    task.submission_text = data.submission_text
    task.status = "submitted"
    task.submitted_at = _now()
    await session.commit()
    await session.refresh(task)
    log_event(
        "student_task_submitted",
        "Ученик сдал задание",
        username=current_user.username,
        task_id=task.id,
    )
    return _task_response(task)


# --------------------------------------------------------------------- публичный отчёт


def _public_goal(goal: StudentGoal) -> PublicGoal:
    return PublicGoal(
        title=goal.title,
        current_value=goal.current_value,
        target_value=goal.target_value,
        unit=goal.unit,
        deadline=goal.deadline,
        status=goal.status,
    )


@router.get("/public/reports", response_model=PublicReport)
async def get_public_report(
    response: Response,
    report_token: Optional[str] = Header(None, alias="X-Report-Token"),
    session: AsyncSession = Depends(get_db),
):
    if not report_token:
        raise HTTPException(status_code=404, detail="Отчёт не найден")
    token_hash = hashlib.sha256(report_token.encode("utf-8")).hexdigest()
    link = (
        await session.execute(
            select(ReportShareLink).where(ReportShareLink.token_hash == token_hash)
        )
    ).scalar_one_or_none()
    now = _now()
    if (
        link is None
        or link.revoked_at is not None
        or (link.expires_at is not None and link.expires_at <= now)
    ):
        raise HTTPException(status_code=404, detail="Отчёт не найден")

    student = await session.get(User, link.student_id)
    if student is None:
        raise HTTPException(status_code=404, detail="Отчёт не найден")
    profile = await _load_profile(session, student.id)
    sections = set(link.sections or [])
    progress = _progress_series(await _progress_entries(session, student.id))
    goals = await _goals(session, student.id)

    lessons_block = None
    if "lessons" in sections:
        status_rows = (
            await session.execute(
                select(LessonRecord.status, func.count(LessonRecord.id))
                .join(CalendarEvent, CalendarEvent.id == LessonRecord.event_id)
                .where(CalendarEvent.student_id == student.id)
                .group_by(LessonRecord.status)
            )
        ).all()
        lesson_counts = {status_value: int(count) for status_value, count in status_rows}
        upcoming = await _student_lessons(
            session, student.id, now, now + timedelta(days=90),
            include_teacher_note=False,
        )
        next_lessons = [
            PublicReportLesson(
                starts_at=lesson.starts_at,
                title=lesson.title,
                topic=lesson.topic,
                status=lesson.status,
            )
            for lesson in upcoming
            if lesson.starts_at >= now
        ][:5]
        lessons_block = PublicReportLessons(
            attended=lesson_counts.get("done", 0),
            missed=lesson_counts.get("no_show", 0),
            next=next_lessons,
        )

    homework_block = None
    if "homework" in sections:
        task_rows = await session.execute(
            select(StudentTask.status, func.count(StudentTask.id))
            .where(StudentTask.student_id == student.id)
            .group_by(StudentTask.status)
        )
        counts = {status: int(count) for status, count in task_rows.all()}
        homework_block = PublicReportHomework(
            done=counts.get("submitted", 0) + counts.get("reviewed", 0),
            pending=counts.get("assigned", 0),
        )

    link.access_count += 1
    link.last_accessed_at = now
    await session.commit()

    response.headers["Cache-Control"] = "no-store"
    response.headers["Vary"] = "X-Report-Token"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return PublicReport(
        student=PublicReportStudent(
            display_name=(profile.display_name if profile else None) or "Ученик",
            subject_name=profile.subject.name if profile and profile.subject else None,
        ),
        parent_summary=profile.parent_summary if profile else None,
        progress=progress if "progress" in sections else [],
        goals=[_public_goal(goal) for goal in goals] if "goals" in sections else [],
        lessons=lessons_block,
        homework=homework_block,
        updated_at=profile.updated_at if profile else None,
    )
