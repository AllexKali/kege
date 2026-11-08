"""Calendar planner: lessons and assignment milestones."""
from datetime import datetime
import uuid
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.access import is_admin
from app.api.deps import get_current_user, require_role
from app.core.database import get_db
from app.models.models import (
    Assignment,
    CalendarEvent,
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
    starts_at: datetime
    ends_at: Optional[datetime] = None
    group_id: Optional[int] = None
    student_id: Optional[uuid.UUID] = None
    meeting_url: Optional[str] = Field(None, max_length=1000)
    comment: Optional[str] = Field(None, max_length=5000)
    color: str = "blue"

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
        return self


class CalendarEventUpdate(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=200)
    starts_at: Optional[datetime] = None
    ends_at: Optional[datetime] = None
    meeting_url: Optional[str] = Field(None, max_length=1000)
    comment: Optional[str] = Field(None, max_length=5000)
    color: Optional[str] = None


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


def _event_json(event: CalendarEvent, group_name: str | None = None, student_name: str | None = None):
    return {
        "id": f"lesson-{event.id}", "event_id": event.id, "kind": "lesson",
        "title": event.title, "start_time": event.starts_at, "end_time": event.ends_at,
        "group_id": event.group_id, "group_name": group_name,
        "student_id": str(event.student_id) if event.student_id else None,
        "student_name": student_name, "meeting_url": event.meeting_url,
        "comment": event.comment, "color": event.color,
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

    event_stmt = select(CalendarEvent).where(
        CalendarEvent.starts_at < end,
        or_(CalendarEvent.ends_at.is_(None), CalendarEvent.ends_at >= start),
    )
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
    event_items = [_event_json(e, group_names.get(e.group_id), student_names.get(e.student_id)) for e in events]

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
            "group_name": assignment_group_names.get(assignment.group_id),
            "student_id": str(assignment.student_id) if assignment.student_id else None,
            "student_name": assignment_student_names.get(assignment.student_id), "meeting_url": None,
            "comment": None, "color": "violet" if assignment.mode == "exam" else "teal",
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
        title=data.title, starts_at=data.starts_at, ends_at=data.ends_at,
        meeting_url=data.meeting_url, comment=data.comment, color=data.color,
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
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    event = await session.get(CalendarEvent, event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="Событие не найдено")
    if not is_admin(current_user) and event.created_by != current_user.id:
        raise HTTPException(status_code=403, detail="Нет доступа к событию")
    fields = data.model_fields_set
    if ("title" in fields and data.title is None) or ("starts_at" in fields and data.starts_at is None):
        raise HTTPException(status_code=422, detail="Название и время начала обязательны")
    for field in ("title", "starts_at", "ends_at", "meeting_url", "comment", "color"):
        if field in fields:
            setattr(event, field, getattr(data, field))
    if event.ends_at and event.ends_at <= event.starts_at:
        raise HTTPException(status_code=400, detail="Окончание должно быть позже начала")
    if event.color not in _COLORS:
        raise HTTPException(status_code=400, detail="Недопустимый цвет события")
    if event.meeting_url and not event.meeting_url.startswith(("https://", "http://")):
        raise HTTPException(status_code=400, detail="Ссылка должна начинаться с http:// или https://")
    await session.commit()
    await session.refresh(event)
    group = await session.get(Group, event.group_id) if event.group_id else None
    student = await session.get(User, event.student_id) if event.student_id else None
    return _event_json(event, group.name if group else None, student.username if student else None)


@router.delete("/events/{event_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_calendar_event(
    event_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    event = await session.get(CalendarEvent, event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="Событие не найдено")
    if not is_admin(current_user) and event.created_by != current_user.id:
        raise HTTPException(status_code=403, detail="Нет доступа к событию")
    await session.delete(event)
    await session.commit()
