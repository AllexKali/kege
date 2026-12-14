"""Сбор индивидуального журнала и неизменяемого снимка отчёта."""
import hashlib
import json
from datetime import date, datetime, timedelta
from uuid import UUID

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import (
    Assignment, CalendarEvent, CalendarHomework, CalendarLessonRecord, Group,
    ParentMessage, StudentAnswer, StudentReport, Task, TestAttempt, TestTemplate,
    TestTemplateTask, TeacherGradeScale, User, group_students,
)
from app.services.attempt_finalizer import finalize_expired_attempts


async def build_journal(
    session: AsyncSession, student_id: UUID, date_from: date, date_to: date,
    teacher_id: UUID | None = None, *, finalize: bool = True,
) -> dict:
    """Собирает рассчитанные значения журнала в naive UTC периоде."""
    if finalize:
        # Важно: финализация вызывается до создания StudentReport. Сервис
        # финализатора коммитит собственную пачку, поэтому после неё snapshot
        # создаётся уже в отдельной, но атомарной транзакции с report.
        await finalize_expired_attempts(session, student_ids=[student_id])
    start = datetime.combine(date_from, datetime.min.time())
    # date_to — включительная дата API; внутри журнал работает с полуинтервалом
    # [date_from, date_to + 1 день), чтобы сегодняшние данные не терялись.
    end = datetime.combine(date_to + timedelta(days=1), datetime.min.time())
    attempts = (await session.execute(
        select(TestAttempt, Assignment, TestTemplate)
        .join(Assignment, Assignment.id == TestAttempt.assignment_id, isouter=True)
        .join(TestTemplate, TestTemplate.id == TestAttempt.test_template_id)
        .where(TestAttempt.student_id == student_id, TestAttempt.started_at >= start,
               TestAttempt.started_at < end)
        .order_by(TestAttempt.started_at)
    )).all()

    results, durations, dynamic = [], [], []
    for attempt, assignment, variant in attempts:
        item = {
            "attempt_id": str(attempt.id), "assignment_id": attempt.assignment_id,
            "date": attempt.started_at.date().isoformat(), "subject": variant.subject,
            "variant": {"id": variant.id, "title": variant.title},
            "score": attempt.score, "finished": attempt.finished_at is not None,
        }
        results.append(item)
        if attempt.finished_at is not None:
            seconds = (attempt.finished_at - attempt.started_at).total_seconds()
            durations.append({"attempt_id": str(attempt.id), "seconds": seconds})
            dynamic.append({"date": item["date"], "score": attempt.score})

    answer_rows = (await session.execute(
        select(StudentAnswer, TestAttempt, Task)
        .join(TestAttempt, TestAttempt.id == StudentAnswer.attempt_id)
        .join(Task, Task.id == StudentAnswer.task_id)
        .where(TestAttempt.student_id == student_id, TestAttempt.started_at >= start,
               TestAttempt.started_at < end)
    )).all()
    task_numbers: dict[int, dict] = {}
    for answer, attempt, task in answer_rows:
        row = task_numbers.setdefault(task.number, {"number": task.number, "solved": 0, "correct": 0, "total": 0})
        row["total"] += 1
        if answer.user_answer:
            row["solved"] += 1
        if answer.is_correct:
            row["correct"] += 1
    for row in task_numbers.values():
        row["correct_share"] = row["correct"] / row["solved"] if row["solved"] else 0

    records_stmt = select(CalendarLessonRecord).where(
        CalendarLessonRecord.student_id == student_id,
        CalendarLessonRecord.occurrence_start >= start,
        CalendarLessonRecord.occurrence_start < end,
    )
    if teacher_id:
        records_stmt = records_stmt.where(CalendarLessonRecord.teacher_id == teacher_id)
    records = (await session.execute(records_stmt.order_by(CalendarLessonRecord.occurrence_start))).scalars().all()
    attendance = [{
        "calendar_event_id": r.calendar_event_id, "occurrence_start": r.occurrence_start.isoformat(),
        "attendance": r.attendance, "grade": r.grade,
    } for r in records]
    context_teacher = teacher_id or (records[0].teacher_id if records else None)
    scale = await session.scalar(select(TeacherGradeScale).where(TeacherGradeScale.teacher_id == context_teacher)) if context_teacher else None
    message = await session.scalar(select(ParentMessage).where(
        ParentMessage.student_id == student_id,
        *( [ParentMessage.teacher_id == context_teacher] if context_teacher else [] ),
    ).order_by(ParentMessage.updated_at.desc()))

    homework = []
    student_group = exists(
        select(group_students.c.group_id).where(
            group_students.c.group_id == CalendarEvent.group_id,
            group_students.c.student_id == student_id,
        )
    )
    homework_rows = (await session.execute(
        select(CalendarHomework, Assignment, TestAttempt)
        .join(CalendarEvent, CalendarEvent.id == CalendarHomework.event_id)
        .join(Assignment, Assignment.id == CalendarHomework.assignment_id, isouter=True)
        .join(TestAttempt, and_(TestAttempt.assignment_id == Assignment.id,
                                TestAttempt.student_id == student_id), isouter=True)
        .where(
            CalendarHomework.occurrence_start >= start,
            CalendarHomework.occurrence_start < end,
            or_(
                CalendarEvent.student_id == student_id,
                student_group,
                CalendarEvent.created_by == teacher_id if teacher_id else False,
            ),
        )
        .order_by(
            CalendarHomework.id,
            TestAttempt.finished_at.desc().nullslast(),
            TestAttempt.started_at.desc(),
        )
    )).all()
    seen_homework = set()
    for hw, assignment, attempt in homework_rows:
        if hw.id in seen_homework:
            continue
        seen_homework.add(hw.id)
        submitted = attempt is not None and attempt.finished_at is not None
        deadline = assignment.deadline if assignment else None
        homework.append({
            "id": hw.id, "occurrence_start": hw.occurrence_start.isoformat(),
            "assigned": True, "submitted": submitted,
            "on_time": submitted and (deadline is None or attempt.finished_at <= deadline),
            "score": attempt.score if attempt else None,
        })
    student = await session.get(User, student_id)
    return {
        "student": {
            "id": str(student_id),
            "username": student.username if student else None,
            "display_name": student.username if student else str(student_id),
        },
        "results": results, "task_numbers": list(task_numbers.values()),
        "dynamics": dynamic, "homework": homework, "durations": durations,
        "attendance": attendance,
        "lesson_work": {"records": attendance, "scale": {"min": scale.min_value, "max": scale.max_value} if scale else {"min": 1, "max": 5}},
        "parent_message": message.content if message else None,
    }


async def create_snapshot(session: AsyncSession, report: StudentReport, *, teacher_id: UUID | None = None) -> dict:
    teacher_id = teacher_id or report.created_by_id
    previous_from = report.period_from - (report.period_to - report.period_from)
    current = await build_journal(session, report.student_id, report.period_from, report.period_to, teacher_id, finalize=False)
    previous = await build_journal(
        session, report.student_id, previous_from,
        report.period_from - timedelta(days=1), teacher_id, finalize=False,
    )
    return build_snapshot_payload(
        report, current, previous, previous_from,
    )


def build_snapshot_payload(report: StudentReport, current: dict, previous: dict,
                           previous_from: date) -> dict:
    """Формирует payload без доступа к БД; удобно проверять отдельно."""
    visibility = report.sections_visibility or {}
    selected = {name for name in (
        "results", "task_numbers", "dynamics", "homework", "durations",
        "attendance", "lesson_work", "parent_message",
    ) if visibility.get(name, False)}
    payload = {
        "student": current.get("student", {"id": str(report.student_id)}),
        "period": {"from": report.period_from.isoformat(), "to": report.period_to.isoformat()},
        "comparison_period": {
            "from": previous_from.isoformat(),
            "to": (report.period_from - timedelta(days=1)).isoformat(),
        },
        "generated_at": datetime.utcnow().isoformat(),
        "visibility": {name: name in selected for name in (
            "results", "task_numbers", "dynamics", "homework", "durations",
            "attendance", "lesson_work", "parent_message",
        )},
    }
    for name in selected:
        payload[name] = current[name]
    payload["comparison"] = {name: previous[name] for name in selected}
    if "lesson_work" in selected:
        payload["scale"] = current["lesson_work"]["scale"]
    return payload


def payload_hash(payload: dict) -> str:
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
