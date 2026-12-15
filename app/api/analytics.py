from datetime import date
from typing import Dict, List, Optional
import uuid
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.api.access import (
    can_access_student,
    can_access_variant,
    has_subject,
    is_admin,
    teacher_subject_codes,
)
from app.api.deps import get_current_user, require_role
from app.api.score_scales import convert_primary_score
from app.core.grading import task_max_points_for
from app.services.answer_content import (
    answer_has_content,
    fetch_answer_attachment_flags,
)
from app.services.attempt_finalizer import finalize_expired_attempts
from app.services.attempt_scoring import (
    effective_attempt_score,
    graded_score_from_answers,
    load_graded_scores_by_attempt,
    load_selection_scores_by_attempt,
)
from app.services.analytics import (
    MAX_AGG_ROWS,
    MAX_ATTEMPT_ROWS,
    _dt_end_exclusive,
    _dt_start,
    allowed_attempt_ids_by_rule,
    answer_content_sql_condition,
    build_dynamics_report,
    build_variant_overview,
    load_assignment_modes,
    validate_date_range,
)
from app.services.stat_eligibility import (
    attempt_is_live_only,
    attempt_is_stat_eligible,
    normalize_mode,
    stat_eligible_sql,
)
from app.models.models import (
    Assignment,
    Group,
    Review,
    ReviewAnnotation,
    ReviewCriterionScore,
    Role,
    StudentAnswer,
    Task,
    TestAttempt,
    TestTemplate,
    TestTemplateTask,
    User,
    group_students,
    user_roles,
)

router = APIRouter(prefix="/api/v1/analytics", tags=["Analytics"])


async def _load_tasks_meta(
    session: AsyncSession, test_template_id: int
) -> tuple[list[dict], Dict[uuid.UUID, list[int]], int]:
    """Задания варианта по порядку: колонки матрицы, их позиции и максимум баллов."""
    task_rows = (
        await session.execute(
            select(Task, TestTemplateTask.order)
            .join(TestTemplateTask, TestTemplateTask.task_id == Task.id)
            .where(TestTemplateTask.test_template_id == test_template_id)
            .order_by(TestTemplateTask.order)
        )
    ).all()

    tasks_meta = [
        {
            "order": order,
            "number": task.number,
            "max_points": task_max_points_for(task.number, task.key, task.max_score),
            # Ключ нужен матрице аналитики для подсказки при наведении на квадратик.
            "correct_answer": task.key,
        }
        for task, order in task_rows
    ]
    max_score = sum(item["max_points"] for item in tasks_meta)

    # Одной задаче может соответствовать несколько позиций в варианте — держим список.
    orders_by_task: Dict[uuid.UUID, list[int]] = {}
    for task, order in task_rows:
        orders_by_task.setdefault(task.id, []).append(order)

    return tasks_meta, orders_by_task, max_score


async def _collect_group_members(
    session: AsyncSession, group_ids: list[int]
) -> Dict[int, list[uuid.UUID]]:
    """Состав групп: {group_id: [student_id, ...]}."""
    if not group_ids:
        return {}
    rows = (
        await session.execute(
            select(group_students.c.group_id, group_students.c.student_id).where(
                group_students.c.group_id.in_(group_ids)
            )
        )
    ).all()
    members: Dict[int, list[uuid.UUID]] = {}
    for gid, sid in rows:
        members.setdefault(gid, []).append(sid)
    return members


async def _last_attempts(
    session: AsyncSession, assignment_ids: list[int]
) -> tuple[Dict[tuple[int, uuid.UUID], TestAttempt], Dict[tuple[int, uuid.UUID], int]]:
    """
    Только последние попытки: {(assignment_id, student_id): попытка} и число попыток.
    Попытки читаются по возрастанию времени — последняя перезаписывает предыдущую.
    """
    if not assignment_ids:
        return {}, {}
    attempts = (
        await session.execute(
            select(TestAttempt)
            .where(TestAttempt.assignment_id.in_(assignment_ids))
            .order_by(TestAttempt.started_at.asc())
        )
    ).scalars().all()

    last: Dict[tuple[int, uuid.UUID], TestAttempt] = {}
    counts: Dict[tuple[int, uuid.UUID], int] = {}
    for attempt in attempts:
        key = (attempt.assignment_id, attempt.student_id)
        last[key] = attempt
        counts[key] = counts.get(key, 0) + 1
    return last, counts


async def _answers_by_attempt(
    session: AsyncSession, attempt_ids: list[uuid.UUID]
) -> Dict[uuid.UUID, Dict[uuid.UUID, StudentAnswer]]:
    """Ответы учеников, сгруппированные по попытке и задаче."""
    if not attempt_ids:
        return {}
    answer_rows = (
        await session.execute(
            select(StudentAnswer).where(StudentAnswer.attempt_id.in_(attempt_ids))
        )
    ).scalars().all()
    result: Dict[uuid.UUID, Dict[uuid.UUID, StudentAnswer]] = {}
    for answer in answer_rows:
        result.setdefault(answer.attempt_id, {})[answer.task_id] = answer
    return result


def _statuses_for(
    answer_map: Dict[uuid.UUID, StudentAnswer],
    orders_by_task: Dict[uuid.UUID, list[int]],
) -> Dict[str, str]:
    """Статусы по позициям варианта для одной попытки."""
    statuses: Dict[str, str] = {}
    for task_id, orders in orders_by_task.items():
        answer = answer_map.get(task_id)
        if answer is not None and answer.status is not None:
            for order in orders:
                statuses[str(order)] = answer.status
    return statuses


def _points_for(
    answer_map: Dict[uuid.UUID, StudentAnswer],
    orders_by_task: Dict[uuid.UUID, list[int]],
) -> Dict[str, Optional[float]]:
    """Баллы по позициям варианта для одной попытки (None — ответа/оценки нет)."""
    points: Dict[str, Optional[float]] = {}
    for task_id, orders in orders_by_task.items():
        answer = answer_map.get(task_id)
        if answer is not None:
            for order in orders:
                points[str(order)] = answer.points
    return points


async def _usernames_for(
    session: AsyncSession, student_ids: set[uuid.UUID]
) -> Dict[uuid.UUID, str]:
    """Логины учеников по их id."""
    if not student_ids:
        return {}
    rows = (
        await session.execute(
            select(User.id, User.username).where(User.id.in_(student_ids))
        )
    ).all()
    return {uid: name for uid, name in rows}


async def _test_score_cached(
    session: AsyncSession,
    cache: Dict[tuple, Optional[int]],
    subject: Optional[str],
    year: Optional[int],
    score: Optional[float],
) -> Optional[int]:
    """Тестовый балл попытки по шкале перевода (ТЗ, разделы 12, 18.5).

    Результат кэшируется в пределах одного запроса: срез считает балл для
    множества строк, а шкала задаётся парой (предмет, год). Для варианта без
    года используется единственная шкала предмета (см. ``convert_primary_score``).
    """
    if subject is None or score is None:
        return None
    primary = int(round(score))
    key = (subject, year, primary)
    if key not in cache:
        cache[key] = await convert_primary_score(session, subject, year, primary)
    return cache[key]


def _student_access_condition(current_user: User):
    """Условие «доступный ученик» для учителя: создан им или в его группе.

    ``None`` означает отсутствие ограничений (администратор).
    """
    if is_admin(current_user):
        return None
    own_group_students = (
        select(group_students.c.student_id)
        .join(Group, Group.id == group_students.c.group_id)
        .where(Group.teacher_id == current_user.id)
    )
    return or_(
        User.created_by_id == current_user.id,
        User.id.in_(own_group_students),
    )


async def _max_scores_for_templates(
    session: AsyncSession, template_ids: set[int]
) -> Dict[int, float]:
    """Максимум первичных баллов для каждого варианта (сумма по заданиям)."""
    if not template_ids:
        return {}
    rows = (
        await session.execute(
            select(TestTemplateTask.test_template_id, Task.number, Task.key, Task.max_score)
            .join(Task, Task.id == TestTemplateTask.task_id)
            .where(TestTemplateTask.test_template_id.in_(template_ids))
        )
    ).all()
    result: Dict[int, float] = {}
    for template_id, number, key, max_score in rows:
        result[template_id] = result.get(template_id, 0.0) + task_max_points_for(
            number, key, max_score
        )
    return {template_id: round(value, 2) for template_id, value in result.items()}


async def _groups_for_students(
    session: AsyncSession,
    student_ids: list[uuid.UUID],
    current_user: User,
) -> Dict[uuid.UUID, list[dict]]:
    """Группы учеников: {student_id: [{id, name}, ...]}.

    Учителю показываем только его собственные группы, чтобы список учеников
    не раскрывал состав чужих групп.
    """
    if not student_ids:
        return {}
    stmt = (
        select(group_students.c.student_id, Group.id, Group.name)
        .join(Group, Group.id == group_students.c.group_id)
        .where(group_students.c.student_id.in_(student_ids))
        .order_by(Group.name)
    )
    if not is_admin(current_user):
        stmt = stmt.where(Group.teacher_id == current_user.id)
    rows = (await session.execute(stmt)).all()
    result: Dict[uuid.UUID, list[dict]] = {}
    for student_id, group_id, group_name in rows:
        result.setdefault(student_id, []).append({"id": group_id, "name": group_name})
    return result


def _submission(
    attempt: Optional[TestAttempt],
    *,
    assignment_id: int,
    group_id: Optional[int],
    group_name: Optional[str],
    student_id: uuid.UUID,
    username: str,
    mode: str,
    attempts_count: int,
    answer_map: Dict[uuid.UUID, StudentAnswer],
    orders_by_task: Dict[uuid.UUID, list[int]],
    test_score: Optional[int] = None,
    attached_answer_ids: Optional[set[uuid.UUID]] = None,
) -> dict:
    """Строка матрицы: ученик и его последняя попытка (или её отсутствие)."""
    execution_time_minutes = None
    if attempt is not None and attempt.finished_at and attempt.started_at:
        delta = attempt.finished_at - attempt.started_at
        execution_time_minutes = round(delta.total_seconds() / 60, 1)

    statuses = _statuses_for(answer_map, orders_by_task)
    points = _points_for(answer_map, orders_by_task)
    score = effective_attempt_score(
        attempt,
        mode,
        graded_score_from_answers(
            list(answer_map.values()), attached_answer_ids
        ) if attempt is not None and attempt.finished_at is None else None,
    )
    # Сохранённые черновики проверяются сразу; незаполненные задания остаются без статуса.
    return {
        "attempt_id": attempt.id if attempt is not None else None,
        "assignment_id": assignment_id,
        "group_id": group_id,
        "group_name": group_name,
        "student_id": student_id,
        "username": username,
        "mode": mode,
        "score": score,
        "test_score": test_score,
        "started_at": attempt.started_at if attempt is not None else None,
        "finished_at": attempt.finished_at if attempt is not None else None,
        "is_finished": bool(attempt is not None and attempt.finished_at is not None),
        "is_draft": bool(attempt is not None and attempt.finished_at is None),
        "stat_eligible": bool(
            attempt is not None
            and attempt_is_stat_eligible(attempt.finished_at, mode)
        ),
        "is_live_only": bool(
            attempt is not None
            and attempt_is_live_only(attempt.finished_at, mode)
        ),
        "status": (
            "not_started" if attempt is None
            else ("finished" if attempt.finished_at is not None else "in_progress")
        ),
        "has_attempt": attempt is not None,
        "attempts_count": attempts_count,
        "execution_time_minutes": execution_time_minutes,
        "statuses": statuses,
        "points": points,
        # Последние сохранённые ответы нужны учителю для наблюдения за текущей
        # попыткой. Ключ — номер позиции в варианте, а не task_id.
        "answers": {
            str(order): answer.user_answer
            for task_id, answer in answer_map.items()
            for order in orders_by_task.get(task_id, [])
        },
    }


async def _scoped_assignment_ids(
    session: AsyncSession,
    current_user: User,
    subject: str,
    *,
    assignment_id: Optional[int] = None,
    test_template_id: Optional[int] = None,
    group_id: Optional[int] = None,
) -> Optional[List[int]]:
    """Набор id назначений для срезов по критериям.

    ``None`` — конкретный срез не выбран: берём все доступные назначения
    предмета. Если срез выбран, но доступа нет, возвращается 403 (ТЗ, раздел
    4.2.5: аналитика считается в рамках одного предмета и своих учеников).
    """
    scoped = assignment_id is not None or test_template_id is not None or group_id is not None
    stmt = (
        select(Assignment.id)
        .join(TestTemplate, TestTemplate.id == Assignment.test_template_id)
        .where(TestTemplate.subject == subject)
    )
    if assignment_id is not None:
        stmt = stmt.where(Assignment.id == assignment_id)
    if test_template_id is not None:
        stmt = stmt.where(Assignment.test_template_id == test_template_id)
    if group_id is not None:
        stmt = stmt.where(Assignment.group_id == group_id)
    if not is_admin(current_user):
        own_groups = select(Group.id).where(Group.teacher_id == current_user.id)
        stmt = stmt.where(
            or_(Assignment.assigned_by == current_user.id, Assignment.group_id.in_(own_groups))
        )
    ids = list((await session.execute(stmt)).scalars().all())
    if scoped and not ids:
        raise HTTPException(status_code=403, detail="Нет доступа к выбранному срезу")
    return ids if scoped else None


async def _criteria_scope_filters(
    session: AsyncSession,
    current_user: User,
    subject: str,
    *,
    assignment_id: Optional[int] = None,
    test_template_id: Optional[int] = None,
    group_id: Optional[int] = None,
) -> tuple[list, Optional[list[int]]]:
    """Общие фильтры срезов по критериям: предмет и доступные назначения."""
    if not await has_subject(session, current_user, subject):
        raise HTTPException(status_code=403, detail="Предмет не назначен пользователю")
    assignment_ids = await _scoped_assignment_ids(
        session,
        current_user,
        subject,
        assignment_id=assignment_id,
        test_template_id=test_template_id,
        group_id=group_id,
    )
    filters = [Task.subject == subject]
    if assignment_ids is not None:
        filters.append(TestAttempt.assignment_id.in_(assignment_ids))
    return filters, assignment_ids


@router.get("/criteria")
async def get_criteria_analytics(
    subject: str = Query(..., description="Предмет среза (ТЗ, раздел 4.2.5)"),
    assignment_id: Optional[int] = Query(None, description="Ограничить назначением"),
    test_template_id: Optional[int] = Query(None, description="Ограничить вариантом"),
    group_id: Optional[int] = Query(None, description="Ограничить группой"),
    review_status: Optional[str] = Query(
        None, description="done / draft; пусто — и черновики, и завершённые"
    ),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Статистика по критериям Части 2: где группа теряет баллы чаще всего (ТЗ §12).

    Для каждого критерия (по номеру задания) суммируются максимум, выставленные
    баллы и потери по всем проверкам выбранного среза. ``loss_share_percent``
    показывает долю критерия в общей потере баллов группы.
    """
    filters, _ = await _criteria_scope_filters(
        session,
        current_user,
        subject,
        assignment_id=assignment_id,
        test_template_id=test_template_id,
        group_id=group_id,
    )
    if review_status is not None:
        if review_status not in ("draft", "done"):
            raise HTTPException(status_code=422, detail="review_status: ожидается done или draft")
        filters = [*filters, Review.status == review_status]

    rows = (
        await session.execute(
            select(
                Task.number,
                ReviewCriterionScore.criterion_code,
                ReviewCriterionScore.criterion_title,
                func.sum(ReviewCriterionScore.max_points),
                func.sum(ReviewCriterionScore.points),
                func.count(ReviewCriterionScore.id),
            )
            .join(Review, Review.id == ReviewCriterionScore.review_id)
            .join(StudentAnswer, StudentAnswer.id == Review.student_answer_id)
            .join(Task, Task.id == StudentAnswer.task_id)
            .join(TestAttempt, TestAttempt.id == StudentAnswer.attempt_id)
            .where(*filters)
            .group_by(
                Task.number,
                ReviewCriterionScore.criterion_code,
                ReviewCriterionScore.criterion_title,
            )
            .order_by(Task.number, ReviewCriterionScore.criterion_code)
        )
    ).all()

    total_loss = 0.0
    criteria: List[dict] = []
    for number, code, title, max_total, points_total, count in rows:
        max_total = float(max_total or 0)
        points_total = float(points_total or 0)
        loss = max(max_total - points_total, 0.0)
        total_loss += loss
        criteria.append(
            {
                "task_number": number,
                "criterion_code": code,
                "criterion_title": title,
                "max_points": round(max_total, 2),
                "points": round(points_total, 2),
                "loss": round(loss, 2),
                "loss_share_percent": 0.0,
                "reviews_count": int(count),
            }
        )

    for item in criteria:
        item["loss_share_percent"] = (
            round(item["loss"] / total_loss * 100, 1) if total_loss > 0 else 0.0
        )
    criteria.sort(key=lambda item: (-item["loss"], item["task_number"], item["criterion_code"] or ""))

    reviews_count = (
        await session.execute(
            select(func.count(func.distinct(Review.id)))
            .select_from(Review)
            .join(StudentAnswer, StudentAnswer.id == Review.student_answer_id)
            .join(Task, Task.id == StudentAnswer.task_id)
            .join(TestAttempt, TestAttempt.id == StudentAnswer.attempt_id)
            .where(*filters)
        )
    ).scalar_one()

    return {
        "subject": subject,
        "assignment_id": assignment_id,
        "test_template_id": test_template_id,
        "group_id": group_id,
        "reviews_count": int(reviews_count),
        "total_loss": round(total_loss, 2),
        "criteria": criteria,
    }


@router.get("/criteria/reasons")
async def get_criteria_reasons(
    subject: str = Query(..., description="Предмет среза"),
    assignment_id: Optional[int] = Query(None),
    test_template_id: Optional[int] = Query(None),
    group_id: Optional[int] = Query(None),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Срез по типовым причинам снятия баллов (журнал замечаний, ТЗ, раздел 12)."""
    filters, _ = await _criteria_scope_filters(
        session,
        current_user,
        subject,
        assignment_id=assignment_id,
        test_template_id=test_template_id,
        group_id=group_id,
    )
    rows = (
        await session.execute(
            select(
                ReviewAnnotation.reason,
                func.count(ReviewAnnotation.id),
                func.coalesce(func.sum(ReviewAnnotation.points_delta), 0.0),
            )
            .join(Review, Review.id == ReviewAnnotation.review_id)
            .join(StudentAnswer, StudentAnswer.id == Review.student_answer_id)
            .join(Task, Task.id == StudentAnswer.task_id)
            .join(TestAttempt, TestAttempt.id == StudentAnswer.attempt_id)
            .where(*filters, ReviewAnnotation.reason.isnot(None))
            .group_by(ReviewAnnotation.reason)
            .order_by(func.count(ReviewAnnotation.id).desc())
        )
    ).all()

    total = sum(int(count) for _, count, _ in rows)
    reasons = [
        {
            "reason": reason,
            "count": int(count),
            "points_delta": round(float(points or 0), 2),
            "share_percent": round(count / total * 100, 1) if total else 0.0,
        }
        for reason, count, points in rows
    ]
    return {
        "subject": subject,
        "assignment_id": assignment_id,
        "test_template_id": test_template_id,
        "group_id": group_id,
        "total_annotations": total,
        "reasons": reasons,
    }


@router.get("/students")
async def get_students_analytics(
    group_id: Optional[int] = Query(None, description="Ограничить учениками конкретной группы"),
    subject: Optional[str] = Query(None, description="Считать сводку только по предмету"),
    search: Optional[str] = Query(None, description="Поиск по логину (подстрока)"),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Сводка по ученикам: попытки, средние первичный и тестовый баллы.

    Учитель видит созданных им учеников и участников своих групп, администратор —
    всех. Средние баллы считаются по завершённым попыткам; тестовый балл — по
    шкале перевода (ТЗ, раздел 12), если она задана для предмета и года варианта.
    """
    if group_id is not None:
        group = (
            await session.execute(select(Group).where(Group.id == group_id))
        ).scalar_one_or_none()
        if group is None:
            raise HTTPException(status_code=404, detail="Группа не найдена")
        if not is_admin(current_user) and group.teacher_id != current_user.id:
            raise HTTPException(status_code=403, detail="Группа не найдена или нет доступа")
    if subject is not None and not await has_subject(session, current_user, subject):
        raise HTTPException(status_code=403, detail="Предмет не назначен пользователю")

    stmt = (
        select(User)
        .join(user_roles, user_roles.c.user_id == User.id)
        .join(Role, Role.id == user_roles.c.role_id)
        .where(Role.name == "student")
    )
    access = _student_access_condition(current_user)
    if access is not None:
        stmt = stmt.where(access)
    if group_id is not None:
        stmt = stmt.join(
            group_students, group_students.c.student_id == User.id
        ).where(group_students.c.group_id == group_id)
    if search:
        stmt = stmt.where(User.username.ilike(f"%{search}%"))

    users = (
        await session.execute(stmt.order_by(User.username))
    ).scalars().unique().all()
    student_ids = [user.id for user in users]

    # Истёкшие попытки закрываем до расчёта средних, иначе они не попадут
    # в статистику как завершённые.
    await finalize_expired_attempts(session, student_ids=student_ids)

    groups_by_student = await _groups_for_students(session, student_ids, current_user)

    stats: Dict[uuid.UUID, dict] = {}
    if student_ids:
        attempts_stmt = (
            select(TestAttempt, TestTemplate, Assignment)
            .join(TestTemplate, TestTemplate.id == TestAttempt.test_template_id)
            .outerjoin(Assignment, Assignment.id == TestAttempt.assignment_id)
            .where(TestAttempt.student_id.in_(student_ids))
            .order_by(TestAttempt.started_at.asc())
        )
        if subject is not None:
            attempts_stmt = attempts_stmt.where(TestTemplate.subject == subject)
        attempt_rows = (await session.execute(attempts_stmt)).all()
        unfinished_eligible_ids = [
            attempt.id
            for attempt, _template, assignment in attempt_rows
            if attempt.finished_at is None
            and attempt_is_stat_eligible(
                None,
                normalize_mode(assignment.mode if assignment is not None else None),
            )
        ]
        derived_scores = await load_graded_scores_by_attempt(
            session, unfinished_eligible_ids
        )

        test_cache: Dict[tuple, Optional[int]] = {}
        for attempt, template, assignment in attempt_rows:
            mode = normalize_mode(assignment.mode if assignment is not None else None)
            eligible = attempt_is_stat_eligible(attempt.finished_at, mode)
            score = effective_attempt_score(
                attempt, mode, derived_scores.get(attempt.id)
            )
            entry = stats.setdefault(
                attempt.student_id,
                {
                    "attempts": 0,
                    "finished": 0,
                    "trainer_drafts": 0,
                    "live": 0,
                    "stat_eligible": 0,
                    "score_sum": 0.0,
                    "scored_count": 0,
                    "test_sum": 0,
                    "test_count": 0,
                    "time_sum": 0.0,
                    "time_count": 0,
                    "variant_ids": set(),
                    "subjects": set(),
                    "last_activity": None,
                    "last_score": None,
                    "last_test_score": None,
                },
            )
            entry["attempts"] += 1
            entry["variant_ids"].add(attempt.test_template_id)
            entry["subjects"].add(template.subject)

            activity = attempt.finished_at or attempt.started_at
            if activity is not None and (
                entry["last_activity"] is None or activity > entry["last_activity"]
            ):
                entry["last_activity"] = activity

            if attempt.finished_at is not None:
                entry["finished"] += 1
            elif eligible:
                entry["trainer_drafts"] += 1
            else:
                entry["live"] += 1
            if eligible:
                entry["stat_eligible"] += 1
            # Итоговые средние/длительность: stat-eligible попытки (trainer
            # черновики входят, live-only exam/simulation — нет). Длительность
            # по-прежнему только у физически завершённых попыток.
            if not eligible:
                continue

            if attempt.finished_at is not None and attempt.started_at is not None:
                delta = attempt.finished_at - attempt.started_at
                entry["time_sum"] += delta.total_seconds() / 60
                entry["time_count"] += 1

            if score is not None:
                entry["score_sum"] += score
                entry["scored_count"] += 1
                entry["last_score"] = score

            test_score = await _test_score_cached(
                session, test_cache, template.subject, template.year, score
            )
            if test_score is not None:
                entry["test_sum"] += test_score
                entry["test_count"] += 1
            entry["last_test_score"] = test_score

    students_data = []
    for user in users:
        entry = stats.get(user.id)
        if entry is None:
            students_data.append(
                {
                    "student_id": user.id,
                    "username": user.username,
                    "is_active": user.is_active,
                    "groups": groups_by_student.get(user.id, []),
                    "attempts_count": 0,
                    "finished_attempts": 0,
                    "stat_eligible_attempts_count": 0,
                    "draft_attempts_count": 0,
                    "live_attempts_count": 0,
                    "variants_count": 0,
                    "average_score": None,
                    "average_test_score": None,
                    "average_execution_time_minutes": None,
                    "last_score": None,
                    "last_test_score": None,
                    "last_activity": None,
                    "subjects": [],
                }
            )
            continue

        students_data.append(
            {
                "student_id": user.id,
                "username": user.username,
                "is_active": user.is_active,
                "groups": groups_by_student.get(user.id, []),
                "attempts_count": entry["attempts"],
                "finished_attempts": entry["finished"],
                "stat_eligible_attempts_count": entry["stat_eligible"],
                "draft_attempts_count": entry["trainer_drafts"],
                "live_attempts_count": entry["live"],
                "variants_count": len(entry["variant_ids"]),
                "average_score": (
                    round(entry["score_sum"] / entry["scored_count"], 2)
                    if entry["scored_count"]
                    else None
                ),
                "average_test_score": (
                    round(entry["test_sum"] / entry["test_count"], 1)
                    if entry["test_count"]
                    else None
                ),
                "average_execution_time_minutes": (
                    round(entry["time_sum"] / entry["time_count"], 1)
                    if entry["time_count"]
                    else None
                ),
                "last_score": entry["last_score"],
                "last_test_score": entry["last_test_score"],
                "last_activity": entry["last_activity"],
                "subjects": sorted(entry["subjects"]),
            }
        )

    return {
        "group_id": group_id,
        "subject": subject,
        "students_count": len(students_data),
        "students": students_data,
    }


@router.get("/students/{student_id}/tasks")
async def get_student_tasks_analytics(
    student_id: uuid.UUID,
    subject: Optional[str] = Query(None, description="Предмет; пусто — все доступные"),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Срез по номерам заданий для одного ученика: как он решал каждое задание.

    Считаются только завершённые попытки. Для каждого номера задания возвращаются
    количество ответов по статусам, набранные баллы и доля от максимума.
    """
    if not await can_access_student(session, current_user, student_id):
        raise HTTPException(status_code=403, detail="Доступ запрещен")
    if subject is not None and not await has_subject(session, current_user, subject):
        raise HTTPException(status_code=403, detail="Предмет не назначен пользователю")

    student = (
        await session.execute(select(User).where(User.id == student_id))
    ).scalar_one_or_none()
    if student is None:
        raise HTTPException(status_code=404, detail="Ученик не найден")

    await finalize_expired_attempts(session, student_ids=[student_id])

    stmt = (
        select(StudentAnswer, Task)
        .join(TestAttempt, TestAttempt.id == StudentAnswer.attempt_id)
        .join(Task, Task.id == StudentAnswer.task_id)
        .outerjoin(Assignment, Assignment.id == TestAttempt.assignment_id)
        .where(
            TestAttempt.student_id == student_id,
            stat_eligible_sql(
                TestAttempt, func.coalesce(Assignment.mode, "exam")
            ),
            answer_content_sql_condition(),
        )
    )
    if subject is not None:
        stmt = stmt.where(Task.subject == subject)
    rows = (await session.execute(stmt)).all()
    attachment_flags = await fetch_answer_attachment_flags(
        session, [answer.id for answer, _ in rows]
    )

    stats: Dict[tuple, dict] = {}
    for answer, task in rows:
        if not answer_has_content(
            answer, has_attachments=answer.id in attachment_flags
        ):
            continue
        entry = stats.setdefault(
            (task.subject, task.number),
            {
                "total": 0,
                "correct": 0,
                "partial": 0,
                "incorrect": 0,
                "pending": 0,
                "points_earned": 0.0,
                "points_max": 0.0,
            },
        )
        # Pending — отдельный статус, не ошибка и не graded-знаменатель.
        if answer.status == "на_проверке":
            entry["pending"] += 1
            continue
        entry["total"] += 1
        if answer.status == "correct":
            entry["correct"] += 1
        elif answer.status == "partial":
            entry["partial"] += 1
        else:
            entry["incorrect"] += 1
        entry["points_earned"] += float(answer.points or 0)
        entry["points_max"] += task_max_points_for(task.number, task.key, task.max_score)

    tasks_data = []
    for (task_subject, task_number) in sorted(
        stats.keys(), key=lambda item: (item[0], item[1])
    ):
        entry = stats[(task_subject, task_number)]
        total = entry["total"]
        tasks_data.append(
            {
                "subject": task_subject,
                "task_number": task_number,
                "total_answers": total,
                "correct_answers": entry["correct"],
                "partial_answers": entry["partial"],
                "incorrect_answers": entry["incorrect"],
                "pending_answers": entry["pending"],
                "success_rate_percent": (
                    round(entry["correct"] / total * 100, 1) if total else 0.0
                ),
                "points_earned": round(entry["points_earned"], 2),
                "points_max": round(entry["points_max"], 2),
                "score_ratio_percent": (
                    round(entry["points_earned"] / entry["points_max"] * 100, 1)
                    if entry["points_max"] > 0
                    else 0.0
                ),
            }
        )

    total_answers = sum(item["total_answers"] for item in tasks_data)
    return {
        "student_id": student.id,
        "username": student.username,
        "subject": subject,
        "total_answers": total_answers,
        "correct_answers": sum(item["correct_answers"] for item in tasks_data),
        "partial_answers": sum(item["partial_answers"] for item in tasks_data),
        "incorrect_answers": sum(item["incorrect_answers"] for item in tasks_data),
        "pending_answers": sum(item["pending_answers"] for item in tasks_data),
        "tasks": tasks_data,
    }


@router.get("/students/{student_id}/criteria")
async def get_student_criteria_analytics(
    student_id: uuid.UUID,
    subject: Optional[str] = Query(None, description="Предмет; пусто — все доступные"),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Динамика ученика по критериям: балл по каждому критерию в каждой проверке."""
    if not await can_access_student(session, current_user, student_id):
        raise HTTPException(status_code=403, detail="Доступ запрещен")
    if subject is not None and not await has_subject(session, current_user, subject):
        raise HTTPException(status_code=403, detail="Предмет не назначен пользователю")

    student = (
        await session.execute(select(User).where(User.id == student_id))
    ).scalar_one_or_none()
    if student is None:
        raise HTTPException(status_code=404, detail="Ученик не найден")

    attempt_ids = list(
        (
            await session.execute(
                select(TestAttempt.id).where(TestAttempt.student_id == student_id)
            )
        ).scalars().all()
    )
    points: List[dict] = []
    if attempt_ids:
        stmt = (
            select(
                StudentAnswer.attempt_id,
                ReviewCriterionScore.criterion_code,
                ReviewCriterionScore.criterion_title,
                ReviewCriterionScore.max_points,
                ReviewCriterionScore.points,
            )
            .join(Review, Review.id == ReviewCriterionScore.review_id)
            .join(StudentAnswer, StudentAnswer.id == Review.student_answer_id)
            .join(Task, Task.id == StudentAnswer.task_id)
            .where(StudentAnswer.attempt_id.in_(attempt_ids))
        )
        if subject is not None:
            stmt = stmt.where(Task.subject == subject)
        rows = (await session.execute(stmt)).all()

        grouped: Dict[uuid.UUID, List[dict]] = {}
        for attempt_id, code, title, max_points, earned in rows:
            grouped.setdefault(attempt_id, []).append(
                {
                    "criterion_code": code,
                    "criterion_title": title,
                    "max_points": float(max_points or 0),
                    "points": float(earned or 0),
                }
            )

        if grouped:
            attempt_rows = (
                await session.execute(
                    select(TestAttempt, TestTemplate)
                    .join(TestTemplate, TestTemplate.id == TestAttempt.test_template_id)
                    .where(TestAttempt.id.in_(list(grouped.keys())))
                    .order_by(TestAttempt.started_at.asc())
                )
            ).all()
            for attempt, template in attempt_rows:
                test_score = None
                attempt_subject = template.subject
                if attempt.score is not None:
                    test_score = await convert_primary_score(
                        session, attempt_subject, template.year, int(round(attempt.score))
                    )
                points.append(
                    {
                        "attempt_id": attempt.id,
                        "test_template_id": attempt.test_template_id,
                        "variant_title": template.title,
                        "subject": attempt_subject,
                        "finished_at": attempt.finished_at,
                        "score": attempt.score,
                        "test_score": test_score,
                        "criteria": sorted(
                            grouped[attempt.id],
                            key=lambda item: (item["criterion_code"] or "", item["criterion_title"] or ""),
                        ),
                    }
                )

    return {
        "student_id": student_id,
        "username": student.username,
        "subject": subject,
        "points": points,
    }


@router.get("/assignments/{assignment_id}")
async def get_assignment_analytics(
    assignment_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher"))
):
    """
    Сводная статистика по конкретному назначению (варианту для группы):
    все ученики, которым назначен вариант, и их ПОСЛЕДНЯЯ попытка.
    Ученики, которые ещё не приступали, тоже попадают в список (has_attempt=false).
    """
    # 1. Проверяем назначение и принадлежность группы учителю
    assignment = (
        await session.execute(select(Assignment).where(Assignment.id == assignment_id))
    ).scalar_one_or_none()
    if not assignment:
        raise HTTPException(status_code=404, detail="Назначение не найдено")

    group = (
        await session.execute(select(Group).where(Group.id == assignment.group_id))
    ).scalar_one_or_none()

    user_is_admin = "admin" in [role.name for role in current_user.roles]
    if not user_is_admin and assignment.assigned_by != current_user.id:
        if group is None or group.teacher_id != current_user.id:
            raise HTTPException(status_code=403, detail="Доступ запрещен")

    # 2. Просроченные попытки закрываем до чтения матрицы: учитель сразу
    #    видит их как сданные, с проверенными сохранёнными ответами.
    await finalize_expired_attempts(session, assignment_ids=[assignment_id])

    # 3. Метаданные варианта: название и список заданий по порядку.
    template = (
        await session.execute(
            select(TestTemplate).where(TestTemplate.id == assignment.test_template_id)
        )
    ).scalar_one_or_none()

    tasks_meta, orders_by_task, max_score = await _load_tasks_meta(
        session, assignment.test_template_id
    )

    # 4. Кому назначен вариант: вся группа либо конкретный ученик.
    if assignment.group_id is not None:
        members_by_group = await _collect_group_members(session, [assignment.group_id])
        student_ids = members_by_group.get(assignment.group_id, [])
    elif assignment.student_id is not None:
        student_ids = [assignment.student_id]
    else:
        student_ids = []

    usernames = await _usernames_for(session, set(student_ids))

    # 5. Только последняя попытка каждого ученика по этому назначению.
    last, counts = await _last_attempts(session, [assignment_id])
    answers_by_attempt = await _answers_by_attempt(
        session, [attempt.id for attempt in last.values()]
    )
    answer_attachment_flags = await fetch_answer_attachment_flags(
        session,
        [
            answer.id
            for answer_map in answers_by_attempt.values()
            for answer in answer_map.values()
        ],
    )

    results = []
    test_cache: Dict[tuple, Optional[int]] = {}
    for student_id in student_ids:
        attempt = last.get((assignment_id, student_id))
        answer_map = answers_by_attempt.get(attempt.id, {}) if attempt else {}
        effective_score = effective_attempt_score(
            attempt,
            assignment.mode,
            graded_score_from_answers(
                list(answer_map.values()), answer_attachment_flags
            ) if attempt is not None and attempt.finished_at is None else None,
        )
        test_score = None
        if attempt is not None and template is not None:
            test_score = await _test_score_cached(
                session, test_cache, template.subject, template.year, effective_score
            )
        results.append(
            _submission(
                attempt,
                assignment_id=assignment_id,
                group_id=assignment.group_id,
                group_name=group.name if group is not None else None,
                student_id=student_id,
                username=usernames.get(student_id, "—"),
                mode=assignment.mode,
                attempts_count=counts.get((assignment_id, student_id), 0),
                answer_map=answer_map,
                orders_by_task=orders_by_task,
                test_score=test_score,
                attached_answer_ids=answer_attachment_flags,
            )
        )
    results.sort(key=lambda item: item["username"].lower())

    return {
        "assignment_id": assignment_id,
        "test_template_id": assignment.test_template_id,
        "variant_title": template.title if template is not None else None,
        "mode": assignment.mode,
        "group_id": assignment.group_id,
        "group_name": group.name if group is not None else None,
        "deadline": assignment.deadline,
        "max_score": max_score,
        "tasks": tasks_meta,
        "assigned_count": len(results),
        "submissions_count": sum(1 for item in results if item["has_attempt"]),
        "submissions": results,
    }


async def _authorize_variant_template(
    test_template_id: int,
    session: AsyncSession,
    current_user: User,
) -> TestTemplate:
    template = (
        await session.execute(select(TestTemplate).where(TestTemplate.id == test_template_id))
    ).scalar_one_or_none()
    if template is None:
        raise HTTPException(status_code=404, detail="Вариант не найден")
    if not await has_subject(session, current_user, template.subject):
        raise HTTPException(status_code=403, detail="Предмет не назначен пользователю")
    if not await can_access_variant(session, current_user, template):
        raise HTTPException(status_code=403, detail="Нет доступа к варианту")
    return template


@router.get("/variants/{test_template_id}")
async def get_variant_analytics(
    test_template_id: int,
    assignment_id: Optional[int] = Query(None),
    group_id: Optional[int] = Query(None, description="Показывать только выбранную группу"),
    without_group: bool = Query(False),
    student_ids: Optional[str] = Query(None, description="CSV UUID учеников"),
    attempt_rule: str = Query("last_finished"),
    best_by_task: bool = Query(False),
    status: str = Query("all"),
    mode: str = Query("all", description="legacy default: все режимы; exam/simulation/trainer/control — явно"),
    date_from: Optional[date] = Query(
        None,
        description="Начало периода (включительно, naive UTC) по TestAttempt.started_at",
    ),
    date_to: Optional[date] = Query(
        None,
        description="Конец периода (день включительно, naive UTC) по дате попытки",
    ),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Аналитика по варианту (legacy-контракт: полный список без пагинации)."""
    template = await _authorize_variant_template(test_template_id, session, current_user)
    validate_date_range(date_from, date_to)
    return await build_variant_overview(
        session, current_user, template,
        assignment_id=assignment_id,
        group_id=group_id,
        without_group=without_group,
        student_ids_raw=student_ids,
        attempt_rule=attempt_rule,
        best_by_task=best_by_task,
        status_filter=status,
        mode=mode,
        date_from=date_from,
        date_to=date_to,
        paginate=False,
    )


@router.get("/variants/{test_template_id}/overview")
async def get_variant_analytics_overview(
    test_template_id: int,
    assignment_id: Optional[int] = Query(None),
    group_id: Optional[int] = Query(None),
    without_group: bool = Query(False),
    student_ids: Optional[str] = Query(None),
    attempt_rule: str = Query("last_finished"),
    best_by_task: bool = Query(False),
    status: str = Query("all"),
    mode: str = Query("control", description="По умолчанию exam/simulation; trainer и all — явно"),
    date_from: Optional[date] = Query(
        None,
        description="Начало периода (включительно, naive UTC) по TestAttempt.started_at",
    ),
    date_to: Optional[date] = Query(
        None,
        description="Конец периода (день включительно, naive UTC) по дате попытки",
    ),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Основной контракт аналитики варианта (ТЗ №3, этап 1, с пагинацией)."""
    template = await _authorize_variant_template(test_template_id, session, current_user)
    validate_date_range(date_from, date_to)
    return await build_variant_overview(
        session, current_user, template,
        assignment_id=assignment_id,
        group_id=group_id,
        without_group=without_group,
        student_ids_raw=student_ids,
        attempt_rule=attempt_rule,
        best_by_task=best_by_task,
        status_filter=status,
        mode=mode,
        date_from=date_from,
        date_to=date_to,
        page=page,
        page_size=page_size,
        paginate=True,
    )


@router.get("/dynamics")
async def get_analytics_dynamics(
    subject: str = Query(..., description="Предмет среза (обязателен)"),
    test_template_id: Optional[int] = Query(None, description="Ограничить вариантом"),
    student_id: Optional[uuid.UUID] = Query(
        None, description="Один ученик; взаимоисключающе с group_id"
    ),
    group_id: Optional[int] = Query(
        None, description="Группа; взаимоисключающе с student_id"
    ),
    assignment_id: Optional[int] = Query(None, description="Ограничить назначением"),
    mode: str = Query(
        "control",
        description="control (exam/simulation) по умолчанию; exam/simulation/trainer/all — явно",
    ),
    attempt_rule: str = Query(
        "all",
        description="all|last_finished|best_finished|first_finished",
    ),
    period_granularity: str = Query(
        "day",
        description="Гранулярность group_time_series: day (default) | week; периоды UTC",
    ),
    date_from: Optional[date] = Query(
        None,
        description="Начало когорты (день включительно, naive UTC) по TestAttempt.started_at",
    ),
    date_to: Optional[date] = Query(
        None,
        description="Конец когорты (день включительно, naive UTC) по TestAttempt.started_at",
    ),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Динамика результатов (ТЗ №3, этап 2).

    Возвращает завершённые попытки как точки (``attempt_id``, баллы, сырой
    процент), серии пересдач ``(student_id, subject, test_template_id)``,
    групповой агрегат по показателям учеников и тепловую карту заданий.
    ``date_from``/``date_to`` задают когорту по дате начала попытки (день
    включительно, naive UTC): точки и метрики считаются по завершённым попыткам
    этой когорты, а ``started``/``completed`` в ``group_time_series`` — по всем
    попыткам той же когорты с корзиной по ``started_at``. ``на_проверке``
    исключён из graded-знаменателя, ``mastery`` — отдельное поле.
    """
    return await build_dynamics_report(
        session,
        current_user,
        subject,
        test_template_id=test_template_id,
        student_id=student_id,
        group_id=group_id,
        assignment_id=assignment_id,
        mode=mode,
        attempt_rule=attempt_rule,
        period_granularity=period_granularity,
        date_from=date_from,
        date_to=date_to,
    )


@router.get("/students/{student_id}")
async def get_student_analytics(
    student_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Статистика успеваемости ученика:
    все его завершенные и текущие попытки, средний балл.

    Доступ: ученик — только себе; учитель — своим ученикам и участникам своих
    групп; администратор — любому (см. ``app.api.access.can_access_student``).
    """
    if student_id != current_user.id and not await can_access_student(
        session, current_user, student_id
    ):
        raise HTTPException(status_code=403, detail="Доступ запрещен")

    # Проверяем существование ученика
    student_stmt = select(User).where(User.id == student_id)
    student_res = await session.execute(student_stmt)
    student = student_res.scalar_one_or_none()
    if not student:
        raise HTTPException(status_code=404, detail="Ученик не найден")

    # Просроченные попытки закрываем, чтобы карточка ученика показывала
    # актуальные завершённые работы и средний балл.
    await finalize_expired_attempts(session, student_ids=[student_id])

    # Получаем все попытки ученика вместе с режимом назначения.
    attempts_stmt = (
        select(TestAttempt, Assignment)
        .outerjoin(Assignment, Assignment.id == TestAttempt.assignment_id)
        .where(TestAttempt.student_id == student_id)
        .order_by(TestAttempt.started_at.desc())
    )
    res = await session.execute(attempts_stmt)
    attempt_rows = res.all()
    attempts = [att for att, _ in attempt_rows]
    derived_scores = await load_graded_scores_by_attempt(
        session,
        [
            att.id
            for att, assignment in attempt_rows
            if att.finished_at is None
            and attempt_is_stat_eligible(
                None,
                normalize_mode(assignment.mode if assignment is not None else None),
            )
        ],
    )

    # Предмет и год варианта нужны для шкалы перевода баллов (ТЗ, раздел 12).
    template_ids = {att.test_template_id for att in attempts}
    templates: Dict[int, TestTemplate] = {}
    if template_ids:
        template_rows = (
            await session.execute(select(TestTemplate).where(TestTemplate.id.in_(template_ids)))
        ).scalars().all()
        templates = {template.id: template for template in template_rows}
    max_scores = await _max_scores_for_templates(session, template_ids)
    groups_by_student = await _groups_for_students(session, [student_id], current_user)
    groups = groups_by_student.get(student_id, [])

    attempts_data = []
    total_score = 0.0
    scored_count = 0
    finished_count = 0
    trainer_drafts_count = 0
    live_count = 0
    stat_eligible_count = 0
    test_scores: list[int] = []
    test_cache: Dict[tuple, Optional[int]] = {}

    for att, assignment in attempt_rows:
        mode = normalize_mode(assignment.mode if assignment is not None else None)
        eligible = attempt_is_stat_eligible(att.finished_at, mode)
        score = effective_attempt_score(att, mode, derived_scores.get(att.id))
        if att.finished_at is not None:
            finished_count += 1
        elif eligible:
            trainer_drafts_count += 1
        else:
            live_count += 1
        if eligible:
            stat_eligible_count += 1
            if score is not None:
                total_score += score
                scored_count += 1

        template = templates.get(att.test_template_id)
        attempt_subject = template.subject if template is not None else None
        test_score = None
        if template is not None and eligible:
            test_score = await _test_score_cached(
                session, test_cache, attempt_subject, template.year, score
            )
        if test_score is not None:
            test_scores.append(test_score)

        execution_time_minutes = None
        if att.finished_at is not None and att.started_at is not None:
            delta = att.finished_at - att.started_at
            execution_time_minutes = round(delta.total_seconds() / 60, 1)

        attempts_data.append({
            "attempt_id": att.id,
            "test_template_id": att.test_template_id,
            "variant_title": template.title if template is not None else None,
            "subject": attempt_subject,
            "mode": mode,
            "score": score,
            "test_score": test_score,
            "max_score": max_scores.get(att.test_template_id),
            "execution_time_minutes": execution_time_minutes,
            "started_at": att.started_at,
            "finished_at": att.finished_at,
            "is_finished": att.finished_at is not None,
            "is_draft": att.finished_at is None,
            "stat_eligible": eligible,
            "is_live_only": attempt_is_live_only(att.finished_at, mode),
            "status": "finished" if att.finished_at is not None else "in_progress",
        })

    avg_score = round(total_score / scored_count, 2) if scored_count > 0 else 0.0
    avg_test_score = round(sum(test_scores) / len(test_scores), 1) if test_scores else None

    return {
        "student_id": student.id,
        "username": student.username,
        "groups": groups,
        "total_attempts": len(attempts),
        "finished_attempts": finished_count,
        "stat_eligible_attempts_count": stat_eligible_count,
        "draft_attempts_count": trainer_drafts_count,
        "live_attempts_count": live_count,
        "average_score": avg_score,
        "average_test_score": avg_test_score,
        "attempts": attempts_data
    }


@router.get("/groups/{group_id}/tasks-stats")
async def get_group_tasks_statistics(
    group_id: int,
    subject: Optional[str] = Query(None, description="Фильтровать по предмету"),
    attempt_rule: Optional[str] = Query(None, description="Опционально: last_finished|best_finished|first_finished|all"),
    date_from: Optional[date] = Query(
        None,
        description="Начало периода (включительно, naive UTC) по TestAttempt.started_at",
    ),
    date_to: Optional[date] = Query(
        None,
        description="Конец периода (день включительно, naive UTC) по дате попытки",
    ),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher"))
):
    """
    Сводка по номерам заданий ЕГЭ (1-27) для группы.
    Legacy-совместимый контракт; опционально поддерживает attempt_rule/date_from/date_to.
    """
    group_stmt = select(Group).where(Group.id == group_id)
    group_res = await session.execute(group_stmt)
    group = group_res.scalar_one_or_none()
    if not group or (group.teacher_id != current_user.id and not is_admin(current_user)):
        raise HTTPException(status_code=403, detail="Группа не найдена или нет доступа")

    validate_date_range(date_from, date_to)
    if attempt_rule is not None and attempt_rule not in {
        "last_finished", "best_finished", "first_finished", "all",
    }:
        raise HTTPException(status_code=422, detail="Некорректный attempt_rule")

    group_assignment_ids = list(
        (
            await session.execute(
                select(Assignment.id).where(Assignment.group_id == group_id)
            )
        ).scalars().all()
    )
    await finalize_expired_attempts(session, assignment_ids=group_assignment_ids)

    start = _dt_start(date_from)
    end = _dt_end_exclusive(date_to)

    allowed_attempt_ids = None
    if attempt_rule:
        attempts_stmt = (
            select(TestAttempt)
            .join(group_students, group_students.c.student_id == TestAttempt.student_id)
            .where(group_students.c.group_id == group_id)
        )
        if subject is not None:
            attempts_stmt = attempts_stmt.join(
                TestTemplate, TestTemplate.id == TestAttempt.test_template_id
            ).where(TestTemplate.subject == subject)
        if start is not None:
            attempts_stmt = attempts_stmt.where(TestAttempt.started_at >= start)
        if end is not None:
            attempts_stmt = attempts_stmt.where(
                func.coalesce(TestAttempt.finished_at, TestAttempt.started_at) < end
            )
        attempts_stmt = attempts_stmt.order_by(
            TestAttempt.started_at.asc(), TestAttempt.id.asc()
        ).limit(MAX_ATTEMPT_ROWS + 1)
        group_attempts = list((await session.execute(attempts_stmt)).scalars().all())
        if len(group_attempts) > MAX_ATTEMPT_ROWS:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Слишком много попыток группы: максимум {MAX_ATTEMPT_ROWS}. "
                    "Уточните период"
                ),
            )
        assignment_modes = await load_assignment_modes(session, group_attempts)
        selection_scores = await load_selection_scores_by_attempt(
            session, group_attempts, assignment_modes=assignment_modes
        )
        if attempt_rule == "all":
            # «Все попытки» — все stat-eligible: завершённые control и
            # trainer-черновики; live-only exam/simulation исключены.
            allowed_attempt_ids = {
                attempt.id
                for attempt in group_attempts
                if attempt_is_stat_eligible(
                    attempt.finished_at,
                    assignment_modes.get(
                        attempt.assignment_id,
                        getattr(attempt, "mode", None),
                    ),
                )
            }
        else:
            # Группировка включает test_template_id: при assignment_id=NULL
            # попытки разных вариантов не должны схлопываться в одну группу.
            allowed_attempt_ids = allowed_attempt_ids_by_rule(
                group_attempts,
                attempt_rule,
                assignment_modes=assignment_modes,
                scores=selection_scores,
            )

    stmt = (
        select(
            Task.subject,
            Task.number,
            Task.key,
            Task.max_score,
            Task.id,
            StudentAnswer.status,
            StudentAnswer.is_correct,
            func.count(StudentAnswer.id),
            func.coalesce(func.sum(StudentAnswer.points), 0.0),
        )
        .join(TestAttempt, TestAttempt.id == StudentAnswer.attempt_id)
        .join(Task, Task.id == StudentAnswer.task_id)
        .outerjoin(Assignment, Assignment.id == TestAttempt.assignment_id)
        .join(group_students, group_students.c.student_id == TestAttempt.student_id)
        .where(
            group_students.c.group_id == group_id,
            answer_content_sql_condition(),
            stat_eligible_sql(
                TestAttempt, func.coalesce(Assignment.mode, "exam")
            ),
        )
    )
    if subject is not None:
        stmt = stmt.where(Task.subject == subject)
    if start is not None:
        stmt = stmt.where(TestAttempt.started_at >= start)
    if end is not None:
        stmt = stmt.where(func.coalesce(TestAttempt.finished_at, TestAttempt.started_at) < end)
    if allowed_attempt_ids is not None:
        stmt = stmt.where(StudentAnswer.attempt_id.in_(allowed_attempt_ids))
    stmt = (
        stmt.group_by(
            Task.subject,
            Task.number,
            Task.key,
            Task.max_score,
            Task.id,
            StudentAnswer.status,
            StudentAnswer.is_correct,
        )
        .limit(MAX_AGG_ROWS + 1)
    )
    grouped_rows = list((await session.execute(stmt)).all())
    if len(grouped_rows) > MAX_AGG_ROWS:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Слишком много групп ответов в срезе: максимум {MAX_AGG_ROWS}. "
                "Уточните период или предмет"
            ),
        )

    stats: Dict[tuple, dict] = {}
    pending_counts: Dict[tuple, int] = {}
    for (
        task_subject,
        task_number,
        task_key,
        task_max_score,
        _task_id,
        answer_status,
        is_correct,
        count,
        points_sum,
    ) in grouped_rows:
        answer_key = (task_subject, task_number)
        count = int(count or 0)
        # Unified rule: pending не попадает в graded-строки и знаменатель.
        if answer_status == "на_проверке":
            pending_counts[answer_key] = pending_counts.get(answer_key, 0) + count
            continue
        entry = stats.setdefault(
            answer_key,
            {"total": 0, "correct": 0, "points_earned": 0.0, "points_max": 0.0},
        )
        max_points = float(task_max_points_for(task_number, task_key, task_max_score) or 1)
        entry["total"] += count
        entry["correct"] += count if is_correct else 0
        entry["points_earned"] += float(points_sum or 0)
        entry["points_max"] += max_points * count

    formatted_stats = []
    all_keys = sorted(set(stats.keys()) | set(pending_counts.keys()), key=lambda item: (item[0], item[1]))
    for (task_subject, task_num) in all_keys:
        entry = stats.get((task_subject, task_num), {
            "total": 0, "correct": 0, "points_earned": 0.0, "points_max": 0.0,
        })
        total = entry["total"]
        correct = entry["correct"]
        earned = entry["points_earned"]
        max_points_total = entry["points_max"]
        pending_count = pending_counts.get((task_subject, task_num), 0)
        success_rate = round((correct / total) * 100, 1) if total > 0 else None
        score_ratio = round((earned / max_points_total) * 100, 1) if max_points_total > 0 else None
        formatted_stats.append({
            "subject": task_subject,
            "task_number": task_num,
            "total_answers": total,
            "correct_answers": correct,
            "success_rate_percent": success_rate,
            "points_earned": round(earned, 2),
            "points_max": round(max_points_total, 2),
            "score_ratio_percent": score_ratio,
            "pending_count": pending_count,
        })

    response = {
        "group_id": group_id,
        "group_name": group.name,
        "subject": subject,
        "tasks_statistics": formatted_stats
    }
    if attempt_rule is not None:
        response["attempt_rule"] = attempt_rule
    return response


@router.get("/attempts/{attempt_id}/details")
async def get_attempt_details(
    attempt_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher"))
):
    """
    Детальный разбор конкретной попытки ученика:
    какое задание было, что ответил ученик, был ли ответ правильным и каков эталон.
    """
    # 1. Ищем попытку
    attempt_stmt = select(TestAttempt).where(TestAttempt.id == attempt_id)
    attempt_res = await session.execute(attempt_stmt)
    attempt = attempt_res.scalar_one_or_none()
    if not attempt:
        raise HTTPException(status_code=404, detail="Попытка не найдена")

    # 2. Учитель видит только попытки своих учеников и участников своих групп
    #    (админ — любые). Иначе — 403.
    if not await can_access_student(session, current_user, attempt.student_id):
        raise HTTPException(status_code=403, detail="Доступ запрещен")

    # 3. Если время на вариант истекло, попытка должна быть уже завершена.
    await finalize_expired_attempts(session, student_ids=[attempt.student_id])
    await session.refresh(attempt)

    # 4. Получаем ответы ученика по этой попытке вместе с данными задач
    answers_stmt = (
        select(StudentAnswer, Task)
        .join(Task, Task.id == StudentAnswer.task_id)
        .where(StudentAnswer.attempt_id == attempt_id)
    )
    res = await session.execute(answers_stmt)
    rows = res.all()

    detailed_answers = []
    for ans, task in rows:
        detailed_answers.append({
            "task_id": task.id,
            "task_number": task.number,
            "task_text": task.text,
            "user_answer": ans.user_answer,
            "correct_answer": task.key,
            "is_correct": ans.is_correct,
            "status": ans.status,
            "points": ans.points,
            "answered_at": ans.answered_at
        })

    return {
        "attempt_id": attempt.id,
        "student_id": attempt.student_id,
        "test_template_id": attempt.test_template_id,
        "score": attempt.score,
        "started_at": attempt.started_at,
        "finished_at": attempt.finished_at,
        "answers": detailed_answers
    }
