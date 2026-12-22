"""Табличный журнал учителя: шкала, колонки и ручные оценки."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.access import can_access_group, can_access_student, is_admin
from app.api.calendar import _event_occurrences
from app.api.deps import get_current_user, require_role
from app.core.database import get_db
from app.models.models import (
    Assignment,
    CalendarEvent,
    CalendarEventOverride,
    CalendarHomework,
    CalendarLessonGradeCell,
    CalendarLessonGradeColumn,
    CalendarLessonRecord,
    Group,
    TeacherGradeScale,
    TestAttempt,
    User,
    group_students,
)
from app.services.attempt_scoring import effective_attempt_score, load_graded_scores_by_attempt
from app.services.homework_stats import (
    journal_attempt_fields,
    load_last_physical_attempts,
    load_last_stat_eligible_attempts,
)
from app.services.journal_grade_columns import (
    build_grade_columns_payload,
    effective_scale,
    lesson_key,
    serialize_grade_column,
)
from app.services.stat_eligibility import normalize_mode

router = APIRouter(prefix="/api/v1/journal", tags=["Journal"])


class ScaleIn(BaseModel):
    min_value: int = Field(..., ge=0, le=100)
    max_value: int = Field(..., ge=1, le=100)


class ColumnCreate(BaseModel):
    event_id: int
    occurrence_start: datetime
    title: str = Field(..., min_length=1, max_length=120)
    sort_order: int = 0
    min_value: int | None = Field(None, ge=0, le=100)
    max_value: int | None = Field(None, ge=1, le=100)
    assignment_id: int | None = None
    source_kind: str = Field("manual", pattern="^(manual|assignment)$")


class ColumnPatch(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=120)
    sort_order: int | None = None
    min_value: int | None = Field(None, ge=0, le=100)
    max_value: int | None = Field(None, ge=1, le=100)
    assignment_id: int | None = None
    source_kind: str | None = Field(None, pattern="^(manual|assignment)$")


class CellUpsert(BaseModel):
    value: int | None = Field(None, ge=0, le=100)


def _naive_utc(dt: datetime) -> datetime:
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


async def _get_scale(session: AsyncSession, teacher_id: UUID) -> tuple[int, int]:
    scale = await session.scalar(select(TeacherGradeScale).where(TeacherGradeScale.teacher_id == teacher_id))
    if not scale:
        return 1, 5
    return int(scale.min_value), int(scale.max_value)


async def _upsert_scale(session: AsyncSession, teacher_id: UUID, min_value: int, max_value: int) -> TeacherGradeScale:
    if min_value >= max_value:
        raise HTTPException(422, "Минимум должен быть меньше максимума")
    scale = await session.scalar(select(TeacherGradeScale).where(TeacherGradeScale.teacher_id == teacher_id))
    if not scale:
        scale = TeacherGradeScale(teacher_id=teacher_id)
        session.add(scale)
    scale.min_value, scale.max_value = min_value, max_value
    await session.commit()
    await session.refresh(scale)
    return scale


async def _get_event_or_404(session: AsyncSession, event_id: int) -> CalendarEvent:
    event = await session.get(CalendarEvent, event_id)
    if not event:
        raise HTTPException(404, "Занятие не найдено")
    return event


def _can_manage_event(user: User, event: CalendarEvent) -> bool:
    return is_admin(user) or event.created_by == user.id


async def _ensure_assignment_access(
    session: AsyncSession,
    user: User,
    assignment_id: int,
) -> Assignment:
    assignment = await session.get(Assignment, assignment_id)
    if not assignment:
        raise HTTPException(404, "Назначение не найдено")
    if is_admin(user):
        return assignment
    if assignment.assigned_by == user.id:
        return assignment
    if assignment.student_id and await can_access_student(session, user, assignment.student_id):
        return assignment
    if assignment.group_id and await can_access_group(session, user, assignment.group_id):
        return assignment
    raise HTTPException(403, "Нет доступа к назначению")


async def _ensure_student_in_event(session: AsyncSession, event: CalendarEvent, student_id: UUID) -> None:
    if event.student_id == student_id:
        return
    if event.group_id is not None:
        in_group = (await session.scalar(select(exists().where(
            group_students.c.group_id == event.group_id,
            group_students.c.student_id == student_id,
        )))) or False
        if in_group:
            return
    raise HTTPException(403, "Ученик не относится к занятию")


def _validate_column_bounds(min_value: int | None, max_value: int | None) -> None:
    if (min_value is None) != (max_value is None):
        raise HTTPException(422, "min_value и max_value должны задаваться парой")
    if min_value is not None and max_value is not None and min_value > max_value:
        raise HTTPException(422, "min_value не может быть больше max_value")


@router.get("/scale")
async def get_scale(
    session: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("teacher")),
):
    min_value, max_value = await _get_scale(session, user.id)
    return {"min_value": min_value, "max_value": max_value}


@router.put("/scale")
async def put_scale(
    data: ScaleIn,
    session: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("teacher")),
):
    scale = await _upsert_scale(session, user.id, data.min_value, data.max_value)
    return {"min_value": scale.min_value, "max_value": scale.max_value}


@router.post("/columns")
async def create_column(
    data: ColumnCreate,
    session: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("teacher")),
):
    event = await _get_event_or_404(session, data.event_id)
    if not _can_manage_event(user, event):
        raise HTTPException(403, "Нет доступа к занятию")
    _validate_column_bounds(data.min_value, data.max_value)
    source_kind = data.source_kind
    assignment_id = data.assignment_id
    if source_kind == "assignment":
        if assignment_id is None:
            raise HTTPException(422, "Для assignment-колонки нужно assignment_id")
        await _ensure_assignment_access(session, user, assignment_id)
    else:
        # manual column may still keep assignment_id unset
        if assignment_id is not None:
            # allow explicit manual+assignment_id? no, keep simple
            pass
    occ = _naive_utc(data.occurrence_start)
    column = CalendarLessonGradeColumn(
        calendar_event_id=event.id,
        occurrence_start=occ,
        teacher_id=user.id,
        title=data.title.strip(),
        sort_order=data.sort_order,
        min_value=data.min_value,
        max_value=data.max_value,
        assignment_id=assignment_id,
        source_kind=source_kind,
    )
    session.add(column)
    await session.commit()
    await session.refresh(column)
    tmin, tmax = await _get_scale(session, user.id)
    return serialize_grade_column(column, tmin, tmax)


@router.patch("/columns/{column_id}")
async def patch_column(
    column_id: UUID,
    data: ColumnPatch,
    session: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("teacher")),
):
    column = await session.get(CalendarLessonGradeColumn, column_id)
    if not column:
        raise HTTPException(404, "Колонка не найдена")
    if not (is_admin(user) or column.teacher_id == user.id):
        raise HTTPException(403, "Нет доступа к колонке")

    event = await _get_event_or_404(session, column.calendar_event_id)
    if not _can_manage_event(user, event):
        raise HTTPException(403, "Нет доступа к занятию")

    if data.title is not None:
        column.title = data.title.strip()
    if data.sort_order is not None:
        column.sort_order = data.sort_order

    fields = data.model_fields_set
    if 'min_value' in fields or 'max_value' in fields:
        next_min = data.min_value if 'min_value' in fields else column.min_value
        next_max = data.max_value if 'max_value' in fields else column.max_value
        _validate_column_bounds(next_min, next_max)
        column.min_value = next_min
        column.max_value = next_max

    if data.source_kind is not None:
        column.source_kind = data.source_kind
    if 'assignment_id' in fields:
        column.assignment_id = data.assignment_id

    if column.source_kind == 'assignment':
        if column.assignment_id is None:
            raise HTTPException(422, "Для assignment-колонки нужно assignment_id")
        await _ensure_assignment_access(session, user, int(column.assignment_id))

    column.updated_at = datetime.utcnow()
    await session.commit()
    await session.refresh(column)
    tmin, tmax = await _get_scale(session, user.id)
    return serialize_grade_column(column, tmin, tmax)


@router.delete("/columns/{column_id}")
async def delete_column(
    column_id: UUID,
    session: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("teacher")),
):
    column = await session.get(CalendarLessonGradeColumn, column_id)
    if not column:
        raise HTTPException(404, "Колонка не найдена")
    if not (is_admin(user) or column.teacher_id == user.id):
        raise HTTPException(403, "Нет доступа к колонке")
    await session.delete(column)
    await session.commit()
    return {"deleted": True}


@router.put("/columns/{column_id}/cells/{student_id}")
async def upsert_manual_cell(
    column_id: UUID,
    student_id: UUID,
    data: CellUpsert,
    session: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("teacher")),
):
    column = await session.get(CalendarLessonGradeColumn, column_id)
    if not column:
        raise HTTPException(404, "Колонка не найдена")
    if not (is_admin(user) or column.teacher_id == user.id):
        raise HTTPException(403, "Нет доступа к колонке")
    if column.source_kind != "manual":
        raise HTTPException(422, "Assignment-колонка вычисляется автоматически")

    event = await _get_event_or_404(session, column.calendar_event_id)
    if not _can_manage_event(user, event):
        raise HTTPException(403, "Нет доступа к занятию")
    if not await can_access_student(session, user, student_id):
        raise HTTPException(403, "Нет доступа к ученику")
    await _ensure_student_in_event(session, event, student_id)

    tmin, tmax = await _get_scale(session, user.id)
    min_value, max_value = effective_scale(column, tmin, tmax)
    if data.value is not None and not (min_value <= data.value <= max_value):
        raise HTTPException(422, f"Оценка вне диапазона {min_value}..{max_value}")

    cell = await session.scalar(select(CalendarLessonGradeCell).where(
        CalendarLessonGradeCell.column_id == column.id,
        CalendarLessonGradeCell.student_id == student_id,
    ))
    if not cell:
        cell = CalendarLessonGradeCell(
            column_id=column.id,
            student_id=student_id,
            teacher_id=user.id,
            source="manual",
        )
        session.add(cell)
    cell.value = data.value
    cell.source = "manual"
    cell.teacher_id = user.id
    cell.updated_at = datetime.utcnow()
    await session.commit()
    await session.refresh(cell)
    return {
        "column_id": str(cell.column_id),
        "student_id": str(cell.student_id),
        "value": cell.value,
        "source": cell.source,
        "updated_at": cell.updated_at.isoformat() if cell.updated_at else None,
    }
