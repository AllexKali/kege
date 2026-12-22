"""Сбор индивидуального журнала и неизменяемого снимка отчёта."""
import hashlib
import json
from datetime import date, datetime, timedelta
from uuid import UUID

from sqlalchemy import exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import (
    Assignment, CalendarEvent, CalendarHomework, CalendarLessonGradeColumn, CalendarLessonRecord, Group,
    ParentMessage, StudentAnswer, StudentReport, Task, TestAttempt, TestTemplate,
    TestTemplateTask, TeacherGradeScale, User, group_students,
)
from app.core.grading import STATUS_AWAITING_REVIEW
from app.services.answer_content import (
    answer_has_content,
    fetch_answer_attachment_flags,
)
from app.services.attempt_finalizer import finalize_expired_attempts
from app.services.attempt_scoring import (
    effective_attempt_score,
    graded_score_from_answers,
    load_graded_scores_by_attempt,
)
from app.services.homework_stats import (
    journal_attempt_fields,
    load_last_physical_attempts,
    load_last_stat_eligible_attempts,
    load_solved_task_ids,
)
from app.services.stat_eligibility import (
    attempt_is_live_only,
    attempt_is_stat_eligible,
    normalize_mode,
    stat_eligible_sql,
)
from app.services.journal_grade_columns import build_grade_columns_payload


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

    answer_rows = (await session.execute(
        select(StudentAnswer, TestAttempt, Task)
        .join(TestAttempt, TestAttempt.id == StudentAnswer.attempt_id)
        .join(Task, Task.id == StudentAnswer.task_id)
        .outerjoin(Assignment, Assignment.id == TestAttempt.assignment_id)
        .where(
            TestAttempt.student_id == student_id,
            TestAttempt.started_at >= start,
            TestAttempt.started_at < end,
            stat_eligible_sql(
                TestAttempt, func.coalesce(Assignment.mode, "exam")
            ),
        )
    )).all()
    answer_attachment_flags = await fetch_answer_attachment_flags(
        session, [answer.id for answer, _, _ in answer_rows]
    )
    answers_by_attempt: dict[UUID, list[StudentAnswer]] = {}
    for answer, answer_attempt, _task in answer_rows:
        answers_by_attempt.setdefault(answer_attempt.id, []).append(answer)
    # Незавершённый trainer-черновик: attempt.score может быть не обновлён
    # после PUT /answers, поэтому балл выводим из graded StudentAnswer.points.
    graded_scores_by_attempt = {
        attempt.id: graded_score_from_answers(
            answers_by_attempt.get(attempt.id, []),
            answer_attachment_flags,
        )
        for attempt, _assignment, _variant in attempts
        if attempt.finished_at is None
    }

    results, durations, dynamic = [], [], []
    for attempt, assignment, variant in attempts:
        mode = normalize_mode(assignment.mode if assignment is not None else None)
        eligible = attempt_is_stat_eligible(attempt.finished_at, mode)
        score = effective_attempt_score(
            attempt, mode, graded_scores_by_attempt.get(attempt.id)
        )
        item = {
            "attempt_id": str(attempt.id), "assignment_id": attempt.assignment_id,
            "date": attempt.started_at.date().isoformat(), "subject": variant.subject,
            "variant": {"id": variant.id, "title": variant.title},
            # Live-only контроль не выдаём как итоговый балл; trainer-черновик
            # участвует в статистике.
            "score": score,
            "finished": attempt.finished_at is not None,
            "is_finished": attempt.finished_at is not None,
            "mode": mode,
            "status": "finished" if attempt.finished_at is not None else "in_progress",
            "is_draft": attempt.finished_at is None,
            "stat_eligible": eligible,
            "is_live_only": attempt_is_live_only(attempt.finished_at, mode),
        }
        results.append(item)
        # Длительность — только по физически завершённым попыткам.
        if attempt.finished_at is not None:
            seconds = (attempt.finished_at - attempt.started_at).total_seconds()
            durations.append({"attempt_id": str(attempt.id), "seconds": seconds})
        if eligible:
            dynamic.append({
                "date": item["date"],
                "score": score,
                "attempt_id": str(attempt.id),
                "mode": mode,
                "finished": attempt.finished_at is not None,
                "is_finished": attempt.finished_at is not None,
                "status": item["status"],
                "stat_eligible": True,
            })

    task_numbers: dict[int, dict] = {}
    for answer, attempt, task in answer_rows:
        row = task_numbers.setdefault(task.number, {
            "number": task.number, "solved": 0, "correct": 0, "total": 0,
            "pending_count": 0,
        })
        has_content = answer_has_content(
            answer, has_attachments=answer.id in answer_attachment_flags
        )
        if answer.status == STATUS_AWAITING_REVIEW:
            # Pending — отдельный статус, не ошибка и не graded-знаменатель;
            # пустой черновик на проверке не считается ожидающим проверки.
            if has_content:
                row["pending_count"] += 1
            continue
        row["total"] += 1
        if has_content:
            row["solved"] += 1
        if answer.is_correct:
            row["correct"] += 1
    for row in task_numbers.values():
        # Доля верных от всех встреченных заданий этого номера (а не от решённых),
        # иначе 2 верных из 2 решённых выглядят как 100% при 20 назначенных.
        row["correct_share"] = row["correct"] / row["total"] if row["total"] else 0

    # Сколько заданий каждого типа/номера решалось в каждую дату.
    task_activity: dict[tuple[str, int, str], dict] = {}
    for answer, attempt, task in answer_rows:
        day = attempt.started_at.date().isoformat()
        key = (day, task.number, task.answer_type)
        row = task_activity.setdefault(key, {
            "date": day, "number": task.number, "answer_type": task.answer_type,
            "solved": 0, "correct": 0, "total": 0, "pending_count": 0,
        })
        has_content = answer_has_content(
            answer, has_attachments=answer.id in answer_attachment_flags
        )
        if answer.status == STATUS_AWAITING_REVIEW:
            if has_content:
                row["pending_count"] += 1
            continue
        row["total"] += 1
        if has_content:
            row["solved"] += 1
        if answer.is_correct:
            row["correct"] += 1
    task_activity_rows = sorted(task_activity.values(), key=lambda r: (r["date"], r["number"], r["answer_type"]))

    # Дневная динамика по всем попыткам периода (включая незавершённые/live-only).
    # Отдельно от task_numbers/task_activity, которые считаются только по stat-eligible.
    daily_rows = (await session.execute(
        select(StudentAnswer, TestAttempt)
        .join(TestAttempt, TestAttempt.id == StudentAnswer.attempt_id)
        .where(
            TestAttempt.student_id == student_id,
            TestAttempt.started_at >= start,
            TestAttempt.started_at < end,
        )
    )).all()
    daily_attachment_flags = await fetch_answer_attachment_flags(
        session, [answer.id for answer, _attempt in daily_rows]
    )
    # Считаем по каждой паре (attempt_id, task_id), не дедуплицируем между попытками.
    seen_pairs: set[tuple] = set()
    daily_dynamics_map: dict[str, dict[str, int]] = {}
    for answer, answer_attempt in daily_rows:
        pair = (answer.attempt_id, answer.task_id)
        if pair in seen_pairs:
            # На случай дублей в данных сохраняем первое встреченное значение.
            continue
        seen_pairs.add(pair)
        has_content = answer_has_content(
            answer, has_attachments=answer.id in daily_attachment_flags
        )
        if not has_content:
            continue
        day = answer_attempt.started_at.date().isoformat()
        row = daily_dynamics_map.setdefault(
            day, {"date": day, "tasks_solved": 0, "tasks_correct": 0}
        )
        row["tasks_solved"] += 1
        if answer.status == "correct":
            row["tasks_correct"] += 1
    daily_dynamics = [daily_dynamics_map[day] for day in sorted(daily_dynamics_map)]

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
        select(CalendarHomework, Assignment)
        .join(CalendarEvent, CalendarEvent.id == CalendarHomework.event_id)
        .join(Assignment, Assignment.id == CalendarHomework.assignment_id, isouter=True)
        .where(
            CalendarHomework.occurrence_start >= start,
            CalendarHomework.occurrence_start < end,
            or_(
                CalendarEvent.student_id == student_id,
                student_group,
            ),
        )
        .order_by(CalendarHomework.id)
    )).all()
    homework_assignment_ids = sorted({
        row[1].id for row in homework_rows if row[1] is not None
    })
    # Общая с групповым журналом mode-aware логика: trainer-черновик с
    # сохранёнными ответами участвует в прогрессе/ДЗ, live-only exam/simulation
    # не перекрывает сданный результат.
    last_eligible = await load_last_stat_eligible_attempts(
        session, homework_assignment_ids, [student_id]
    )
    last_physical = await load_last_physical_attempts(
        session, homework_assignment_ids, [student_id]
    )
    latest_finished: dict[int, TestAttempt] = {
        assignment_id: attempt
        for (assignment_id, _student), attempt in last_eligible.items()
    }
    latest_physical: dict[int, TestAttempt] = {
        assignment_id: attempt
        for (assignment_id, _student), attempt in last_physical.items()
    }
    selected_attempt_ids = [attempt.id for attempt in latest_finished.values()]
    solved_by_attempt = await load_solved_task_ids(session, selected_attempt_ids)
    solved_by_assignment = {
        assignment_id: solved_by_attempt.get(attempt.id, set())
        for assignment_id, attempt in latest_finished.items()
    }
    homework_graded_scores = await load_graded_scores_by_attempt(
        session,
        [attempt.id for attempt in latest_finished.values() if attempt.finished_at is None],
    )
    graded_scores_by_attempt.update(homework_graded_scores)
    assignment_total_cache: dict[int, int] = {}

    seen_homework = set()
    for hw, assignment in homework_rows:
        attempt = latest_finished.get(hw.assignment_id) if hw.assignment_id else None
        physical_attempt = (
            latest_physical.get(hw.assignment_id) if hw.assignment_id else None
        )
        if hw.id in seen_homework:
            continue
        seen_homework.add(hw.id)
        total_tasks = 0
        if assignment:
            if assignment.test_template_id not in assignment_total_cache:
                assignment_total_cache[assignment.test_template_id] = int(await session.scalar(
                    select(func.count()).select_from(TestTemplateTask)
                    .where(TestTemplateTask.test_template_id == assignment.test_template_id)
                ) or 0)
            total_tasks = assignment_total_cache[assignment.test_template_id]
        solved_tasks = len(solved_by_assignment.get(hw.assignment_id, ())) if hw.assignment_id else 0
        completed = total_tasks > 0 and solved_tasks >= total_tasks
        # Срок ДЗ берётся из календаря: дата занятия — итоговая дата сдачи.
        submitted = completed
        on_time = completed and (attempt is None or attempt.finished_at is None or attempt.finished_at <= hw.occurrence_start)
        mode = normalize_mode(assignment.mode if assignment is not None else None)
        # Статус — по последней физической попытке (включая live-only),
        # прогресс/содержимое/балл — по последней stat-eligible.
        attempt_fields = journal_attempt_fields(physical_attempt, mode)
        homework.append({
            "id": hw.id, "occurrence_start": hw.occurrence_start.isoformat(),
            "assigned": True, "submitted": submitted, "on_time": on_time,
            "total_tasks": total_tasks, "solved_tasks": solved_tasks,
            "score": effective_attempt_score(
                attempt, mode, graded_scores_by_attempt.get(attempt.id)
            ) if attempt is not None else None,
            **attempt_fields,
        })
    lesson_keys: set[tuple[int, datetime]] = set()
    for r in records:
        lesson_keys.add((r.calendar_event_id, r.occurrence_start))
    for hw, _assignment in homework_rows:
        lesson_keys.add((hw.event_id, hw.occurrence_start))
    if context_teacher:
        col_rows = (await session.execute(
            select(CalendarLessonGradeColumn.calendar_event_id, CalendarLessonGradeColumn.occurrence_start)
            .join(CalendarEvent, CalendarEvent.id == CalendarLessonGradeColumn.calendar_event_id)
            .where(
                CalendarLessonGradeColumn.teacher_id == context_teacher,
                CalendarLessonGradeColumn.occurrence_start >= start,
                CalendarLessonGradeColumn.occurrence_start < end,
                or_(
                    CalendarEvent.student_id == student_id,
                    exists(
                        select(group_students.c.group_id).where(
                            group_students.c.group_id == CalendarEvent.group_id,
                            group_students.c.student_id == student_id,
                        )
                    ),
                ),
            )
        )).all()
        for event_id, occ_start in col_rows:
            lesson_keys.add((int(event_id), occ_start))
    scale_min = scale.min_value if scale else 1
    scale_max = scale.max_value if scale else 5
    grade_payload = await build_grade_columns_payload(
        session,
        lesson_keys,
        [student_id],
        scale_min,
        scale_max,
    )

    student = await session.get(User, student_id)
    return {
        "student": {
            "id": str(student_id),
            "username": student.username if student else None,
            "display_name": student.username if student else str(student_id),
        },
        "results": results, "task_numbers": list(task_numbers.values()),
        "task_activity": task_activity_rows,
        "dynamics": dynamic, "daily_dynamics": daily_dynamics, "homework": homework, "durations": durations,
        "attendance": attendance,
        "lesson_work": {
            "records": attendance,
            "scale": {"min": scale_min, "max": scale_max},
            **grade_payload,
        },
        "parent_message": message.content if message else None,
    }


async def create_snapshot(session: AsyncSession, report: StudentReport, *, teacher_id: UUID | None = None) -> dict:
    teacher_id = teacher_id or report.created_by_id
    # Периоды включительные: сравнение ровно той же длины без overlap.
    period_days = (report.period_to - report.period_from).days + 1
    previous_from = report.period_from - timedelta(days=period_days)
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
    section_names = (
        "results", "task_numbers", "dynamics", "homework", "durations",
        "attendance", "lesson_work", "lesson_grades", "parent_message",
    )
    selected = {name for name in section_names if visibility.get(name, False)}
    # lesson_grades подразумевает наличие lesson_work в payload (additive).
    if "lesson_grades" in selected:
        selected.add("lesson_work")
    payload = {
        "student": current.get("student", {"id": str(report.student_id)}),
        "period": {"from": report.period_from.isoformat(), "to": report.period_to.isoformat()},
        "comparison_period": {
            "from": previous_from.isoformat(),
            "to": (report.period_from - timedelta(days=1)).isoformat(),
        },
        "generated_at": datetime.utcnow().isoformat(),
        "visibility": {name: name in selected for name in section_names},
    }
    for name in selected:
        if name == "lesson_grades":
            continue
        payload[name] = current.get(name)
    if "dynamics" in selected:
        # Новый блок: дневная динамика по всем решениям. Старые снэпшоты без поля.
        payload["daily_dynamics"] = current.get("daily_dynamics", [])
    payload["comparison"] = {name: previous.get(name) for name in selected if name != "lesson_grades"}
    if "dynamics" in selected:
        payload["comparison"]["daily_dynamics"] = previous.get("daily_dynamics", [])
    if "lesson_work" in selected:
        lesson_work = current.get("lesson_work", {}) or {}
        payload["scale"] = lesson_work.get("scale")
        # Старые/явные отчёты без lesson_grades не получают новые поля колонок.
        if not visibility.get("lesson_grades", False):
            legacy = {
                "records": lesson_work.get("records", []),
                "scale": lesson_work.get("scale", {"min": 1, "max": 5}),
            }
            prev_lw = previous.get("lesson_work", {}) or {}
            payload["lesson_work"] = legacy
            payload["comparison"]["lesson_work"] = {
                "records": prev_lw.get("records", []),
                "scale": prev_lw.get("scale", {"min": 1, "max": 5}),
            }
    return payload


def payload_hash(payload: dict) -> str:
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
