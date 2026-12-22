"""Calendar planner: lessons and assignment milestones."""
from calendar import monthrange
from datetime import date, datetime, timedelta
import uuid
from typing import Literal, Optional

from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import Response
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import and_, delete, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.access import can_access_variant, is_admin
from app.api.deps import get_current_user, require_role
from app.services.media_service import MediaValidationError, delete_media_file, read_media, store_media
from app.core.database import get_db
from app.models.models import (
    Assignment,
    CalendarEvent,
    CalendarEventOverride,
    CalendarHomework,
    CalendarLessonRecord,
    Group,
    MediaAsset,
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
    lesson_type: Optional[Literal["репетиторское", "нерепетиторское"]] = None
    lesson_status: Optional[Literal["запланировано", "проведено", "отменено", "неявка_поздняя_отмена"]] = None
    duration_minutes: Optional[int] = Field(None, ge=1)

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
        lesson_fields_set = any(v is not None for v in (self.lesson_type, self.lesson_status, self.duration_minutes))
        if lesson_fields_set and _clean_event_type(self.event_type) != "Занятие":
            raise ValueError("Поля занятия доступны только для события типа «Занятие»")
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
    lesson_type: Optional[Literal["репетиторское", "нерепетиторское"]] = None
    lesson_status: Optional[Literal["запланировано", "проведено", "отменено", "неявка_поздняя_отмена"]] = None
    duration_minutes: Optional[int] = Field(None, ge=1)


class CalendarOccurrenceUpdate(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    event_type: str = Field("Занятие", min_length=1, max_length=50)
    starts_at: datetime
    ends_at: Optional[datetime] = None
    meeting_url: Optional[str] = Field(None, max_length=1000)
    comment: Optional[str] = Field(None, max_length=50000)
    color: str = "blue"
    lesson_type: Optional[Literal["репетиторское", "нерепетиторское"]] = None
    lesson_status: Optional[Literal["запланировано", "проведено", "отменено", "неявка_поздняя_отмена"]] = None
    duration_minutes: Optional[int] = Field(None, ge=1)


class CalendarHomeworkCreate(BaseModel):
    """ДЗ к конкретному вхождению занятия."""

    occurrence_start: datetime
    assignment_id: Optional[int] = None
    variant_id: Optional[int] = None
    title: Optional[str] = Field(None, max_length=200)
    comment: Optional[str] = Field(None, max_length=50000)
    text: Optional[str] = Field(None, max_length=50000)
    due_at: Optional[datetime] = None
    status: Optional[Literal["задано", "сдано", "проверено"]] = None


class CalendarHomeworkUpdate(BaseModel):
    """Изменение ДЗ. Дата вхождения не меняется — это его идентичность."""

    assignment_id: Optional[int] = None
    variant_id: Optional[int] = None
    title: Optional[str] = Field(None, max_length=200)
    comment: Optional[str] = Field(None, max_length=50000)
    text: Optional[str] = Field(None, max_length=50000)
    due_at: Optional[datetime] = None
    status: Optional[Literal["задано", "сдано", "проверено"]] = None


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


def _ensure_homework_target(
    assignment_id: int | None,
    variant_id: int | None,
    title: str | None,
    text: str | None = None,
) -> None:
    """У ДЗ должна быть хотя бы ссылка (назначение или вариант) либо непустой текст/название."""
    if assignment_id is not None and variant_id is not None:
        raise HTTPException(
            status_code=422, detail="Укажите или назначение, или вариант, но не оба"
        )
    has_text = bool((title or "").strip() or (text or "").strip())
    if assignment_id is None and variant_id is None and not has_text:
        raise HTTPException(
            status_code=422, detail="Выберите назначение, вариант или укажите название/текст"
        )
    if assignment_id is None and variant_id is None and not (title or "").strip():
        raise HTTPException(
            status_code=422, detail="Выберите назначение, вариант или укажите название"
        )


async def _validate_homework_refs(
    session: AsyncSession,
    user: User,
    assignment_id: int | None,
    variant_id: int | None,
) -> None:
    """Проверяет существование и доступность цели домашнего задания."""
    if assignment_id is not None:
        assignment = await session.get(Assignment, assignment_id)
        if assignment is None:
            raise HTTPException(status_code=404, detail="Назначение не найдено")
        if not is_admin(user) and assignment.assigned_by != user.id:
            raise HTTPException(status_code=403, detail="Нет доступа к этому назначению")
    if variant_id is not None:
        variant = await session.get(TestTemplate, variant_id)
        if variant is None:
            raise HTTPException(status_code=404, detail="Вариант не найден")
        if not await can_access_variant(session, user, variant):
            raise HTTPException(status_code=403, detail="Нет доступа к этому варианту")


async def _get_owned_event(
    session: AsyncSession, event_id: int, user: User
) -> CalendarEvent:
    event = await session.get(CalendarEvent, event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="Событие не найдено")
    if not is_admin(user) and event.created_by != user.id:
        raise HTTPException(status_code=403, detail="Нет доступа к событию")
    return event


async def _validate_homework_occurrence(
    session: AsyncSession, event: CalendarEvent, occurrence_start: datetime
) -> None:
    if _occurrence_index(event, occurrence_start) is None:
        raise HTTPException(
            status_code=404, detail="Занятие не входит в эту последовательность"
        )
    override = await session.scalar(
        select(CalendarEventOverride).where(
            CalendarEventOverride.event_id == event.id,
            CalendarEventOverride.occurrence_start == occurrence_start,
        )
    )
    if override is not None and override.is_cancelled:
        raise HTTPException(status_code=404, detail="Занятие отменено")


async def _homework_titles(
    session: AsyncSession, rows: list[CalendarHomework]
) -> tuple[dict[int, str], dict[int, str]]:
    """Названия назначений и вариантов для списка ДЗ."""
    assignment_ids = {row.assignment_id for row in rows if row.assignment_id is not None}
    variant_ids = {row.variant_id for row in rows if row.variant_id is not None}

    assignment_titles: dict[int, str] = {}
    if assignment_ids:
        assignment_titles = dict(
            (
                await session.execute(
                    select(Assignment.id, TestTemplate.title)
                    .join(TestTemplate, TestTemplate.id == Assignment.test_template_id)
                    .where(Assignment.id.in_(assignment_ids))
                )
            ).all()
        )

    variant_titles: dict[int, str] = {}
    if variant_ids:
        variant_titles = dict(
            (
                await session.execute(
                    select(TestTemplate.id, TestTemplate.title).where(
                        TestTemplate.id.in_(variant_ids)
                    )
                )
            ).all()
        )
    return assignment_titles, variant_titles


def _homework_json(
    homework: CalendarHomework,
    assignment_titles: dict[int, str],
    variant_titles: dict[int, str],
    attachments: list[dict] | None = None,
) -> dict:
    return {
        "id": homework.id,
        "occurrence_start": homework.occurrence_start,
        "assignment_id": homework.assignment_id,
        "variant_id": homework.variant_id,
        "title": homework.title,
        "comment": homework.comment,
        "sort_order": homework.sort_order,
        "text": homework.text,
        "due_at": homework.due_at,
        "status": homework.status or "задано",
        "teacher_id": str(homework.teacher_id) if homework.teacher_id else None,
        "assignment_title": (
            assignment_titles.get(homework.assignment_id)
            if homework.assignment_id is not None
            else None
        ),
        "variant_title": (
            variant_titles.get(homework.variant_id)
            if homework.variant_id is not None
            else None
        ),
        "attachments": attachments or [],
    }


async def _load_calendar_homework_attachments(
    session: AsyncSession, homework_ids: list[int]
) -> dict[int, list[dict]]:
    if not homework_ids:
        return {}
    rows = (await session.execute(
        select(MediaAsset).where(
            MediaAsset.calendar_homework_id.in_(homework_ids),
            MediaAsset.scope == "calendar_homework",
        ).order_by(MediaAsset.created_at.asc())
    )).scalars().all()
    result: dict[int, list[dict]] = {hid: [] for hid in homework_ids}
    for asset in rows:
        if asset.calendar_homework_id is None:
            continue
        result.setdefault(asset.calendar_homework_id, []).append({
            "id": str(asset.id),
            "filename": asset.filename,
            "content_type": asset.content_type,
            "size": asset.size,
            "url": f"/api/v1/calendar/homework/{asset.calendar_homework_id}/attachments/{asset.id}",
        })
    return result


async def _homework_items_for_occurrence(
    session: AsyncSession, event_id: int, occurrence_start: datetime
) -> list[dict]:
    rows = (
        await session.execute(
            select(CalendarHomework)
            .where(
                CalendarHomework.event_id == event_id,
                CalendarHomework.occurrence_start == occurrence_start,
            )
            .order_by(CalendarHomework.sort_order, CalendarHomework.id)
        )
    ).scalars().all()
    assignment_titles, variant_titles = await _homework_titles(session, rows)
    attachments_map = await _load_calendar_homework_attachments(session, [row.id for row in rows])
    return [
        _homework_json(row, assignment_titles, variant_titles, attachments_map.get(row.id, []))
        for row in rows
    ]


def _assignment_event_type(mode: str | None) -> str:
    """Подпись назначения в календаре по режиму прохождения."""
    if mode == "trainer":
        return "Тренажёр"
    if mode == "simulation":
        return "Станция КЕГЭ"
    return "Проверочная"


def _assignment_event_color(mode: str | None) -> str:
    """Цвет назначения в календаре по режиму прохождения."""
    if mode == "trainer":
        return "teal"
    if mode == "simulation":
        return "rose"
    return "violet"


def _event_json(
    event: CalendarEvent,
    group_name: str | None = None,
    student_name: str | None = None,
    starts_at: datetime | None = None,
    ends_at: datetime | None = None,
    occurrence_start: datetime | None = None,
    override: CalendarEventOverride | None = None,
    homework: list[dict] | None = None,
):
    series_occurrence_start = occurrence_start or starts_at or event.starts_at
    occurrence_start = override.starts_at if override and override.starts_at else (starts_at or event.starts_at)
    occurrence_end = override.ends_at if override else (ends_at if starts_at is not None else event.ends_at)
    effective_lesson_type = override.lesson_type if override and override.lesson_type is not None else event.lesson_type
    effective_lesson_status = override.lesson_status if override and override.lesson_status is not None else event.lesson_status
    effective_duration = override.duration_minutes if override and override.duration_minutes is not None else event.duration_minutes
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
        "lesson_type": effective_lesson_type,
        "lesson_status": effective_lesson_status,
        "duration_minutes": effective_duration,
        "soft_deadline": None, "deadline": None, "submitted_at": None,
        "submissions": [], "assignment_id": None,
        "homework": homework or [],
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
    homework_by_occurrence: dict[tuple[int, datetime], list[dict]] = {}
    if events:
        event_ids = [event.id for event in events]
        override_rows = (await session.execute(
            select(CalendarEventOverride).where(
                CalendarEventOverride.event_id.in_(event_ids)
            )
        )).scalars().all()
        for override in override_rows:
            overrides_by_event.setdefault(override.event_id, {})[override.occurrence_start] = override

        homework_rows = (await session.execute(
            select(CalendarHomework)
            .where(CalendarHomework.event_id.in_(event_ids))
            .order_by(CalendarHomework.sort_order, CalendarHomework.id)
        )).scalars().all()
        homework_assignment_titles, homework_variant_titles = await _homework_titles(
            session, homework_rows
        )
        for homework in homework_rows:
            homework_by_occurrence.setdefault(
                (homework.event_id, homework.occurrence_start), []
            ).append(
                _homework_json(
                    homework, homework_assignment_titles, homework_variant_titles
                )
            )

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
                homework_by_occurrence.get((event.id, occurrence_start), []),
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
                    homework_by_occurrence.get((event.id, original_start), []),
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
            "event_type": _assignment_event_type(assignment.mode),
            "color": _assignment_event_color(assignment.mode),
            "recurrence_interval": None, "recurrence_unit": None,
            "recurrence_until": None, "recurrence_count": None,
            "soft_deadline": assignment.soft_deadline, "deadline": assignment.deadline,
            "submitted_at": submissions[0]["submitted_at"] if not teacher_view and submissions else None,
            "submissions": submissions, "assignment_id": assignment.id,
            "homework": [],
        })
    return sorted(event_items + assignment_items, key=lambda item: item["start_time"] or start)


@router.post("/events", status_code=status.HTTP_201_CREATED)
async def create_calendar_event(
    data: CalendarEventCreate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    await _validate_target(session, current_user, data.group_id, data.student_id)
    event_type = _clean_event_type(data.event_type)
    lesson_type = data.lesson_type
    lesson_status = data.lesson_status
    duration_minutes = data.duration_minutes
    if event_type == "Занятие":
        lesson_type = lesson_type or "репетиторское"
        lesson_status = lesson_status or "запланировано"
    else:
        lesson_type = None
        lesson_status = None
        duration_minutes = None
    event = CalendarEvent(
        created_by=current_user.id, group_id=data.group_id, student_id=data.student_id,
        title=data.title, event_type=event_type,
        starts_at=data.starts_at, ends_at=data.ends_at,
        meeting_url=data.meeting_url, comment=data.comment, color=data.color,
        recurrence_interval=data.recurrence_interval, recurrence_unit=data.recurrence_unit,
        recurrence_until=data.recurrence_until, recurrence_count=data.recurrence_count,
        lesson_type=lesson_type, lesson_status=lesson_status, duration_minutes=duration_minutes,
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
        if "lesson_type" in fields:
            override.lesson_type = data.lesson_type
        if "lesson_status" in fields:
            override.lesson_status = data.lesson_status
        if "duration_minutes" in fields:
            override.duration_minutes = data.duration_minutes
        await session.commit()
        await session.refresh(override)
        await session.refresh(event)
        group = await session.get(Group, event.group_id) if event.group_id else None
        student = await session.get(User, event.student_id) if event.student_id else None
        homework = await _homework_items_for_occurrence(
            session, event.id, occurrence_start
        )
        return _event_json(
            event, group.name if group else None, student.username if student else None,
            data.starts_at, data.ends_at, occurrence_start, override, homework,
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
        "lesson_type", "lesson_status", "duration_minutes",
    ):
        if field in fields:
            setattr(event, field, getattr(data, field))
    event.event_type = _clean_event_type(event.event_type)
    if event.event_type != "Занятие":
        event.lesson_type = None
        event.lesson_status = None
        event.duration_minutes = None
    elif event.lesson_type is None and event.lesson_status is None and event.duration_minutes is None:
        # keep as is; do not force defaults on plain updates
        pass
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
        # Вхождения изменились: старые override и ДЗ больше не привязаны
        # к актуальным датам серии, поэтому удаляем их вместе.
        await session.execute(
            delete(CalendarEventOverride).where(CalendarEventOverride.event_id == event.id)
        )
        await session.execute(
            delete(CalendarHomework).where(CalendarHomework.event_id == event.id)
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


@router.post(
    "/events/{event_id}/homework", status_code=status.HTTP_201_CREATED
)
async def create_calendar_homework(
    event_id: int,
    data: CalendarHomeworkCreate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Добавляет домашнее задание к конкретному событию."""
    event = await _get_owned_event(session, event_id, current_user)
    await _validate_homework_occurrence(session, event, data.occurrence_start)

    title = (data.title or "").strip() or None
    text_value = (data.text or "").strip() or None
    comment = (data.comment or "").strip() or None
    if title is None and text_value is not None:
        title = text_value[:200]
    _ensure_homework_target(data.assignment_id, data.variant_id, title, text_value)
    await _validate_homework_refs(
        session, current_user, data.assignment_id, data.variant_id
    )

    last_order = await session.scalar(
        select(func.max(CalendarHomework.sort_order)).where(
            CalendarHomework.event_id == event.id,
            CalendarHomework.occurrence_start == data.occurrence_start,
        )
    )
    homework = CalendarHomework(
        event_id=event.id,
        occurrence_start=data.occurrence_start,
        assignment_id=data.assignment_id,
        variant_id=data.variant_id,
        title=title,
        comment=comment,
        text=text_value,
        due_at=data.due_at or data.occurrence_start,
        status=data.status or "задано",
        teacher_id=current_user.id,
        sort_order=(last_order if last_order is not None else 0) + 1,
    )
    session.add(homework)
    await session.commit()
    await session.refresh(homework)

    assignment_titles, variant_titles = await _homework_titles(session, [homework])
    attachments_map = await _load_calendar_homework_attachments(session, [homework.id])
    return _homework_json(homework, assignment_titles, variant_titles, attachments_map.get(homework.id, []))


@router.patch("/homework/{homework_id}")
async def update_calendar_homework(
    homework_id: int,
    data: CalendarHomeworkUpdate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Изменить цель, текст или комментарий домашнего задания."""
    homework = await session.get(CalendarHomework, homework_id)
    if homework is None:
        raise HTTPException(status_code=404, detail="Домашнее задание не найдено")
    await _get_owned_event(session, homework.event_id, current_user)

    fields = data.model_fields_set
    assignment_id = (
        data.assignment_id if "assignment_id" in fields else homework.assignment_id
    )
    variant_id = data.variant_id if "variant_id" in fields else homework.variant_id
    title = (data.title if "title" in fields else homework.title) or ""
    title = title.strip() or None
    text_value = (data.text if "text" in fields else homework.text) or ""
    text_value = text_value.strip() or None
    if "title" in fields and title is None and text_value is not None:
        title = text_value[:200]

    _ensure_homework_target(assignment_id, variant_id, title, text_value)
    if "assignment_id" in fields or "variant_id" in fields:
        await _validate_homework_refs(
            session, current_user, assignment_id, variant_id
        )

    homework.assignment_id = assignment_id
    homework.variant_id = variant_id
    homework.title = title
    if "text" in fields:
        homework.text = text_value
        if homework.title is None and text_value is not None:
            homework.title = text_value[:200]
    if "comment" in fields:
        homework.comment = (data.comment or "").strip() or None
    if "due_at" in fields:
        homework.due_at = data.due_at
    if "status" in fields and data.status is not None:
        homework.status = data.status
    if homework.teacher_id is None:
        homework.teacher_id = current_user.id

    await session.commit()
    await session.refresh(homework)

    assignment_titles, variant_titles = await _homework_titles(session, [homework])
    attachments_map = await _load_calendar_homework_attachments(session, [homework.id])
    return _homework_json(homework, assignment_titles, variant_titles, attachments_map.get(homework.id, []))


@router.delete(
    "/homework/{homework_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_calendar_homework(
    homework_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Удалить домашнее задание из события."""
    homework = await session.get(CalendarHomework, homework_id)
    if homework is None:
        raise HTTPException(status_code=404, detail="Домашнее задание не найдено")
    await _get_owned_event(session, homework.event_id, current_user)
    assets = (await session.execute(
        select(MediaAsset).where(
            MediaAsset.calendar_homework_id == homework.id,
            MediaAsset.scope == "calendar_homework",
        )
    )).scalars().all()
    for asset in assets:
        try:
            await delete_media_file(asset)
        except Exception:
            pass
        await session.delete(asset)
    await session.delete(homework)
    await session.commit()

async def _get_owned_homework(
    session: AsyncSession, homework_id: int, user: User
) -> CalendarHomework:
    homework = await session.get(CalendarHomework, homework_id)
    if homework is None:
        raise HTTPException(status_code=404, detail="Домашнее задание не найдено")
    await _get_owned_event(session, homework.event_id, user)
    return homework


@router.get("/homework/{homework_id}/attachments")
async def list_calendar_homework_attachments(
    homework_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    await _get_owned_homework(session, homework_id, current_user)
    return (await _load_calendar_homework_attachments(session, [homework_id])).get(homework_id, [])


@router.post("/homework/{homework_id}/attachments", status_code=status.HTTP_201_CREATED)
async def upload_calendar_homework_attachment(
    homework_id: int,
    file: UploadFile = File(...),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    homework = await _get_owned_homework(session, homework_id, current_user)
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
    asset.calendar_homework_id = homework.id
    session.add(asset)
    await session.commit()
    await session.refresh(asset)
    return {
        "id": str(asset.id),
        "filename": asset.filename,
        "content_type": asset.content_type,
        "size": asset.size,
        "url": f"/api/v1/calendar/homework/{homework.id}/attachments/{asset.id}",
    }


@router.get("/homework/{homework_id}/attachments/{media_id}")
async def download_calendar_homework_attachment(
    homework_id: int,
    media_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    await _get_owned_homework(session, homework_id, current_user)
    asset = (await session.execute(
        select(MediaAsset).where(
            MediaAsset.id == media_id,
            MediaAsset.calendar_homework_id == homework_id,
            MediaAsset.scope == "calendar_homework",
        )
    )).scalar_one_or_none()
    if not asset:
        raise HTTPException(status_code=404, detail="Вложение не найдено")
    try:
        content = await read_media(asset)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Файл не найден")
    return Response(
        content=content,
        media_type=asset.content_type or "application/octet-stream",
        headers={
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f"inline; filename*=UTF-8''{quote(asset.filename or 'file')}",
        },
    )


@router.delete("/homework/{homework_id}/attachments/{media_id}")
async def delete_calendar_homework_attachment(
    homework_id: int,
    media_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    await _get_owned_homework(session, homework_id, current_user)
    asset = (await session.execute(
        select(MediaAsset).where(
            MediaAsset.id == media_id,
            MediaAsset.calendar_homework_id == homework_id,
            MediaAsset.scope == "calendar_homework",
        )
    )).scalar_one_or_none()
    if not asset:
        raise HTTPException(status_code=404, detail="Вложение не найдено")
    try:
        await delete_media_file(asset)
    except Exception:
        pass
    await session.delete(asset)
    await session.commit()
    return {"deleted": True}

