"""Отчёт «успешность по номерам заданий предмета».

В отличие от срезов по варианту/назначению, здесь считаются все сохранённые
ответы (включая черновики и тренажёр), а итоговая оценка учитывает сложность
номера и объём данных. Методика описана в ``app/core/mastery.py``.
"""

from collections import defaultdict
from datetime import date, datetime, time, timedelta
from typing import Dict, List, Optional, Set, Tuple
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.access import can_access_student, has_subject, is_admin
from app.api.deps import require_role
from app.core.database import get_db
from app.core.grading import task_max_points_for
from app.core.mastery import (
    DEFAULT_HALF_LIFE_DAYS,
    DEFAULT_PRIOR_STRENGTH,
    Observation,
    aggregate,
    baseline_percent,
    baseline_value,
    confidence_label,
    mastery_percent,
    observation_value,
    score_ratio_percent,
    success_percent,
    trend_percent,
    wilson_interval,
)
from app.models.models import (
    Assignment,
    Group,
    StudentAnswer,
    Task,
    TestAttempt,
    User,
    group_students,
)
from app.services.analytics import (
    MAX_ANSWER_ROWS,
    accessible_students_subquery,
    allowed_attempt_ids_by_rule,
    answer_content_sql_condition,
    answer_has_content,
    fetch_answer_attachment_flags,
    fetch_subject_attempts_for_rule,
    load_assignment_modes,
    load_subject_baseline_aggregates,
)
from app.services.attempt_scoring import load_selection_scores_by_attempt
from app.services.stat_eligibility import stat_eligible_sql

router = APIRouter(prefix="/api/v1/analytics", tags=["Analytics"])

_VALID_SCOPES = ("subject", "group", "student")
_VALID_MODES = ("exam", "trainer", "simulation")


@router.get("/task-mastery")
async def get_task_mastery_analytics(
    subject: str = Query(..., description="Код предмета, например informatics"),
    scope: str = Query("subject", description="subject | group | student"),
    group_id: Optional[int] = Query(None, description="Группа для scope=group"),
    student_id: Optional[uuid.UUID] = Query(None, description="Ученик для scope=student"),
    date_from: Optional[date] = Query(
        None,
        description="Начало периода (включительно, naive UTC) по TestAttempt.started_at",
    ),
    date_to: Optional[date] = Query(
        None,
        description="Конец периода (день включительно, naive UTC) по дате попытки",
    ),
    modes: str = Query("exam,trainer,simulation", description="Режимы: exam, trainer, simulation"),
    include_drafts: bool = Query(True, description="Учитывать незавершённые попытки"),
    attempt_rule: str = Query("all", description="all|last_finished|best_finished|first_finished"),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Срез успешности по номерам заданий: предмет, группа или ученик.

    Все сохранённые ответы считаются наблюдениями, включая черновики и проверки
    тренажёра. Ответы ``на_проверке`` показываются отдельно и не влияют на
    оценку. Базовый уровень номера берётся по всем доступным учителю ученикам
    предмета, поэтому scop-фильтр не искажает сравнение.
    """
    if scope not in _VALID_SCOPES:
        raise HTTPException(status_code=400, detail="Некорректный scope")
    if scope == "group" and group_id is None:
        raise HTTPException(status_code=400, detail="Укажите group_id")
    if scope == "student" and student_id is None:
        raise HTTPException(status_code=400, detail="Укажите student_id")
    if date_from is not None and date_to is not None and date_from > date_to:
        raise HTTPException(status_code=400, detail="date_from должен быть не позже date_to")

    if attempt_rule not in ("all", "last_finished", "best_finished", "first_finished"):
        raise HTTPException(status_code=400, detail="Некорректный attempt_rule")

    parsed_modes = [mode.strip() for mode in (modes or "").split(",") if mode.strip()]
    if not parsed_modes or any(mode not in _VALID_MODES for mode in parsed_modes):
        raise HTTPException(status_code=400, detail="Некорректный список modes")
    if not await has_subject(session, current_user, subject):
        raise HTTPException(status_code=403, detail="Предмет не назначен пользователю")

    target_student_ids: Optional[Set[uuid.UUID]] = None
    target_group_id: Optional[int] = None
    student_username: Optional[str] = None
    if scope == "student":
        if not await can_access_student(session, current_user, student_id):  # type: ignore[arg-type]
            raise HTTPException(status_code=403, detail="Доступ запрещен")
        user = (
            await session.execute(select(User).where(User.id == student_id))
        ).scalar_one_or_none()
        if user is None:
            raise HTTPException(status_code=404, detail="Ученик не найден")
        student_username = user.username
        target_student_ids = {user.id}
    elif scope == "group":
        group = (await session.execute(select(Group).where(Group.id == group_id))).scalar_one_or_none()
        if group is None:
            raise HTTPException(status_code=404, detail="Группа не найдена")
        if not is_admin(current_user) and group.teacher_id != current_user.id:
            raise HTTPException(status_code=403, detail="Доступ запрещен")
        members = (
            await session.execute(
                select(group_students.c.student_id).where(group_students.c.group_id == group_id)
            )
        ).scalars().all()
        target_student_ids = set(members)
        target_group_id = group_id

    allowed_attempt_ids: Optional[Set[uuid.UUID]] = None
    if attempt_rule != "all":
        # Выбор попытки — из TestAttempt до join ответов, чтобы завершённая
        # попытка без ответов тоже участвовала в last/best/first.
        selection_attempts = await fetch_subject_attempts_for_rule(
            session, current_user, subject, parsed_modes,
            date_from=date_from, date_to=date_to,
        )
        if not include_drafts:
            # Фильтруем черновики до выбора правила, иначе trainer-черновик
            # может быть выбран last/best/first и затем отброшен SQL-фильтром,
            # теряя предыдущую завершённую попытку.
            selection_attempts = [
                attempt for attempt in selection_attempts
                if attempt.finished_at is not None
            ]
        assignment_modes = await load_assignment_modes(session, selection_attempts)
        selection_scores = await load_selection_scores_by_attempt(
            session, selection_attempts, assignment_modes=assignment_modes
        )
        allowed_attempt_ids = allowed_attempt_ids_by_rule(
            selection_attempts,
            attempt_rule,
            assignment_modes=assignment_modes,
            scores=selection_scores,
        )

    number_expr = func.coalesce(Task.exam_number, Task.number)
    stmt = (
        select(
            StudentAnswer,
            number_expr.label("task_number"),
            Task.number.label("raw_number"),
            Task.key,
            Task.max_score,
            TestAttempt.student_id,
            Assignment.group_id.label("assignment_group_id"),
        )
        .join(TestAttempt, TestAttempt.id == StudentAnswer.attempt_id)
        .join(Task, Task.id == StudentAnswer.task_id)
        .outerjoin(Assignment, Assignment.id == TestAttempt.assignment_id)
        .where(Task.subject == subject)
        .where(answer_content_sql_condition())
        .where(func.coalesce(Assignment.mode, "exam").in_(parsed_modes))
    )
    if not include_drafts:
        stmt = stmt.where(TestAttempt.finished_at.isnot(None))
    else:
        # Mode-aware: trainer-черновики участвуют, live-only exam/simulation — нет.
        stmt = stmt.where(stat_eligible_sql(
            TestAttempt, func.coalesce(Assignment.mode, "exam")
        ))
    # Единый контракт периода: по TestAttempt, как в overview/baseline/tasks-stats.
    if date_from is not None:
        stmt = stmt.where(
            TestAttempt.started_at >= datetime.combine(date_from, time.min)
        )
    if date_to is not None:
        stmt = stmt.where(
            func.coalesce(TestAttempt.finished_at, TestAttempt.started_at)
            < datetime.combine(date_to + timedelta(days=1), time.min)
        )
    if allowed_attempt_ids is not None:
        stmt = stmt.where(StudentAnswer.attempt_id.in_(allowed_attempt_ids))

    # Учитель видит базовый уровень только по своим ученикам — иначе отчёт
    # косвенно раскрывал бы данные других преподавателей.
    accessible = accessible_students_subquery(current_user)
    if accessible is not None:
        stmt = stmt.where(TestAttempt.student_id.in_(select(accessible.c.student_id)))

    stmt = stmt.limit(MAX_ANSWER_ROWS + 1)
    rows = list((await session.execute(stmt)).all())
    if len(rows) > MAX_ANSWER_ROWS:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Слишком много ответов в срезе: максимум {MAX_ANSWER_ROWS}. "
                "Уточните период, группу или ученика"
            ),
        )
    attachment_flags = await fetch_answer_attachment_flags(
        session, [row[0].id for row in rows]
    )

    target_by_number: Dict[int, List[Observation]] = defaultdict(list)
    target_by_student_number: Dict[Tuple[uuid.UUID, int], List[Observation]] = defaultdict(list)
    target_students: Set[uuid.UUID] = set()
    now = datetime.utcnow()

    for row in rows:
        (
            answer,
            task_number,
            raw_number,
            key,
            max_score,
            student_id,
            assignment_group_id,
        ) = row
        if not answer_has_content(
            answer, has_attachments=answer.id in attachment_flags
        ):
            continue
        value = observation_value(
            answer.status,
            answer.points or 0.0,
            task_max_points_for(raw_number, key, max_score),
        )
        if value is None:
            observation = Observation(
                value=0.0, answered_at=answer.answered_at, status=answer.status
            )
        else:
            observation = Observation(
                value=value, answered_at=answer.answered_at, status=answer.status
            )

        in_scope = False
        if scope == "student":
            in_scope = student_id in target_student_ids  # type: ignore[operator]
        elif scope == "group":
            in_scope = (
                student_id in target_student_ids  # type: ignore[operator]
                or assignment_group_id == target_group_id
            )
        else:
            in_scope = True
        if not in_scope:
            continue
        target_by_number[task_number].append(observation)
        target_by_student_number[(student_id, task_number)].append(observation)
        target_students.add(student_id)

    if allowed_attempt_ids is not None and not allowed_attempt_ids:
        baseline_by_number = {}
    else:
        baseline_by_number = await load_subject_baseline_aggregates(
            session,
            current_user,
            subject,
            modes=parsed_modes,
            include_drafts=include_drafts,
            date_from=date_from,
            date_to=date_to,
            attempt_rule=attempt_rule,
            allowed_attempt_ids=allowed_attempt_ids,
            now=now,
        )

    usernames: Dict[uuid.UUID, str] = {}
    if target_students:
        usernames = dict(
            (
                await session.execute(
                    select(User.id, User.username).where(User.id.in_(target_students))
                )
            ).all()
        )

    numbers: List[dict] = []
    for task_number, observations in target_by_number.items():
        stats = aggregate(observations, now, DEFAULT_HALF_LIFE_DAYS)
        base = baseline_by_number.get(task_number)
        baseline = baseline_value(base)
        baseline_pct = baseline_percent(base) if base is not None else None
        # Pending не является оценённым наблюдением: без graded-данных mastery
        # и delta не считаются (не подменяем их базовым уровнем).
        has_graded = stats.graded_samples > 0
        mastery = (
            mastery_percent(stats, baseline, DEFAULT_PRIOR_STRENGTH)
            if has_graded
            else None
        )
        delta = round(mastery - baseline * 100, 1) if mastery is not None else None
        low, high = wilson_interval(stats.correct, stats.graded_samples)

        student_rows: List[dict] = []
        for (student_id, number), student_observations in target_by_student_number.items():
            if number != task_number:
                continue
            student_stats = aggregate(student_observations, now, DEFAULT_HALF_LIFE_DAYS)
            student_has_graded = student_stats.graded_samples > 0
            student_mastery = (
                mastery_percent(student_stats, baseline, DEFAULT_PRIOR_STRENGTH)
                if student_has_graded
                else None
            )
            student_rows.append(
                {
                    "student_id": student_id,
                    "username": usernames.get(student_id, ""),
                    "samples": student_stats.samples,
                    "pending": student_stats.pending,
                    "mastery_percent": student_mastery,
                    "delta_percent": (
                        round(student_mastery - baseline * 100, 1)
                        if student_mastery is not None
                        else None
                    ),
                    "confidence": confidence_label(student_stats.effective_samples),
                }
            )
        student_rows.sort(
            key=lambda row: (
                row["delta_percent"] is None,
                row["delta_percent"] if row["delta_percent"] is not None else 0.0,
                row["mastery_percent"] if row["mastery_percent"] is not None else 0.0,
                str(row["student_id"]),
            )
        )

        numbers.append(
            {
                "task_number": task_number,
                "samples": stats.samples,
                "effective_samples": round(stats.effective_samples, 2),
                "correct": stats.correct,
                "partial": stats.partial,
                "incorrect": stats.incorrect,
                "pending": stats.pending,
                "pending_count": stats.pending,
                "raw_success_percent": success_percent(stats),
                "score_ratio_percent": score_ratio_percent(stats),
                "baseline_percent": baseline_pct,
                "mastery_percent": mastery,
                "delta_percent": delta,
                "confidence": confidence_label(stats.effective_samples),
                "wilson_interval": [low, high],
                "trend_percent": trend_percent(observations, now),
                "last_activity": stats.last_activity,
                "weak_students": student_rows[:5],
            }
        )

    numbers.sort(
        key=lambda row: (
            row["delta_percent"] is None,
            row["delta_percent"] if row["delta_percent"] is not None else 0.0,
            row["task_number"],
        )
    )

    return {
        "subject": subject,
        "scope": {
            "kind": scope,
            "group_id": group_id if scope == "group" else None,
            "student_id": student_id if scope == "student" else None,
            "student_username": student_username,
        },
        "filters": {
            "date_from": date_from,
            "date_to": date_to,
            "modes": parsed_modes,
            "include_drafts": include_drafts,
            "attempt_rule": attempt_rule,
            "prior_strength": DEFAULT_PRIOR_STRENGTH,
            "half_life_days": DEFAULT_HALF_LIFE_DAYS,
        },
        "totals": {
            "students": len(target_students),
            "answers": sum(item["samples"] for item in numbers),
            "pending_answers": sum(item["pending"] for item in numbers),
        },
        "numbers": numbers,
    }
