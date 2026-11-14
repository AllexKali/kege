"""Calendar planner: lessons and assignment milestones."""
from calendar import monthrange
from datetime import date, datetime, timedelta
import uuid
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import and_, delete, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.access import is_admin
from app.api.deps import get_current_user, require_role
from app.core.database import get_db
from app.models.models import (
    Assignment,
    CalendarEvent,
    CalendarEventOverride,
    Group,
    Role,
    TestAttempt,
    TestTemplate,
    User,
    group_students,
    user_roles,
)

router = APIRouter(prefix="/api/v1/calendar", tags=["Calendar"])

_COLORS = {"blue", "violet", "green", "orange", "rose", "teal"}


class CalendarEventCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    event_type: str = Field("Занятие", min_length=1, max_length=50)
    starts_at: datetime
    ends_at: Optional[datetime] = None
    group_id: Optional[int] = None
    student_id: Optional[uuid.UUID] = None
    meeting_url: Optional[str] = Field(None, max_length=1000)
    comment: Optional[str] = Field(None, max_length=50000)
    color: str = "blue"
    recurrence_interval: Optional[int] = Field(None, ge=1, le=365)
    recurrence_unit: Optional[Literal["day", "week", "month"]] = None
    recurrence_until: Optional[date] = None
    recurrence_count: Optional[int] = Field(None, ge=1, le=1000)

    @model_validator(mode="after")
    def validate_event(self):
        if (self.group_id is None) == (self.student_id is None):
            raise ValueError("Укажите ровно одну цель: группу или ученика")
        if self.ends_at and self.ends_at <= self.starts_at:
            raise ValueError("Окончание должно быть позже начала")
        if self.color not in _COLORS:
            raise ValueError("Недопустимый цвет события")
        if self.meeting_url and not self.meeting_url.startswith(("https://", "http://")):
            raise ValueError("Ссылка должна начинаться с http:// или https://")
        _validate_recurrence(
            self.recurrence_interval, self.recurrence_unit,
            self.recurrence_until, self.recurrence_count,
        )
        if self.recurrence_until and self.recurrence_until < self.starts_at.date():
            raise ValueError("Дата окончания повторений не может быть раньше первого занятия")
        return self


class CalendarEventUpdate(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=200)
    event_type: Optional[str] = Field(None, min_length=1, max_length=50)
    starts_at: Optional[datetime] = None
    ends_at: Optional[datetime] = None
    meeting_url: Optional[str] = Field(None, max_length=1000)
    comment: Optional[str] = Field(None, max_length=50000)
    color: Optional[str] = None
    recurrence_interval: Optional[int] = Field(None, ge=1, le=365)
    recurrence_unit: Optional[Literal["day", "week", "month"]] = None
    recurrence_until: Optional[date] = None
    recurrence_count: Optional[int] = Field(None, ge=1, le=1000)


class CalendarOccurrenceUpdate(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    event_type: str = Field("Занятие", min_length=1, max_length=50)
    starts_at: datetime
    ends_at: Optional[datetime] = None
    meeting_url: Optional[str] = Field(None, max_length=1000)
    comment: Optional[str] = Field(None, max_length=50000)
    color: str = "blue"


def _clean_event_type(value: str | None) -> str:
    """Нормализует тип события: пустое значение заменяется на «Занятие»."""
    return (value or "").strip() or "Занятие"


def _validate_recurrence(interval, unit, until, count):
    if interval is None:
        if any(value is not None for value in (unit, until, count)):
            raise ValueError("Для периодичности задайте интервал")
        return
    if unit is None or ((until is None) == (count is None)):
        raise ValueError("Укажите единицу повторения и дату окончания либо число повторов")


def _add_months(value: datetime, months: int) -> datetime:
    month_index = value.year * 12 + value.month - 1 + months
    year, month_zero = divmod(month_index, 12)
    month = month_zero + 1
    return value.replace(year=year, month=month, day=min(value.day, monthrange(year, month)[1]))


def _occurrence_start(event: CalendarEvent, index: int) -> datetime:
    interval = event.recurrence_interval or 1
    if event.recurrence_unit == "day":
        return event.starts_at + timedelta(days=interval * index)
    if event.recurrence_unit == "week":
        return event.starts_at + timedelta(weeks=interval * index)
    return _add_months(event.starts_at, interval * index)


def _occurrence_index(event: CalendarEvent, occurrence_start: datetime) -> int | None:
    if event.recurrence_unit is None:
        return 0 if occurrence_start == event.starts_at else None
    if occurrence_start < event.starts_at:
        return None
    interval = event.recurrence_interval or 1
    if event.recurrence_unit == "day":
        delta = occurrence_start - event.starts_at
        if delta.total_seconds() % (interval * 86400):
            return None
        index = int(delta.total_seconds() // (interval * 86400))
    elif event.recurrence_unit == "week":
        delta = occurrence_start - event.starts_at
        if delta.total_seconds() % (interval * 7 * 86400):
            return None
        index = int(delta.total_seconds() // (interval * 7 * 86400))
    else:
        months_apart = (occurrence_start.year - event.starts_at.year) * 12 + occurrence_start.month - event.starts_at.month
        if months_apart < 0 or months_apart % interval:
            return None
        index = months_apart // interval
    if _occurrence_start(event, index) != occurrence_start:
        return None
    if event.recurrence_count is not None and index >= event.recurrence_count:
        return None
    if event.recurrence_until is not None and occurrence_start.date() > event.recurrence_until:
        return None
    return index


def _event_occurrences(event: CalendarEvent, start: datetime, end: datetime):
    """Yield occurrences overlapping the range without walking from the series start."""
    if event.recurrence_unit is None:
        if event.ends_at is None and start <= event.starts_at < end:
            yield event.starts_at, event.ends_at
        elif event.ends_at is not None and event.starts_at < end and event.ends_at >= start:
            yield event.starts_at, event.ends_at
        return

    interval = event.recurrence_interval or 1
    if event.recurrence_unit == "day":
        index = max(0, (start.date() - event.starts_at.date()).days // interval - 1)
    elif event.recurrence_unit == "week":
        index = max(0, (start.date() - event.starts_at.date()).days // (7 * interval) - 1)
    else:
        months_apart = (start.year - event.starts_at.year) * 12 + start.month - event.starts_at.month
        index = max(0, months_apart // interval - 1)

    duration = event.ends_at - event.starts_at if event.ends_at else None
    while True:
        occurrence = _occurrence_start(event, index)
        if occurrence >= end:
            break
        if event.recurrence_count is not None and index >= event.recurrence_count:
            break
        if event.recurrence_until is not None and occurrence.date() > event.recurrence_until:
            break
        occurrence_end = occurrence + duration if duration is not None else None
        overlaps = occurrence >= start if occurrence_end is None else occurrence_end >= start
        if overlaps:
            yield occurrence, occurrence_end
        index += 1


def _overlaps_range(starts_at: datetime, ends_at: datetime | None, start: datetime, end: datetime) -> bool:
    if ends_at is None:
        return start <= starts_at < end
    return starts_at < end and ends_at >= start


async def _validate_target(session: AsyncSession, user: User, group_id: int | None, student_id: uuid.UUID | None):
    if (group_id is None) == (student_id is None):
        raise HTTPException(status_code=422, detail="Укажите ровно одну цель: группу или ученика")
    if group_id is not None:
        group = await session.get(Group, group_id)
        if group is None:
            raise HTTPException(status_code=404, detail="Группа не найдена")
        if not is_admin(user) and group.teacher_id != user.id:
            raise HTTPException(status_code=403, detail="Нет доступа к этой группе")
        return
    student = await session.get(User, student_id)
    student_role = await session.scalar(
        select(Role.id).join(user_roles, user_roles.c.role_id == Role.id)
        .where(user_roles.c.user_id == student_id, Role.name == "student").limit(1)
    )
    if student is None or student_role is None:
        raise HTTPException(status_code=404, detail="Ученик не найден")
    if is_admin(user):
        return
    in_teacher_group = await session.scalar(
        select(group_students.c.group_id)
        .join(Group, Group.id == group_students.c.group_id)
        .where(group_students.c.student_id == student_id, Group.teacher_id == user.id)
        .limit(1)
    )
    if student.created_by_id != user.id and in_teacher_group is None:
        raise HTTPException(status_code=403, detail="Нет доступа к этому ученику")


def _event_json(
    event: CalendarEvent,
    group_name: str | None = None,
    student_name: str | None = None,
    starts_at: datetime | None = None,
    ends_at: datetime | None = None,
    occurrence_start: datetime | None = None,
    override: CalendarEventOverride | None = None,
):
    series_occurrence_start = occurrence_start or starts_at or event.starts_at
    occurrence_start = override.starts_at if override and override.starts_at else (starts_at or event.starts_at)
    occurrence_end = override.ends_at if override else (ends_at if starts_at is not None else event.ends_at)
    return {
        "id": f"lesson-{event.id}-{series_occurrence_start.isoformat()}", "event_id": event.id, "kind": "lesson",
        "title": override.title if override and override.title is not None else event.title,
        "event_type": (
            override.event_type
            if override and override.event_type
            else event.event_type
        ),
        "start_time": occurrence_start, "end_time": occurrence_end,
        "occurrence_start": series_occurrence_start,
        "series_start_time": event.starts_at, "series_end_time": event.ends_at,
        "series_title": event.title, "series_meeting_url": event.meeting_url,
        "series_comment": event.comment, "series_color": event.color,
        "group_id": event.group_id, "group_name": group_name,
        "student_id": str(event.student_id) if event.student_id else None,
        "student_name": student_name,
        "meeting_url": override.meeting_url if override else event.meeting_url,
        "comment": override.comment if override else event.comment,
        "color": override.color if override and override.color else event.color,
        "recurrence_interval": event.recurrence_interval,
        "recurrence_unit": event.recurrence_unit,
        "recurrence_until": event.recurrence_until,
        "recurrence_count": event.recurrence_count,
        "soft_deadline": None, "deadline": None, "submitted_at": None,
        "submissions": [], "assignment_id": None,
    }


@router.get("")
async def list_calendar(
    start: datetime = Query(...),
    end: datetime = Query(...),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if end <= start:
        raise HTTPException(status_code=400, detail="Конец диапазона должен быть позже начала")
    if (end - start).days > 100:
        raise HTTPException(status_code=400, detail="Запрашиваемый период не должен превышать 100 дней")
    roles = {role.name for role in current_user.roles}
    teacher_view = "teacher" in roles or "admin" in roles

    scheduled_event_in_range = and_(
        CalendarEvent.starts_at < end,
        or_(
            CalendarEvent.recurrence_unit.is_not(None),
            and_(CalendarEvent.ends_at.is_(None), CalendarEvent.starts_at >= start),
            and_(CalendarEvent.ends_at.is_not(None), CalendarEvent.ends_at >= start),
        ),
    )
    moved_occurrence_in_range = exists(select(CalendarEventOverride.id).where(
        CalendarEventOverride.event_id == CalendarEvent.id,
        CalendarEventOverride.is_cancelled.is_(False),
        CalendarEventOverride.starts_at.is_not(None),
        CalendarEventOverride.starts_at < end,
        or_(CalendarEventOverride.ends_at.is_(None), CalendarEventOverride.ends_at >= start),
    ))
    event_stmt = select(CalendarEvent).where(or_(scheduled_event_in_range, moved_occurrence_in_range))
    if teacher_view:
        if not is_admin(current_user):
            event_stmt = event_stmt.where(CalendarEvent.created_by == current_user.id)
    else:
        groups = select(group_students.c.group_id).where(group_students.c.student_id == current_user.id)
        event_stmt = event_stmt.where(
            or_(CalendarEvent.student_id == current_user.id, CalendarEvent.group_id.in_(groups))
        )
    events = (await session.execute(event_stmt.order_by(CalendarEvent.starts_at))).scalars().all()
    event_items = []
    group_ids = {e.group_id for e in events if e.group_id is not None}
    student_ids = {e.student_id for e in events if e.student_id is not None}
    group_names = {}
    student_names = {}
    if group_ids:
        group_names = dict((await session.execute(select(Group.id, Group.name).where(Group.id.in_(group_ids)))).all())
    if student_ids:
        student_names = dict((await session.execute(select(User.id, User.username).where(User.id.in_(student_ids)))).all())
    overrides_by_event: dict[int, dict[datetime, CalendarEventOverride]] = {}
    if events:
        override_rows = (await session.execute(
            select(CalendarEventOverride).where(
                CalendarEventOverride.event_id.in_([event.id for event in events])
            )
        )).scalars().all()
        for override in override_rows:
            overrides_by_event.setdefault(override.event_id, {})[override.occurrence_start] = override

    for event in events:
        event_overrides = overrides_by_event.get(event.id, {})
        emitted_occurrences: set[datetime] = set()
        for occurrence_start, occurrence_end in _event_occurrences(event, start, end):
            emitted_occurrences.add(occurrence_start)
            override = event_overrides.get(occurrence_start)
            if override and override.is_cancelled:
                continue
            display_start = override.starts_at if override and override.starts_at else occurrence_start
            display_end = override.ends_at if override else occurrence_end
            if not _overlaps_range(display_start, display_end, start, end):
                continue
            event_items.append(_event_json(
                event, group_names.get(event.group_id), student_names.get(event.student_id),
                occurrence_start, occurrence_end, occurrence_start, override,
            ))

        # An occurrence moved into this date range may have its original scheduled date outside it.
        for original_start, override in event_overrides.items():
            if original_start in emitted_occurrences or override.is_cancelled or override.starts_at is None:
                continue
            if _occurrence_index(event, original_start) is None:
                continue
            if _overlaps_range(override.starts_at, override.ends_at, start, end):
                event_items.append(_event_json(
                    event, group_names.get(event.group_id), student_names.get(event.student_id),
                    override.starts_at, override.ends_at, original_start, override,
                ))

    assignments_stmt = select(Assignment, TestTemplate.title).join(
        TestTemplate, TestTemplate.id == Assignment.test_template_id
    )
    if teacher_view:
        if not is_admin(current_user):
            assignments_stmt = assignments_stmt.where(Assignment.assigned_by == current_user.id)
    else:
        groups = select(group_students.c.group_id).where(group_students.c.student_id == current_user.id)
        assignments_stmt = assignments_stmt.where(
            or_(Assignment.student_id == current_user.id, Assignment.group_id.in_(groups))
        )
    assignments_stmt = assignments_stmt.where(or_(
        and_(Assignment.start_time.is_not(None), Assignment.start_time >= start, Assignment.start_time < end),
        and_(Assignment.soft_deadline.is_not(None), Assignment.soft_deadline >= start, Assignment.soft_deadline < end),
        and_(Assignment.deadline.is_not(None), Assignment.deadline >= start, Assignment.deadline < end),
        exists(select(TestAttempt.id).where(
            TestAttempt.assignment_id == Assignment.id,
            TestAttempt.finished_at >= start,
            TestAttempt.finished_at < end,
        )),
    ))
    assignment_rows = (await session.execute(assignments_stmt.order_by(Assignment.start_time))).all()
    assignment_ids = [a.id for a, _ in assignment_rows]
    assignment_group_ids = {a.group_id for a, _ in assignment_rows if a.group_id is not None}
    assignment_student_ids = {a.student_id for a, _ in assignment_rows if a.student_id is not None}
    assignment_group_names = {}
    assignment_student_names = {}
    if assignment_group_ids:
        assignment_group_names = dict((await session.execute(
            select(Group.id, Group.name).where(Group.id.in_(assignment_group_ids))
        )).all())
    if assignment_student_ids:
        assignment_student_names = dict((await session.execute(
            select(User.id, User.username).where(User.id.in_(assignment_student_ids))
        )).all())
    submissions_by_assignment: dict[int, list] = {aid: [] for aid in assignment_ids}
    if assignment_ids:
        attempt_stmt = select(
            TestAttempt.assignment_id,
            TestAttempt.student_id,
            User.username,
            func.max(TestAttempt.finished_at),
        ).join(User, User.id == TestAttempt.student_id).where(
            TestAttempt.assignment_id.in_(assignment_ids), TestAttempt.finished_at.is_not(None)
        ).group_by(TestAttempt.assignment_id, TestAttempt.student_id, User.username)
        if not teacher_view:
            attempt_stmt = attempt_stmt.where(TestAttempt.student_id == current_user.id)
        for aid, student_id, username, submitted_at in (await session.execute(attempt_stmt)).all():
            submissions_by_assignment[aid].append({
                "student_id": str(student_id), "student_name": username, "submitted_at": submitted_at
            })

    assignment_items = []
    for assignment, title in assignment_rows:
        submissions = submissions_by_assignment[assignment.id]
        start_at = assignment.start_time or assignment.soft_deadline or assignment.deadline
        assignment_items.append({
            "id": f"assignment-{assignment.id}", "event_id": None, "kind": "assignment",
            "title": title, "start_time": start_at,
            "end_time": None, "group_id": assignment.group_id,
            "occurrence_start": None,
            "series_start_time": None, "series_end_time": None,
            "series_title": None, "series_meeting_url": None,
            "series_comment": None, "series_color": None,
            "group_name": assignment_group_names.get(assignment.group_id),
            "student_id": str(assignment.student_id) if assignment.student_id else None,
            "student_name": assignment_student_names.get(assignment.student_id), "meeting_url": None,
            "comment": None,
            "event_type": "Проверочная" if assignment.mode == "exam" else "Тренажёр",
            "color": "violet" if assignment.mode == "exam" else "teal",
            "recurrence_interval": None, "recurrence_unit": None,
            "recurrence_until": None, "recurrence_count": None,
            "soft_deadline": assignment.soft_deadline, "deadline": assignment.deadline,
            "submitted_at": submissions[0]["submitted_at"] if not teacher_view and submissions else None,
            "submissions": submissions, "assignment_id": assignment.id,
        })
    return sorted(event_items + assignment_items, key=lambda item: item["start_time"] or start)


@router.post("/events", status_code=status.HTTP_201_CREATED)
async def create_calendar_event(
    data: CalendarEventCreate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    await _validate_target(session, current_user, data.group_id, data.student_id)
    event = CalendarEvent(
        created_by=current_user.id, group_id=data.group_id, student_id=data.student_id,
        title=data.title, event_type=_clean_event_type(data.event_type),
        starts_at=data.starts_at, ends_at=data.ends_at,
        meeting_url=data.meeting_url, comment=data.comment, color=data.color,
        recurrence_interval=data.recurrence_interval, recurrence_unit=data.recurrence_unit,
        recurrence_until=data.recurrence_until, recurrence_count=data.recurrence_count,
    )
    session.add(event)
    await session.commit()
    await session.refresh(event)
    group = await session.get(Group, event.group_id) if event.group_id else None
    student = await session.get(User, event.student_id) if event.student_id else None
    return _event_json(event, group.name if group else None, student.username if student else None)


@router.patch("/events/{event_id}")
async def update_calendar_event(
    event_id: int,
    data: CalendarEventUpdate,
    scope: Literal["series", "occurrence"] = Query("series"),
    occurrence_start: Optional[datetime] = Query(None),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    event = await session.get(CalendarEvent, event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="Событие не найдено")
    if not is_admin(current_user) and event.created_by != current_user.id:
        raise HTTPException(status_code=403, detail="Нет доступа к событию")
    fields = data.model_fields_set
    if scope == "occurrence" and event.recurrence_unit is not None:
        if occurrence_start is None:
            raise HTTPException(status_code=422, detail="Не указана дата исходного события")
        if _occurrence_index(event, occurrence_start) is None:
            raise HTTPException(status_code=404, detail="Событие не входит в эту последовательность")
        if fields.intersection({"recurrence_interval", "recurrence_unit", "recurrence_until", "recurrence_count"}):
            raise HTTPException(status_code=422, detail="Периодичность меняется для всей последовательности")
        if "title" not in fields or "starts_at" not in fields or data.title is None or data.starts_at is None:
            raise HTTPException(status_code=422, detail="Для изменения события нужны название и время начала")
        if "event_type" in fields and data.event_type is None:
            raise HTTPException(status_code=422, detail="Тип события не может быть пустым")
        if data.ends_at and data.ends_at <= data.starts_at:
            raise HTTPException(status_code=400, detail="Окончание должно быть позже начала")
        if data.color not in _COLORS:
            raise HTTPException(status_code=400, detail="Недопустимый цвет события")
        if data.meeting_url and not data.meeting_url.startswith(("https://", "http://")):
            raise HTTPException(status_code=400, detail="Ссылка должна начинаться с http:// или https://")
        override = await session.scalar(select(CalendarEventOverride).where(
            CalendarEventOverride.event_id == event.id,
            CalendarEventOverride.occurrence_start == occurrence_start,
        ))
        if override is None:
            override = CalendarEventOverride(event_id=event.id, occurrence_start=occurrence_start)
            session.add(override)
        override.is_cancelled = False
        override.title = data.title
        if "event_type" in fields:
            override.event_type = _clean_event_type(data.event_type)
        override.starts_at = data.starts_at
        override.ends_at = data.ends_at
        override.meeting_url = data.meeting_url
        override.comment = data.comment
        override.color = data.color
        await session.commit()
        await session.refresh(override)
        await session.refresh(event)
        group = await session.get(Group, event.group_id) if event.group_id else None
        student = await session.get(User, event.student_id) if event.student_id else None
        return _event_json(
            event, group.name if group else None, student.username if student else None,
            data.starts_at, data.ends_at, occurrence_start, override,
        )

    if (
        ("title" in fields and data.title is None)
        or ("starts_at" in fields and data.starts_at is None)
        or ("event_type" in fields and data.event_type is None)
    ):
        raise HTTPException(
            status_code=422,
            detail="Название, тип события и время начала обязательны",
        )
    previous_schedule = (
        event.starts_at, event.recurrence_interval, event.recurrence_unit,
        event.recurrence_until, event.recurrence_count,
    )
    for field in (
        "title", "event_type", "starts_at", "ends_at", "meeting_url", "comment", "color",
        "recurrence_interval", "recurrence_unit", "recurrence_until", "recurrence_count",
    ):
        if field in fields:
            setattr(event, field, getattr(data, field))
    event.event_type = _clean_event_type(event.event_type)
    try:
        _validate_recurrence(
            event.recurrence_interval, event.recurrence_unit,
            event.recurrence_until, event.recurrence_count,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if event.recurrence_until and event.recurrence_until < event.starts_at.date():
        raise HTTPException(status_code=422, detail="Дата окончания повторений не может быть раньше первого занятия")
    if event.ends_at and event.ends_at <= event.starts_at:
        raise HTTPException(status_code=400, detail="Окончание должно быть позже начала")
    if event.color not in _COLORS:
        raise HTTPException(status_code=400, detail="Недопустимый цвет события")
    if event.meeting_url and not event.meeting_url.startswith(("https://", "http://")):
        raise HTTPException(status_code=400, detail="Ссылка должна начинаться с http:// или https://")
    current_schedule = (
        event.starts_at, event.recurrence_interval, event.recurrence_unit,
        event.recurrence_until, event.recurrence_count,
    )
    if current_schedule != previous_schedule:
        await session.execute(
            delete(CalendarEventOverride).where(CalendarEventOverride.event_id == event.id)
        )
    await session.commit()
    await session.refresh(event)
    group = await session.get(Group, event.group_id) if event.group_id else None
    student = await session.get(User, event.student_id) if event.student_id else None
    return _event_json(event, group.name if group else None, student.username if student else None)


@router.delete("/events/{event_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_calendar_event(
    event_id: int,
    scope: Literal["series", "occurrence"] = Query("series"),
    occurrence_start: Optional[datetime] = Query(None),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    event = await session.get(CalendarEvent, event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="Событие не найдено")
    if not is_admin(current_user) and event.created_by != current_user.id:
        raise HTTPException(status_code=403, detail="Нет доступа к событию")
    if scope == "occurrence" and event.recurrence_unit is not None:
        if occurrence_start is None:
            raise HTTPException(status_code=422, detail="Не указана дата исходного события")
        if _occurrence_index(event, occurrence_start) is None:
            raise HTTPException(status_code=404, detail="Событие не входит в эту последовательность")
        override = await session.scalar(select(CalendarEventOverride).where(
            CalendarEventOverride.event_id == event.id,
            CalendarEventOverride.occurrence_start == occurrence_start,
        ))
        if override is None:
            override = CalendarEventOverride(event_id=event.id, occurrence_start=occurrence_start)
            session.add(override)
        override.is_cancelled = True
        await session.commit()
        return
    await session.delete(event)
    await session.commit()
