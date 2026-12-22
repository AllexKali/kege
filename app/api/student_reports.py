"""Индивидуальный журнал и публичные отчёты для родителя."""
import hashlib
import secrets
from datetime import date, datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.access import can_access_student, is_admin
from app.api.deps import get_current_user, require_role
from app.core.database import get_db
from app.models.models import (
    Assignment, CalendarEvent, CalendarEventOverride, CalendarHomework, CalendarLessonRecord, Group,
    ParentMessage, StudentReport, StudentReportSnapshot, TeacherGradeScale,
    TestAttempt, TestTemplateTask, User, group_students,
)
from app.services.attempt_finalizer import finalize_expired_attempts
from app.services.student_report import build_journal, create_snapshot, payload_hash
from app.services.attempt_scoring import effective_attempt_score, load_graded_scores_by_attempt
from app.services.homework_stats import (
    journal_attempt_fields,
    load_last_physical_attempts,
    load_last_stat_eligible_attempts,
    load_solved_task_ids,
)
from app.services.journal_grade_columns import build_grade_columns_payload
from app.services.stat_eligibility import normalize_mode
from app.api.calendar import _event_occurrences, _occurrence_index

router = APIRouter(prefix="/api/v1", tags=["Student journal and reports"])
public_router = APIRouter(prefix="/api/v1/public/reports", tags=["Public reports"])
_public_hits: dict[str, list[datetime]] = {}
_SECTIONS = {"results", "task_numbers", "dynamics", "homework", "durations",
             "attendance", "lesson_work", "lesson_grades", "parent_message"}


def generate_report_token() -> str:
    return secrets.token_urlsafe(32)


def hash_report_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def public_report_headers() -> dict[str, str]:
    return {"Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow",
            "Referrer-Policy": "no-referrer"}


class ScaleIn(BaseModel):
    min_value: int = Field(1, ge=0, le=100)
    max_value: int = Field(5, ge=1, le=100)


class LessonRecordIn(BaseModel):
    occurrence_start: datetime
    attendance: str = Field("not_marked", pattern="^(present|absent|late|excused|sick|not_marked)$")
    grade: int | None = Field(None, ge=0, le=100)


class MessageIn(BaseModel):
    content: str = Field(..., max_length=50000)


class ReportIn(BaseModel):
    period_from: date | None = None
    period_to: date | None = None
    expires_at: datetime | None = None
    sections_visibility: dict[str, bool] = {}

    @field_validator("sections_visibility")
    @classmethod
    def validate_sections(cls, value):
        unknown = set(value) - _SECTIONS
        if unknown:
            raise ValueError("Неизвестный раздел отчёта")
        return value

    @field_validator("expires_at")
    @classmethod
    def normalize_expiry(cls, value):
        if value is None:
            return value
        if value.tzinfo is not None:
            value = value.astimezone(timezone.utc).replace(tzinfo=None)
        if value <= datetime.utcnow():
            raise ValueError("Срок действия должен быть в будущем")
        return value


async def _allowed(session, user, student_id):
    if not await can_access_student(session, user, student_id):
        raise HTTPException(403, "Нет доступа к ученику")


async def _context_teacher(session, actor: User, student_id: UUID) -> UUID:
    """Учительский контекст журнала; admin использует создателя ученика."""
    if not is_admin(actor):
        return actor.id
    student = await session.get(User, student_id)
    return student.created_by_id if student and student.created_by_id else actor.id


async def _owned_report(session, user, student_id, report_id):
    report = await session.scalar(select(StudentReport).where(
        StudentReport.id == report_id, StudentReport.student_id == student_id))
    if not report:
        raise HTTPException(404, "Отчёт не найден")
    if not is_admin(user) and report.created_by_id != user.id:
        raise HTTPException(403, "Нет доступа к отчёту")
    return report


@router.get("/students/{student_id}/journal")
async def journal(student_id: UUID, date_from: date | None = None, date_to: date | None = None,
                  session: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    await _allowed(session, user, student_id)
    date_to = date_to or datetime.utcnow().date()
    # Включительный период: последние 30 календарных дней включают date_to.
    date_from = date_from or (date_to - timedelta(days=29))
    teacher_id = await _context_teacher(session, user, student_id)
    return await build_journal(session, student_id, date_from, date_to, teacher_id)


@router.get("/students/{student_id}/journal/table")
async def journal_table(
    student_id: UUID,
    date_from: date | None = None,
    date_to: date | None = None,
    session: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("teacher")),
):
    await _allowed(session, user, student_id)
    date_to = date_to or datetime.utcnow().date()
    date_from = date_from or (date_to - timedelta(days=29))
    if date_from > date_to:
        raise HTTPException(422, "Некорректный период")
    start = datetime.combine(date_from, datetime.min.time())
    end = datetime.combine(date_to + timedelta(days=1), datetime.min.time())
    teacher_id = await _context_teacher(session, user, student_id)

    # Groups the student belongs to (for group lessons).
    group_ids = [gid for (gid,) in (await session.execute(
        select(group_students.c.group_id).where(group_students.c.student_id == student_id)
    )).all()]

    event_filters = [CalendarEvent.student_id == student_id]
    if group_ids:
        event_filters.append(CalendarEvent.group_id.in_(group_ids))
    events_stmt = select(CalendarEvent).where(or_(*event_filters))
    if not is_admin(user):
        # Teacher sees only own individual lessons and lessons of groups they own.
        own_group_ids = [gid for (gid,) in (await session.execute(
            select(Group.id).where(Group.teacher_id == user.id, Group.id.in_(group_ids))
        )).all()] if group_ids else []
        access_filters = [CalendarEvent.created_by == user.id]
        if own_group_ids:
            access_filters.append(CalendarEvent.group_id.in_(own_group_ids))
        events_stmt = events_stmt.where(or_(*access_filters))
    events = (await session.execute(events_stmt.order_by(CalendarEvent.starts_at))).scalars().all()
    event_ids = [e.id for e in events]

    overrides_by_event: dict[int, dict[datetime, CalendarEventOverride]] = {}
    if event_ids:
        overrides = (await session.execute(
            select(CalendarEventOverride).where(CalendarEventOverride.event_id.in_(event_ids))
        )).scalars().all()
        for ov in overrides:
            overrides_by_event.setdefault(ov.event_id, {})[ov.occurrence_start] = ov

    lessons: list[dict] = []
    for event in events:
        for occurrence_start, occurrence_end in _event_occurrences(event, start, end):
            ov = overrides_by_event.get(event.id, {}).get(occurrence_start)
            if ov and ov.is_cancelled:
                continue
            actual_start = ov.starts_at if ov and ov.starts_at is not None else occurrence_start
            actual_end = ov.ends_at if ov and ov.ends_at is not None else occurrence_end
            title = (ov.title if ov and ov.title is not None else event.title) or event.event_type
            lessons.append({
                "event_id": event.id,
                "occurrence_start": actual_start.isoformat(),
                "original_occurrence_start": occurrence_start.isoformat(),
                "ends_at": actual_end.isoformat() if actual_end else None,
                "title": title,
                "event_type": event.event_type,
                "group_id": event.group_id,
                "student_id": str(event.student_id) if event.student_id else None,
            })
    lessons.sort(key=lambda x: x["occurrence_start"])
    lesson_keys = {(l["event_id"], l["original_occurrence_start"]) for l in lessons}

    records: list[dict] = []
    if event_ids:
        rows = (await session.execute(
            select(CalendarLessonRecord).where(
                CalendarLessonRecord.calendar_event_id.in_(event_ids),
                CalendarLessonRecord.student_id == student_id,
            )
        )).scalars().all()
        for row in rows:
            key = (row.calendar_event_id, row.occurrence_start.isoformat())
            if key not in lesson_keys:
                continue
            records.append({
                "student_id": str(row.student_id),
                "calendar_event_id": row.calendar_event_id,
                "occurrence_start": row.occurrence_start.isoformat(),
                "attendance": row.attendance,
                "grade": row.grade,
            })

    homework: list[dict] = []
    homework_status: list[dict] = []
    if event_ids:
        hw_rows = (await session.execute(
            select(CalendarHomework).where(CalendarHomework.event_id.in_(event_ids)).order_by(CalendarHomework.sort_order, CalendarHomework.id)
        )).scalars().all()
        active_homework: list[CalendarHomework] = []
        for hw in hw_rows:
            key = (hw.event_id, hw.occurrence_start.isoformat())
            if key not in lesson_keys:
                continue
            homework.append({
                "id": hw.id,
                "event_id": hw.event_id,
                "occurrence_start": hw.occurrence_start.isoformat(),
                "assignment_id": hw.assignment_id,
                "variant_id": hw.variant_id,
                "title": hw.title,
            })
            if hw.assignment_id:
                active_homework.append(hw)

        assignment_ids = sorted({hw.assignment_id for hw in active_homework if hw.assignment_id is not None})
        assignments_by_id: dict[int, Assignment] = {}
        total_tasks_by_template: dict[int, int] = {}
        if assignment_ids:
            assignments = (await session.execute(
                select(Assignment).where(Assignment.id.in_(assignment_ids))
            )).scalars().all()
            assignments_by_id = {a.id: a for a in assignments}
            template_ids = {a.test_template_id for a in assignments}
            if template_ids:
                total_rows = (await session.execute(
                    select(TestTemplateTask.test_template_id, func.count())
                    .where(TestTemplateTask.test_template_id.in_(template_ids))
                    .group_by(TestTemplateTask.test_template_id)
                )).all()
                total_tasks_by_template = {tid: int(cnt) for tid, cnt in total_rows}

        last_eligible = await load_last_stat_eligible_attempts(session, assignment_ids, [student_id])
        last_physical = await load_last_physical_attempts(session, assignment_ids, [student_id])
        selected_attempt_ids = [a.id for a in last_eligible.values()]
        solved_task_ids = await load_solved_task_ids(session, selected_attempt_ids)
        graded_scores = await load_graded_scores_by_attempt(
            session,
            [a.id for a in last_eligible.values() if a.finished_at is None],
        )

        for hw in active_homework:
            assignment = assignments_by_id.get(hw.assignment_id)
            if not assignment:
                continue
            total_tasks = total_tasks_by_template.get(assignment.test_template_id, 0)
            mode = normalize_mode(assignment.mode)
            attempt = last_eligible.get((assignment.id, student_id))
            physical_attempt = last_physical.get((assignment.id, student_id))
            solved_tasks = len(solved_task_ids.get(attempt.id, ())) if attempt else 0
            submitted = False
            on_time = False
            if attempt:
                due = hw.occurrence_start
                completed = total_tasks > 0 and solved_tasks >= total_tasks
                submitted = completed
                on_time = (attempt.finished_at <= due if attempt.finished_at else True) if completed else False
            attempt_fields = journal_attempt_fields(physical_attempt, mode)
            homework_status.append({
                "homework_id": hw.id,
                "student_id": str(student_id),
                "total_tasks": int(total_tasks),
                "solved_tasks": int(solved_tasks),
                "submitted": submitted,
                "on_time": on_time,
                "score": effective_attempt_score(attempt, mode, graded_scores.get(attempt.id)) if attempt is not None else None,
                **attempt_fields,
            })

    scale = await session.scalar(select(TeacherGradeScale).where(TeacherGradeScale.teacher_id == teacher_id))
    scale_min = scale.min_value if scale else 1
    scale_max = scale.max_value if scale else 5
    lesson_dt_keys = {(int(l["event_id"]), datetime.fromisoformat(l["original_occurrence_start"])) for l in lessons}
    grade_payload = await build_grade_columns_payload(session, lesson_dt_keys, [student_id], scale_min, scale_max)

    student = await session.get(User, student_id)
    return {
        "student": {
            "id": str(student_id),
            "username": student.username if student else None,
            "display_name": student.username if student else str(student_id),
        },
        "period_from": date_from.isoformat(),
        "period_to": date_to.isoformat(),
        "scale": {"min_value": scale_min, "max_value": scale_max},
        "lessons": lessons,
        "records": records,
        "homework": homework,
        "homework_status": homework_status,
        **grade_payload,
    }


@router.put("/students/{student_id}/journal/scale")
async def set_scale(student_id: UUID, data: ScaleIn, session=Depends(get_db),
                     user: User = Depends(require_role("teacher"))):
    await _allowed(session, user, student_id)
    if data.min_value >= data.max_value:
        raise HTTPException(422, "Минимум должен быть меньше максимума")
    teacher_id = await _context_teacher(session, user, student_id)
    scale = await session.scalar(select(TeacherGradeScale).where(TeacherGradeScale.teacher_id == teacher_id))
    if not scale:
        scale = TeacherGradeScale(teacher_id=teacher_id)
        session.add(scale)
    scale.min_value, scale.max_value = data.min_value, data.max_value
    await session.commit()
    return {"min_value": scale.min_value, "max_value": scale.max_value}


@router.put("/students/{student_id}/journal/lessons/{event_id}")
async def set_lesson(student_id: UUID, event_id: int, data: LessonRecordIn, session=Depends(get_db),
                     user: User = Depends(require_role("teacher"))):
    await _allowed(session, user, student_id)
    event = await session.get(CalendarEvent, event_id)
    if not event or (not is_admin(user) and event.created_by != user.id):
        raise HTTPException(404, "Занятие не найдено")
    in_group = False
    if event.group_id is not None:
        in_group = (await session.scalar(select(exists().where(
            group_students.c.group_id == event.group_id,
            group_students.c.student_id == student_id,
        )))) or False
    if event.student_id != student_id and not in_group:
        raise HTTPException(403, "Занятие не относится к ученику")
    occurrence = data.occurrence_start
    if occurrence.tzinfo is not None:
        occurrence = occurrence.astimezone(timezone.utc).replace(tzinfo=None)
    if _occurrence_index(event, occurrence) is None:
        raise HTTPException(422, "Указанное время не является вхождением занятия")
    override = await session.scalar(select(CalendarEventOverride).where(
        CalendarEventOverride.event_id == event_id,
        CalendarEventOverride.occurrence_start == occurrence))
    if override and override.is_cancelled:
        raise HTTPException(422, "Занятие отменено")
    teacher_id = await _context_teacher(session, user, student_id)
    scale = await session.scalar(select(TeacherGradeScale).where(TeacherGradeScale.teacher_id == teacher_id))
    minimum, maximum = (scale.min_value, scale.max_value) if scale else (1, 5)
    if data.grade is not None and not minimum <= data.grade <= maximum:
        raise HTTPException(422, "Оценка вне границ шкалы")
    record = await session.scalar(select(CalendarLessonRecord).where(
        CalendarLessonRecord.calendar_event_id == event_id,
        CalendarLessonRecord.occurrence_start == occurrence,
        CalendarLessonRecord.student_id == student_id))
    if not record:
        record = CalendarLessonRecord(calendar_event_id=event_id, occurrence_start=occurrence,
                                      student_id=student_id, teacher_id=teacher_id)
        session.add(record)
    record.attendance, record.grade = data.attendance, data.grade
    await session.commit()
    return {"id": str(record.id), "attendance": record.attendance, "grade": record.grade}


@router.put("/students/{student_id}/journal/message")
async def set_message(student_id: UUID, data: MessageIn, session=Depends(get_db),
                      user: User = Depends(require_role("teacher"))):
    await _allowed(session, user, student_id)
    teacher_id = await _context_teacher(session, user, student_id)
    message = await session.scalar(select(ParentMessage).where(
        ParentMessage.student_id == student_id, ParentMessage.teacher_id == teacher_id))
    if not message:
        message = ParentMessage(student_id=student_id, teacher_id=teacher_id, content=data.content)
        session.add(message)
    else:
        message.content = data.content
    await session.commit()
    return {"content": message.content, "updated_at": message.updated_at}


@router.get("/students/{student_id}/reports")
async def reports(student_id: UUID, session=Depends(get_db),
                  user: User = Depends(require_role("teacher"))):
    await _allowed(session, user, student_id)
    query = (
        select(StudentReport)
        .where(
            StudentReport.student_id == student_id,
            StudentReport.hidden_at.is_(None),
        )
        .order_by(StudentReport.created_at.desc())
    )
    if not is_admin(user):
        query = query.where(StudentReport.created_by_id == user.id)
    rows = (await session.execute(query)).scalars().all()
    return [{
        "id": str(r.id),
        "period_from": r.period_from,
        "period_to": r.period_to,
        "expires_at": r.expires_at,
        "revoked_at": r.revoked_at,
        "hidden_at": r.hidden_at,
        "sections_visibility": r.sections_visibility or {},
        "created_at": r.created_at,
    } for r in rows]


@router.post("/students/{student_id}/reports")
async def create_report(student_id: UUID, data: ReportIn, session=Depends(get_db),
                        user: User = Depends(require_role("teacher"))):
    await _allowed(session, user, student_id)
    to = data.period_to or datetime.utcnow().date()
    # Включительный период: default 30 календарных дат, однодневный допустим.
    frm = data.period_from or (to - timedelta(days=29))
    if frm > to:
        raise HTTPException(422, "Некорректный период")
    unknown = set(data.sections_visibility) - _SECTIONS
    if unknown:
        raise HTTPException(422, "Неизвестный раздел отчёта")
    teacher_id = await _context_teacher(session, user, student_id)
    # Финализатор коммитит свои изменения. Он вызывается до report, поэтому
    # report и snapshot ниже всегда входят в одну общую транзакцию.
    await finalize_expired_attempts(session, student_ids=[student_id])
    token = generate_report_token()
    report = StudentReport(
        student_id=student_id, created_by_id=user.id, period_from=frm, period_to=to,
        sections_visibility=data.sections_visibility,
        token_hash=hash_report_token(token), expires_at=data.expires_at)
    session.add(report)
    await session.flush()
    payload = await create_snapshot(session, report, teacher_id=teacher_id)
    session.add(StudentReportSnapshot(report_id=report.id, payload=payload,
                                      payload_sha256=payload_hash(payload)))
    await session.commit()
    return {"id": str(report.id), "token": token, "expires_at": report.expires_at}


@router.post("/students/{student_id}/reports/{report_id}/revoke")
async def revoke_report(student_id: UUID, report_id: UUID, session=Depends(get_db),
                        user: User = Depends(require_role("teacher"))):
    await _allowed(session, user, student_id)
    report = await _owned_report(session, user, student_id, report_id)
    if report.revoked_at is None:
        report.revoked_at = datetime.utcnow()
    await session.commit()
    return {"revoked_at": report.revoked_at}


@router.post("/students/{student_id}/reports/{report_id}/hide")
async def hide_report(student_id: UUID, report_id: UUID, session=Depends(get_db),
                      user: User = Depends(require_role("teacher"))):
    await _allowed(session, user, student_id)
    report = await _owned_report(session, user, student_id, report_id)
    if report.hidden_at is None:
        report.hidden_at = datetime.utcnow()
    await session.commit()
    return {"hidden_at": report.hidden_at}


@public_router.get("/{token}")
async def public_report(token: str, request: Request, session=Depends(get_db)):
    now = datetime.utcnow()
    client = request.client.host if request.client else "unknown"
    key = f"{client}:reports"
    cutoff = now - timedelta(minutes=1)
    for old_key in list(_public_hits):
        _public_hits[old_key] = [hit for hit in _public_hits[old_key] if hit >= cutoff]
        if not _public_hits[old_key]:
            del _public_hits[old_key]
    hits = [x for x in _public_hits.get(key, []) if now - x < timedelta(minutes=1)]
    if len(hits) >= 60:
        return JSONResponse({"detail": "Слишком много запросов"}, status_code=429,
                            headers=public_report_headers())
    hits.append(now)
    _public_hits[key] = hits
    headers = public_report_headers()
    digest = hash_report_token(token)
    try:
        report = await session.scalar(select(StudentReport).where(StudentReport.token_hash == digest))
    except Exception:
        return JSONResponse({"detail": "Ошибка получения отчёта"}, status_code=500, headers=headers)
    if not report or report.revoked_at is not None or (
        report.expires_at is not None and report.expires_at <= now
    ):
        return JSONResponse({"detail": "Отчёт не найден"}, status_code=404, headers=headers)
    try:
        snapshot = await session.get(StudentReportSnapshot, report.id)
    except Exception:
        return JSONResponse({"detail": "Ошибка получения отчёта"}, status_code=500, headers=headers)
    if snapshot is None:
        return JSONResponse({"detail": "Ошибка получения отчёта"}, status_code=500, headers=headers)
    return JSONResponse(snapshot.payload, headers=headers)
