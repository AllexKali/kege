"""Общие расчёты аналитики варианта и groups-отчётов (ТЗ №3, этап 1)."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta
from typing import Dict, Optional
import uuid

from fastapi import HTTPException
from sqlalchemy import and_, case, func, literal_column, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.access import (
    can_access_student,
    can_access_variant,
    has_subject,
    is_admin,
)
from app.api.score_scales import convert_primary_score
from app.core.grading import STATUS_AWAITING_REVIEW, task_max_points_for
from app.services.answer_content import (
    answer_has_content,
    fetch_answer_attachment_flags,
)
from app.services.attempt_finalizer import finalize_expired_attempts
from app.services.attempt_scoring import load_selection_scores_by_attempt
from app.services.stat_eligibility import (
    attempt_is_live_only,
    attempt_is_stat_eligible,
    attempt_mode,
    attempt_stat_eligible,
    is_trainer_mode,
    live_only_sql,
    normalize_mode,
    stat_eligible_sql,
)
from app.core.mastery import (
    Aggregate,
    Observation,
    aggregate,
    baseline_percent,
    baseline_value,
    mastery_percent as calc_mastery_percent,
    observation_value,
    raw_score_percent,
)
from app.models.models import (
    AnswerAttachment,
    Assignment,
    Group,
    StudentAnswer,
    Task,
    TestAttempt,
    TestTemplate,
    TestTemplateTask,
    User,
    group_students,
)

ATTEMPT_RULES = {"last_finished", "best_finished", "first_finished", "all"}
STATUS_FILTERS = {"all", "not_started", "in_progress", "finished", "pending_review"}
MODE_FILTERS = {"control", "exam", "simulation", "trainer", "all"}
MAX_STUDENT_IDS = 200
MAX_SCOPE_ROWS = 2000
MAX_MATRIX_CELLS = 10000
MAX_ATTEMPT_ROWS = 10000
MAX_ANSWER_ROWS = 50000
MAX_AGG_ROWS = 10000
# Ячейки тепловой карты динамики: ключ — (вариант, задание, позиция).
MAX_HEATMAP_ROWS = 5000
# Ключ серии пересдач: один вариант одного ученика, независимо от назначения.
DYNAMICS_SERIES_KEY_FORMAT = "student_id:subject:test_template_id"
DYNAMICS_DEFAULT_ATTEMPT_RULE = "all"
# Гранулярности групповой time-series динамики (UTC).
DYNAMICS_PERIOD_GRANULARITIES = {"day", "week"}
MAX_TIME_SERIES_PERIODS = 800


def parse_csv_uuids(raw: Optional[str]) -> list[uuid.UUID]:
    if not raw:
        return []
    out: list[uuid.UUID] = []
    seen: set[uuid.UUID] = set()
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            value = uuid.UUID(part)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Некорректный student_ids") from exc
        if value not in seen:
            seen.add(value)
            out.append(value)
    if len(out) > MAX_STUDENT_IDS:
        raise HTTPException(
            status_code=422,
            detail=f"Слишком много учеников в фильтре: максимум {MAX_STUDENT_IDS}",
        )
    return out


async def ensure_students_access(
    session: AsyncSession,
    current_user: User,
    student_ids: list[uuid.UUID],
) -> None:
    """Проверка доступа к выбранным ученикам за два запроса вместо N+1."""
    if is_admin(current_user):
        return
    needed = {sid for sid in student_ids if sid != current_user.id}
    if not needed:
        return

    owned = set(
        (
            await session.execute(
                select(User.id).where(
                    User.id.in_(needed),
                    User.created_by_id == current_user.id,
                )
            )
        ).scalars().all()
    )
    remaining = needed - owned
    if not remaining:
        return
    in_groups = set(
        (
            await session.execute(
                select(group_students.c.student_id)
                .join(Group, Group.id == group_students.c.group_id)
                .where(
                    group_students.c.student_id.in_(remaining),
                    Group.teacher_id == current_user.id,
                )
            )
        ).scalars().all()
    )
    if remaining - in_groups:
        raise HTTPException(status_code=403, detail="Доступ запрещён")


def _dt_start(d):
    if d is None:
        return None
    if isinstance(d, datetime):
        return d
    return datetime.combine(d, time.min)


def _dt_end_exclusive(d):
    if d is None:
        return None
    if isinstance(d, datetime):
        return d
    return datetime.combine(d + timedelta(days=1), time.min)


def validate_date_range(date_from, date_to) -> None:
    if date_from is not None and date_to is not None and date_from > date_to:
        raise HTTPException(status_code=422, detail="date_from не может быть больше date_to")


def answer_content_sql_condition():
    """SQL-версия ``answer_has_content`` для фильтрации до загрузки строк.

    Учитывает текст/код/комментарий, непустой payload, вложение, баллы,
    вердикт и статусы ``correct``/``partial``. Точная проверка пустых
    вложенных структур payload всё равно выполняется в Python там, где
    ответы загружаются целиком.
    """
    attachment_exists = (
        select(AnswerAttachment.id)
        .where(AnswerAttachment.answer_id == StudentAnswer.id)
        .exists()
    )
    payload_content_path = literal_column(
        "'$.** ? ((@.type() == \"string\" && @ like_regex \"[^[:space:]]\") "
        "|| @.type() == \"number\" || @.type() == \"boolean\")'::jsonpath"
    )
    return or_(
        func.trim(func.coalesce(StudentAnswer.user_answer, "")) != "",
        func.trim(func.coalesce(StudentAnswer.code, "")) != "",
        func.trim(func.coalesce(StudentAnswer.comment, "")) != "",
        and_(
            StudentAnswer.payload.isnot(None),
            func.jsonb_path_exists(StudentAnswer.payload, payload_content_path),
        ),
        StudentAnswer.points > 0,
        StudentAnswer.is_correct.is_(True),
        StudentAnswer.status.in_(("correct", "partial")),
        attachment_exists,
    )


def accessible_students_subquery(current_user: User):
    """Доступные учителю ученики (созданы им или состоят в его группах)."""
    if is_admin(current_user):
        return None
    owned = select(User.id.label("student_id")).where(
        User.created_by_id == current_user.id
    )
    grouped = (
        select(group_students.c.student_id.label("student_id"))
        .join(Group, Group.id == group_students.c.group_id)
        .where(Group.teacher_id == current_user.id)
    )
    return owned.union(grouped).subquery()


def status_for_points(points: Optional[float], max_points: float, raw_status: Optional[str], has_answer: bool) -> str:
    if not has_answer and not (points is not None and points > 0):
        return "no_answer"
    if raw_status == STATUS_AWAITING_REVIEW:
        return STATUS_AWAITING_REVIEW
    if points is None:
        # answered but no points/status yet - treat as incorrect-like fallback
        return "incorrect"
    if max_points > 0 and points >= max_points:
        return "correct"
    if points > 0:
        return "partial"
    return "incorrect"


def attempt_display_status(attempt: Optional[TestAttempt], answer_statuses: list[str]) -> str:
    if attempt is None:
        return "not_started"
    if attempt.finished_at is None:
        return "in_progress"
    if any(s == STATUS_AWAITING_REVIEW for s in answer_statuses):
        return "pending_review"
    return "finished"


async def load_task_rows(session: AsyncSession, test_template_id: int) -> list[tuple[Task, int]]:
    rows = (await session.execute(
        select(Task, TestTemplateTask.order)
        .join(TestTemplateTask, TestTemplateTask.task_id == Task.id)
        .where(TestTemplateTask.test_template_id == test_template_id)
        .order_by(TestTemplateTask.order)
    )).all()
    return list(rows)


async def load_task_rows_for_templates(
    session: AsyncSession, test_template_ids: list[int]
) -> Dict[int, list[tuple[Task, int]]]:
    """Задания всех перечисленных вариантов одним запросом (без N+1)."""
    if not test_template_ids:
        return {}
    rows = (await session.execute(
        select(TestTemplateTask.test_template_id, Task, TestTemplateTask.order)
        .join(Task, Task.id == TestTemplateTask.task_id)
        .where(TestTemplateTask.test_template_id.in_(test_template_ids))
        .order_by(TestTemplateTask.test_template_id, TestTemplateTask.order)
    )).all()
    grouped: Dict[int, list[tuple[Task, int]]] = {
        template_id: [] for template_id in test_template_ids
    }
    for template_id, task, order in rows:
        grouped[template_id].append((task, order))
    return grouped


def build_tasks_meta(task_rows: list[tuple[Task, int]]) -> tuple[list[dict], Dict[uuid.UUID, list[int]], int]:
    tasks_meta = []
    orders_by_task: Dict[uuid.UUID, list[int]] = {}
    for task, order in task_rows:
        max_points = task_max_points_for(task.number, task.key, task.max_score)
        tasks_meta.append({
            "order": order,
            "task_id": task.id,
            "number": task.number,
            "max_points": max_points,
            "correct_answer": task.key,
        })
        orders_by_task.setdefault(task.id, []).append(order)
    max_score = sum(t["max_points"] for t in tasks_meta)
    return tasks_meta, orders_by_task, max_score


async def load_scope_assignments(
    session: AsyncSession,
    current_user: User,
    test_template_id: int,
    *,
    assignment_id: Optional[int] = None,
    group_id: Optional[int] = None,
    without_group: bool = False,
    selected_student_ids: Optional[list[uuid.UUID]] = None,
    mode: str = "control",
) -> list[Assignment]:
    stmt = select(Assignment).where(Assignment.test_template_id == test_template_id)
    if mode == "control":
        stmt = stmt.where(Assignment.mode.in_(["exam", "simulation"]))
    elif mode != "all":
        stmt = stmt.where(Assignment.mode == mode)
    if assignment_id is not None:
        stmt = stmt.where(Assignment.id == assignment_id)
    if group_id is not None:
        stmt = stmt.where(Assignment.group_id == group_id)
    assignments = list((await session.execute(stmt)).scalars().all())

    # If specific students requested and no explicit assignment/group filter,
    # keep assignments that can actually address those students (direct or group-based).
    if selected_student_ids and assignment_id is None and group_id is None and not without_group:
        group_ids = [a.group_id for a in assignments if a.group_id is not None]
        members_by_group = await collect_group_members(session, group_ids)
        selected_set = set(selected_student_ids)
        filtered = []
        for a in assignments:
            if a.student_id is not None and a.student_id in selected_set:
                filtered.append(a)
            elif a.group_id is not None and selected_set.intersection(members_by_group.get(a.group_id, [])):
                filtered.append(a)
        assignments = filtered

    if not is_admin(current_user):
        group_ids = {a.group_id for a in assignments if a.group_id is not None}
        groups_by_id: Dict[int, Group] = {}
        if group_ids:
            rows = (await session.execute(select(Group).where(Group.id.in_(group_ids)))).scalars().all()
            groups_by_id = {g.id: g for g in rows}
        assignments = [
            a for a in assignments
            if a.assigned_by == current_user.id
            or (a.group_id is not None and groups_by_id.get(a.group_id) is not None and groups_by_id[a.group_id].teacher_id == current_user.id)
        ]
    return assignments


async def collect_group_members(session: AsyncSession, group_ids: list[int]) -> Dict[int, list[uuid.UUID]]:
    if not group_ids:
        return {}
    rows = (await session.execute(
        select(group_students.c.group_id, group_students.c.student_id)
        .where(group_students.c.group_id.in_(group_ids))
    )).all()
    members: Dict[int, list[uuid.UUID]] = {}
    for gid, sid in rows:
        members.setdefault(gid, []).append(sid)
    return members


async def build_scope_rows(
    session: AsyncSession,
    current_user: User,
    assignments: list[Assignment],
    *,
    without_group: bool = False,
    selected_student_ids: Optional[list[uuid.UUID]] = None,
) -> list[dict]:
    """Строки области: одна на пару (назначение, ученик), срез и проверка прав."""
    group_ids = [a.group_id for a in assignments if a.group_id is not None]
    members_by_group = await collect_group_members(session, group_ids)
    selected_set = set(selected_student_ids or [])

    # IDOR guard for explicitly selected students (batch, without N+1)
    if selected_student_ids:
        await ensure_students_access(session, current_user, selected_student_ids)

    # For the "без группы" slice, students with an attempt on a group assignment
    # but no longer in that assignment's group are also part of the scope.
    attempt_students_by_assignment: Dict[int, set[uuid.UUID]] = {}
    if without_group:
        assignment_ids = [a.id for a in assignments]
        if assignment_ids:
            attempt_stmt = (
                select(TestAttempt.assignment_id, TestAttempt.student_id)
                .where(TestAttempt.assignment_id.in_(assignment_ids))
                .distinct()
                .order_by(TestAttempt.assignment_id, TestAttempt.student_id)
                .limit(MAX_SCOPE_ROWS + 1)
            )
            accessible = accessible_students_subquery(current_user)
            if accessible is not None:
                attempt_stmt = attempt_stmt.where(
                    or_(
                        TestAttempt.student_id == current_user.id,
                        TestAttempt.student_id.in_(select(accessible.c.student_id)),
                    )
                )
            attempt_rows = (await session.execute(attempt_stmt)).all()
            if len(attempt_rows) > MAX_SCOPE_ROWS:
                raise HTTPException(
                    status_code=422,
                    detail=(
                        f"Слишком много учеников без группы: максимум {MAX_SCOPE_ROWS}. "
                        "Уточните назначение или группу"
                    ),
                )
            for aid, sid in attempt_rows:
                attempt_students_by_assignment.setdefault(aid, set()).add(sid)

    rows: list[dict] = []
    seen: set[tuple[int, uuid.UUID]] = set()
    for a in assignments:
        if a.group_id is not None:
            group_members = members_by_group.get(a.group_id, [])
            if without_group:
                # «Без группы» относительно назначения: не состоящие в его группе.
                group_member_set = set(group_members)
                members = sorted(
                    attempt_students_by_assignment.get(a.id, set()) - group_member_set,
                    key=str,
                )
            else:
                members = group_members
        elif a.student_id is not None:
            # Индивидуальное назначение включается в «без группы», даже если
            # ученик состоит в какой-либо другой группе.
            members = [a.student_id]
        else:
            members = []
        for sid in members:
            key = (a.id, sid)
            if key in seen:
                continue
            if selected_student_ids and sid not in selected_set:
                continue
            seen.add(key)
            rows.append({
                "assignment_id": a.id,
                "student_id": sid,
                # В срезе «без группы» ученик группы не считается её участником.
                "group_id": None if (without_group and a.group_id is not None) else a.group_id,
                "assignment_group_id": a.group_id,
                "mode": a.mode,
            })
    # Roster/результаты не должны содержать учеников вне зоны доступа учителя
    # (иначе переход в разбор попытки даёт 403). Админ видит всех.
    if rows and not is_admin(current_user):
        candidate_ids = {row["student_id"] for row in rows}
        accessible = accessible_students_subquery(current_user)
        accessible_ids: set[uuid.UUID] = {current_user.id}
        if accessible is not None:
            accessible_ids.update(
                (
                    await session.execute(
                        select(accessible.c.student_id).where(
                            accessible.c.student_id.in_(candidate_ids)
                        )
                    )
                ).scalars().all()
            )
        rows = [row for row in rows if row["student_id"] in accessible_ids]
    return rows

async def fetch_attempts_for_scope(
    session: AsyncSession,
    assignment_ids: list[int],
    student_ids: list[uuid.UUID],
    *,
    date_from=None,
    date_to=None,
) -> list[TestAttempt]:
    """Попытки среза в пределах периода; строгий лимит вместо молчаливого усечения."""
    if not assignment_ids or not student_ids:
        return []
    stmt = select(TestAttempt).where(
        TestAttempt.assignment_id.in_(assignment_ids),
        TestAttempt.student_id.in_(student_ids),
    )
    start = _dt_start(date_from)
    end = _dt_end_exclusive(date_to)
    if start is not None:
        stmt = stmt.where(TestAttempt.started_at >= start)
    if end is not None:
        stmt = stmt.where(func.coalesce(TestAttempt.finished_at, TestAttempt.started_at) < end)
    stmt = stmt.order_by(TestAttempt.started_at.asc(), TestAttempt.id.asc()).limit(MAX_ATTEMPT_ROWS + 1)
    rows = list((await session.execute(stmt)).scalars().all())
    if len(rows) > MAX_ATTEMPT_ROWS:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Слишком много попыток в срезе: максимум {MAX_ATTEMPT_ROWS}. "
                "Уточните период, назначение или учеников"
            ),
        )
    return rows


async def fetch_all_time_attempt_counts(
    session: AsyncSession,
    assignment_ids: list[int],
    student_ids: list[uuid.UUID],
) -> Dict[tuple[int, uuid.UUID], int]:
    """Число всех попыток (без фильтра периода) — SQL-агрегация без загрузки строк."""
    if not assignment_ids or not student_ids:
        return {}
    rows = (await session.execute(
        select(TestAttempt.assignment_id, TestAttempt.student_id, func.count(TestAttempt.id))
        .where(TestAttempt.assignment_id.in_(assignment_ids), TestAttempt.student_id.in_(student_ids))
        .group_by(TestAttempt.assignment_id, TestAttempt.student_id)
    )).all()
    return {
        (aid, sid): int(count)
        for aid, sid, count in rows
        if aid is not None
    }


def pick_attempts_by_rule(
    attempts: list,
    attempt_rule: str,
    *,
    assignment_modes: Optional[Dict[int, Optional[str]]] = None,
    scores: Optional[Dict[uuid.UUID, Optional[float]]] = None,
) -> list:
    """Выбор stat-eligible попыток по правилу (включая попытки без ответов).

    Для контроля (``exam``/``simulation``) берутся только завершённые попытки
    (историческое поведение ``*_finished``); для ``trainer`` наравне с
    завершёнными участвуют сохранённые черновики. ``scores`` — карта
    производных баллов trainer-черновиков (из graded ``StudentAnswer.points``):
    если ключ есть в карте, устаревший ``attempt.score`` не используется.
    """
    eligible = [
        a for a in attempts
        if attempt_stat_eligible(a, assignment_modes=assignment_modes)
    ]
    if not eligible:
        return []
    moment = lambda a: (a.finished_at or a.started_at, a.started_at, str(a.id))

    def effective_score(a):
        if scores is not None and a.id in scores:
            return scores[a.id]
        return a.score

    if attempt_rule == "first_finished":
        return [min(eligible, key=moment)]
    if attempt_rule == "best_finished":
        return [
            max(
                eligible,
                key=lambda a: (
                    effective_score(a)
                    if effective_score(a) is not None
                    else float("-inf"),
                    a.finished_at or a.started_at,
                    a.started_at,
                    str(a.id),
                ),
            )
        ]
    if attempt_rule == "all":
        return sorted(eligible, key=moment)
    return [max(eligible, key=moment)]


def allowed_attempt_ids_by_rule(
    attempts: list,
    attempt_rule: str,
    *,
    by_series: bool = False,
    assignment_modes: Optional[Dict[int, Optional[str]]] = None,
    scores: Optional[Dict[uuid.UUID, Optional[float]]] = None,
) -> Optional[set[uuid.UUID]]:
    """id попыток, выбранных правилом; ``None`` для ``all`` (без фильтра).

    По умолчанию группировка идёт по ``(student_id, assignment_id,
    test_template_id)`` (семантика overview/task-mastery). ``by_series=True``
    группирует по ``(student_id, test_template_id)`` — серия пересдач
    динамики, не зависящая от назначения. В выбор участвуют stat-eligible
    попытки: завершённые и, для ``trainer``, сохранённые черновики.
    """
    if attempt_rule == "all":
        return None
    grouped: Dict[tuple, list] = defaultdict(list)
    for attempt in attempts:
        if by_series:
            key = (attempt.student_id, attempt.test_template_id)
        else:
            key = (
                attempt.student_id,
                attempt.assignment_id,
                attempt.test_template_id,
            )
        grouped[key].append(attempt)
    allowed: set[uuid.UUID] = set()
    for group in grouped.values():
        for attempt in pick_attempts_by_rule(
            group, attempt_rule, assignment_modes=assignment_modes, scores=scores
        ):
            allowed.add(attempt.id)
    return allowed


async def load_assignment_modes(
    session: AsyncSession,
    attempts: list,
) -> Dict[int, Optional[str]]:
    """Карта ``assignment_id -> mode`` для Python-фильтрации попыток."""
    assignment_ids = {
        attempt.assignment_id
        for attempt in attempts
        if getattr(attempt, "assignment_id", None) is not None
    }
    if not assignment_ids:
        return {}
    rows = (await session.execute(
        select(Assignment.id, Assignment.mode).where(Assignment.id.in_(assignment_ids))
    )).all()
    return {aid: mode for aid, mode in rows}


async def fetch_subject_attempts_for_rule(
    session: AsyncSession,
    current_user: User,
    subject: str,
    modes: list[str],
    *,
    date_from=None,
    date_to=None,
    date_by_started_only: bool = False,
) -> list[TestAttempt]:
    """Попытки доступных учеников по предмету/режимам для выбора attempt_rule.

    Период применяется к TestAttempt до выбора попытки. По умолчанию — как в
    overview (``started_at >= start`` и ``coalesce(finished_at, started_at) < end``);
    при ``date_by_started_only=True`` обе границы идут по ``started_at`` (динамика).
    """
    stmt = (
        select(TestAttempt)
        .join(TestTemplate, TestTemplate.id == TestAttempt.test_template_id)
        .outerjoin(Assignment, Assignment.id == TestAttempt.assignment_id)
        .where(TestTemplate.subject == subject)
    )
    if modes:
        stmt = stmt.where(func.coalesce(Assignment.mode, "exam").in_(modes))
    start = _dt_start(date_from)
    end = _dt_end_exclusive(date_to)
    if start is not None:
        stmt = stmt.where(TestAttempt.started_at >= start)
    if end is not None:
        if date_by_started_only:
            stmt = stmt.where(TestAttempt.started_at < end)
        else:
            stmt = stmt.where(func.coalesce(TestAttempt.finished_at, TestAttempt.started_at) < end)
    accessible = accessible_students_subquery(current_user)
    if accessible is not None:
        stmt = stmt.where(TestAttempt.student_id.in_(select(accessible.c.student_id)))
    stmt = stmt.order_by(TestAttempt.started_at.asc(), TestAttempt.id.asc()).limit(
        MAX_ATTEMPT_ROWS + 1
    )
    rows = list((await session.execute(stmt)).scalars().all())
    if len(rows) > MAX_ATTEMPT_ROWS:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Слишком много попыток для выбора attempt_rule: максимум {MAX_ATTEMPT_ROWS}. "
                "Уточните период или фильтры"
            ),
        )
    return rows


async def load_subject_baseline_aggregates(
    session: AsyncSession,
    current_user: User,
    subject: str,
    *,
    modes: Optional[list[str]] = None,
    include_drafts: bool = True,
    date_from=None,
    date_to=None,
    attempt_rule: str = "all",
    allowed_attempt_ids: Optional[set[uuid.UUID]] = None,
    now: Optional[datetime] = None,
    date_by_started_only: bool = False,
) -> Dict[int, Aggregate]:
    """Единый источник baseline mastery по всем доступным наблюдениям предмета.

    Используется и ``/task-mastery``, и аналитикой варианта (Этап 1), чтобы
    сравнение с базовым уровнем номера не зависело от выбранного среза. Для
    динамики ``date_by_started_only=True`` синхронизирует период baseline с
    когортой по ``started_at``.
    """
    if attempt_rule != "all" and allowed_attempt_ids is None:
        attempts = await fetch_subject_attempts_for_rule(
            session, current_user, subject, modes or [],
            date_from=date_from, date_to=date_to,
            date_by_started_only=date_by_started_only,
        )
        if not include_drafts:
            # include_drafts=false не должен давать trainer-черновику перекрыть
            # завершённую попытку в last/best/first до SQL-фильтра finished_at.
            attempts = [a for a in attempts if a.finished_at is not None]
        assignment_modes = await load_assignment_modes(session, attempts)
        selection_scores = await load_selection_scores_by_attempt(
            session, attempts, assignment_modes=assignment_modes
        )
        allowed_attempt_ids = allowed_attempt_ids_by_rule(
            attempts,
            attempt_rule,
            assignment_modes=assignment_modes,
            scores=selection_scores,
        )

    stmt = (
        select(
            StudentAnswer,
            Task.number,
            Task.key,
            Task.max_score,
            Task.exam_number,
        )
        .join(TestAttempt, TestAttempt.id == StudentAnswer.attempt_id)
        .join(Task, Task.id == StudentAnswer.task_id)
        .outerjoin(Assignment, Assignment.id == TestAttempt.assignment_id)
        .where(Task.subject == subject)
        .where(answer_content_sql_condition())
        .where(
            func.coalesce(Assignment.mode, "exam").in_(
                modes or ["exam", "trainer", "simulation"]
            )
        )
    )
    if not include_drafts:
        stmt = stmt.where(TestAttempt.finished_at.isnot(None))
    else:
        # Mode-aware: trainer-черновики stat-eligible, незавершённые
        # exam/simulation остаются live-only и в baseline не попадают.
        stmt = stmt.where(stat_eligible_sql(
            TestAttempt, func.coalesce(Assignment.mode, "exam")
        ))
    # Период — по TestAttempt. По умолчанию контракт overview/task-mastery/tasks-stats,
    # для динамики обе границы идут по started_at.
    start = _dt_start(date_from)
    end = _dt_end_exclusive(date_to)
    if start is not None:
        stmt = stmt.where(TestAttempt.started_at >= start)
    if end is not None:
        if date_by_started_only:
            stmt = stmt.where(TestAttempt.started_at < end)
        else:
            stmt = stmt.where(
                func.coalesce(TestAttempt.finished_at, TestAttempt.started_at) < end
            )
    if allowed_attempt_ids is not None:
        stmt = stmt.where(StudentAnswer.attempt_id.in_(allowed_attempt_ids))
    accessible = accessible_students_subquery(current_user)
    if accessible is not None:
        stmt = stmt.where(TestAttempt.student_id.in_(select(accessible.c.student_id)))
    stmt = stmt.limit(MAX_ANSWER_ROWS + 1)
    rows = list((await session.execute(stmt)).all())
    if len(rows) > MAX_ANSWER_ROWS:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Слишком много ответов для расчёта baseline: максимум {MAX_ANSWER_ROWS}. "
                "Уточните период или фильтры"
            ),
        )
    attachment_flags = await fetch_answer_attachment_flags(
        session, [row[0].id for row in rows]
    )
    observations_by_number: Dict[int, list[Observation]] = defaultdict(list)
    moment = now or datetime.utcnow()
    for answer, raw_number, key, max_score, exam_number in rows:
        if not answer_has_content(
            answer, has_attachments=answer.id in attachment_flags
        ):
            continue
        number = exam_number if exam_number is not None else raw_number
        max_points = task_max_points_for(raw_number, key, max_score)
        value = observation_value(answer.status, answer.points or 0.0, max_points)
        if value is None:
            observations_by_number[number].append(
                Observation(value=0.0, answered_at=answer.answered_at, status=answer.status)
            )
        else:
            observations_by_number[number].append(
                Observation(value=value, answered_at=answer.answered_at, status=answer.status)
            )
    return {
        number: aggregate(observations, moment)
        for number, observations in observations_by_number.items()
    }


def select_attempts_for_row(
    attempts: list[TestAttempt],
    *,
    attempt_rule: str,
    date_from=None,
    date_to=None,
    assignment_modes: Optional[Dict[int, Optional[str]]] = None,
    scores: Optional[Dict[uuid.UUID, Optional[float]]] = None,
) -> tuple[list[TestAttempt], Optional[TestAttempt], int, Optional[TestAttempt]]:
    """Выбранные stat-eligible попытки, попытка для отображения, число завершённых и последняя любая."""
    start = _dt_start(date_from)
    end = _dt_end_exclusive(date_to)
    filtered = []
    for a in attempts:
        in_period = True
        if start is not None:
            ref = a.started_at
            if ref is None or ref < start:
                in_period = False
        if end is not None:
            ref = a.finished_at or a.started_at
            if ref is None or ref >= end:
                in_period = False
        if in_period:
            filtered.append(a)
    finished_count = sum(1 for a in filtered if a.finished_at is not None)
    latest_any = filtered[-1] if filtered else None
    # Общий helper с детерминированным tie-breaker (str(id)), как в других срезах.
    # Для trainer сюда попадают и сохранённые черновики, для контроля — только
    # завершённые попытки.
    picked = pick_attempts_by_rule(
        filtered,
        attempt_rule,
        assignment_modes=assignment_modes,
        scores=scores,
    )
    display = picked[-1] if picked else None
    return picked, display, finished_count, latest_any


async def fetch_answers_for_attempts(
    session: AsyncSession,
    attempt_ids: list[uuid.UUID],
    *,
    task_ids: Optional[list[uuid.UUID]] = None,
) -> Dict[uuid.UUID, Dict[uuid.UUID, StudentAnswer]]:
    if not attempt_ids:
        return {}
    stmt = select(StudentAnswer).where(StudentAnswer.attempt_id.in_(attempt_ids))
    if task_ids:
        stmt = stmt.where(StudentAnswer.task_id.in_(task_ids))
    stmt = stmt.limit(MAX_ANSWER_ROWS + 1)
    rows = list((await session.execute(stmt)).scalars().all())
    if len(rows) > MAX_ANSWER_ROWS:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Слишком много ответов в срезе: максимум {MAX_ANSWER_ROWS}. "
                "Уточните период или фильтры"
            ),
        )
    out: Dict[uuid.UUID, Dict[uuid.UUID, StudentAnswer]] = {}
    for ans in rows:
        out.setdefault(ans.attempt_id, {})[ans.task_id] = ans
    return out


def _aggregate_best_by_task(task_rows, attempts, answers_by_attempt, attached_answer_ids: set[uuid.UUID]):
    status_rank = {"correct": 3, "partial": 2, "incorrect": 1}
    per_task = {}
    for task, order in task_rows:
        max_points = task_max_points_for(task.number, task.key, task.max_score)
        best_graded = None
        pending_answer = None
        for att in attempts:
            ans = (answers_by_attempt.get(att.id) or {}).get(task.id)
            if ans is None:
                continue
            has_answer = answer_has_content(ans, has_attachments=ans.id in attached_answer_ids)
            if not has_answer:
                continue
            status = status_for_points(ans.points, max_points, ans.status, True)
            if status == STATUS_AWAITING_REVIEW:
                pending_answer = ans
                continue
            pts = float(ans.points or 0.0)
            candidate = (
                pts,
                status_rank.get(status, 0),
                ans.answered_at,
            )
            if best_graded is None or candidate > best_graded[0]:
                best_graded = (candidate, status, ans)
        if best_graded is not None:
            (pts, _, answered_at), status, ans = best_graded
            entry = {
                "order": order,
                "status": status,
                "points": pts,
                "max_points": max_points,
                "attempt_id": None,
                "answered_at": answered_at,
                "answer": ans.user_answer,
                # Pending из другой попытки не теряется при наличии graded.
                "has_pending": pending_answer is not None,
            }
        elif pending_answer is not None:
            entry = {
                "order": order,
                "status": STATUS_AWAITING_REVIEW,
                "points": None,
                "max_points": max_points,
                "attempt_id": None,
                "answered_at": pending_answer.answered_at,
                "answer": pending_answer.user_answer,
                "has_pending": True,
            }
        else:
            entry = {
                "order": order,
                "status": "no_answer",
                "points": None,
                "max_points": max_points,
                "attempt_id": None,
                "answered_at": None,
                "answer": None,
                "has_pending": False,
            }
        per_task[task.id] = entry
    return per_task


async def _test_score_cached_local(session, cache, subject, year, score):
    if subject is None or score is None:
        return None
    primary = int(round(score))
    key = (subject, year, primary)
    if key not in cache:
        cache[key] = await convert_primary_score(session, subject, year, primary)
    return cache[key]


async def build_variant_overview(
    session: AsyncSession,
    current_user: User,
    template: TestTemplate,
    *,
    assignment_id: Optional[int] = None,
    group_id: Optional[int] = None,
    without_group: bool = False,
    student_ids_raw: Optional[str] = None,
    attempt_rule: str = 'last_finished',
    best_by_task: bool = False,
    status_filter: str = 'all',
    mode: str = 'control',
    date_from=None,
    date_to=None,
    page: int = 1,
    page_size: int = 50,
    paginate: bool = True,
) -> dict:
    if attempt_rule not in ATTEMPT_RULES:
        raise HTTPException(status_code=422, detail='Некорректный attempt_rule')
    if status_filter not in STATUS_FILTERS:
        raise HTTPException(status_code=422, detail='Некорректный status')
    if mode not in MODE_FILTERS:
        raise HTTPException(status_code=422, detail='Некорректный mode')
    if paginate and (page < 1 or page_size < 1 or page_size > 200):
        raise HTTPException(status_code=422, detail='Некорректная пагинация')
    validate_date_range(date_from, date_to)

    selected_student_ids = parse_csv_uuids(student_ids_raw)
    assignments = await load_scope_assignments(
        session, current_user, template.id,
        assignment_id=assignment_id, group_id=group_id,
        without_group=without_group, selected_student_ids=selected_student_ids,
        mode=mode,
    )
    assignment_ids = [a.id for a in assignments]
    assignment_modes: Dict[int, Optional[str]] = {
        a.id: a.mode for a in assignments
    }
    if assignment_ids:
        await finalize_expired_attempts(session, assignment_ids=assignment_ids)
    rows_scope = await build_scope_rows(
        session, current_user, assignments,
        without_group=without_group, selected_student_ids=selected_student_ids,
    )

    task_rows = await load_task_rows(session, template.id)
    tasks_meta, orders_by_task, max_score = build_tasks_meta(task_rows)
    if len(rows_scope) > MAX_SCOPE_ROWS:
        raise HTTPException(
            status_code=422,
            detail=f"Слишком много строк в срезе: максимум {MAX_SCOPE_ROWS}, уточните фильтры",
        )

    # Общий baseline mastery: все доступные наблюдения предмета в тех же
    # фильтрах/режимах, а не только выбранный срез.
    if mode == "control":
        baseline_modes = ["exam", "simulation"]
    elif mode == "all":
        baseline_modes = ["exam", "trainer", "simulation"]
    else:
        baseline_modes = [mode]
    baseline_by_number = await load_subject_baseline_aggregates(
        session,
        current_user,
        template.subject,
        modes=baseline_modes,
        # Target и baseline используют единое mode-aware правило: завершённые
        # control-попытки + trainer-черновики; незавершённые exam/simulation
        # остаются live-only и не искажают baseline.
        include_drafts=True,
        date_from=date_from,
        date_to=date_to,
        attempt_rule=attempt_rule,
    )
    baseline_number_by_task = {
        task.id: (task.exam_number if task.exam_number is not None else task.number)
        for task, _ in task_rows
    }

    student_ids = [r['student_id'] for r in rows_scope]
    usernames: Dict[uuid.UUID, str] = {}
    if student_ids:
        for uid, uname in (await session.execute(select(User.id, User.username).where(User.id.in_(set(student_ids))))).all():
            usernames[uid] = uname
    group_ids = [r['group_id'] for r in rows_scope if r['group_id'] is not None]
    groups_by_id: Dict[int, Group] = {}
    if group_ids:
        for g in (await session.execute(select(Group).where(Group.id.in_(set(group_ids))))).scalars().all():
            groups_by_id[g.id] = g

    all_time_attempt_counts = await fetch_all_time_attempt_counts(
        session, assignment_ids, list(set(student_ids))
    )
    attempts = await fetch_attempts_for_scope(
        session, assignment_ids, list(set(student_ids)),
        date_from=date_from, date_to=date_to,
    )
    attempts_by_key: Dict[tuple[int, uuid.UUID], list[TestAttempt]] = defaultdict(list)
    for a in attempts:
        if a.assignment_id is not None:
            attempts_by_key[(a.assignment_id, a.student_id)].append(a)

    needed_attempt_ids: list[uuid.UUID] = []
    per_row_selection = {}
    selection_scores = await load_selection_scores_by_attempt(
        session, attempts, assignment_modes=assignment_modes
    )
    for row in rows_scope:
        key = (row['assignment_id'], row['student_id'])
        row_mode = normalize_mode(row.get('mode'))
        row_attempts = attempts_by_key.get(key, [])
        selected_finished, display_attempt, finished_count, latest_any = select_attempts_for_row(
            row_attempts,
            attempt_rule=attempt_rule,
            date_from=date_from,
            date_to=date_to,
            assignment_modes=assignment_modes,
            scores=selection_scores,
        )
        eligible_row_attempts = [
            a for a in row_attempts
            if attempt_is_stat_eligible(a.finished_at, row_mode)
        ]
        per_row_selection[key] = (selected_finished, display_attempt, finished_count, latest_any)
        for a in selected_finished:
            needed_attempt_ids.append(a.id)
        if best_by_task:
            for a in eligible_row_attempts:
                needed_attempt_ids.append(a.id)
        if latest_any is not None:
            needed_attempt_ids.append(latest_any.id)
    task_ids_for_answers = [task.id for task, _ in task_rows]
    answers_by_attempt = await fetch_answers_for_attempts(
        session, list(dict.fromkeys(needed_attempt_ids)), task_ids=task_ids_for_answers or None,
    )
    all_answer_ids = [
        ans.id for answer_map in answers_by_attempt.values() for ans in answer_map.values()
    ]
    attached_answer_ids = await fetch_answer_attachment_flags(session, all_answer_ids)

    task_acc = {t['order']: {
        'order': t['order'], 'number': t['number'], 'max_points': t['max_points'],
        'earned_points': 0.0, 'max_points_total': 0.0,
        'correct_count': 0, 'partial_count': 0, 'incorrect_count': 0, 'no_answer_count': 0, 'pending_count': 0,
    } for t in tasks_meta}
    mastery_obs: Dict[uuid.UUID, list[Observation]] = defaultdict(list)
    now = datetime.utcnow()
    dist_primary: Dict[str, int] = defaultdict(int)
    dist_test: Dict[str, int] = defaultdict(int)
    test_cache: Dict[tuple, Optional[int]] = {}
    total_finished_for_dist = 0

    student_rows = []
    # Воронка считается по полному срезу (до status-фильтра).
    started_all = 0
    in_progress_all = 0
    finished_scope_rows = 0
    finished_row_units = 0
    trainer_drafts_all = 0
    live_all = 0
    stat_eligible_row_units = 0
    pending_all = 0
    reviewed_all = 0
    metrics_rows_count = 0

    def add_task_obs(task, ans_status, points, max_points, answered_at):
        val = observation_value(ans_status, points or 0.0, max_points)
        if val is not None:
            mastery_obs[task.id].append(Observation(value=val, answered_at=answered_at or now, status=ans_status))

    for row in rows_scope:
        key = (row['assignment_id'], row['student_id'])
        selected_finished, display_attempt, finished_count, latest_any = per_row_selection[key]
        row_mode = normalize_mode(row.get('mode'))
        row_attempts = attempts_by_key.get(key, [])
        eligible_row_attempts = [
            a for a in row_attempts
            if attempt_is_stat_eligible(a.finished_at, row_mode)
        ]
        trainer_draft_attempts = [
            a for a in row_attempts
            if a.finished_at is None and is_trainer_mode(row_mode)
        ]
        live_only_attempts = [
            a for a in row_attempts
            if a.finished_at is None and not is_trainer_mode(row_mode)
        ]
        period_finished_count = sum(
            1 for a in row_attempts if a.finished_at is not None
        )
        draft_attempts_count = len(trainer_draft_attempts)
        live_attempts_count = len(live_only_attempts)
        stat_eligible_attempts_count = len(eligible_row_attempts)

        if latest_any is not None:
            started_all += 1
        if latest_any is not None and latest_any.finished_at is None:
            in_progress_all += 1
            if is_trainer_mode(row_mode):
                trainer_drafts_all += 1
            else:
                live_all += 1

        # determine attempts to emit
        emit_attempts = []
        if best_by_task:
            emit_attempts = [None]  # one aggregated row per student+assignment
        elif attempt_rule == 'all':
            emit_attempts = selected_finished if selected_finished else ([latest_any] if latest_any is not None else [None])
        else:
            emit_attempts = [display_attempt if display_attempt is not None else (latest_any if (latest_any is not None and latest_any.finished_at is None) else None)]

        row_has_finished_result = False
        for att in emit_attempts:
            cells = {}
            row_statuses = []
            row_pending_flags = []
            row_mastery_seen: set[uuid.UUID] = set()
            graded_max = 0.0
            graded_points = 0.0
            has_graded = False
            best_map = None
            finished_in_scope: list[TestAttempt] = []
            row_stat_eligible = bool(
                att is not None
                and attempt_is_stat_eligible(att.finished_at, row_mode)
            )
            if best_by_task:
                # attempts_by_key уже ограничены периодом в SQL; для trainer
                # в best_by_task участвуют и сохранённые черновики.
                finished_in_scope = eligible_row_attempts
                row_stat_eligible = bool(finished_in_scope)
                best_map = _aggregate_best_by_task(
                    task_rows, finished_in_scope, answers_by_attempt, attached_answer_ids,
                )
            for task, order in task_rows:
                mp = task_max_points_for(task.number, task.key, task.max_score)
                if best_by_task:
                    info = (best_map or {}).get(task.id)
                    st = info['status'] if info else 'no_answer'
                    pts = info['points'] if info else None
                    ans_text = info['answer'] if info else None
                    answered_at = info['answered_at'] if info else None
                    attempt_ref = None
                    task_has_pending = bool(info and info.get('has_pending'))
                else:
                    ans = (answers_by_attempt.get(att.id) or {}).get(task.id) if att else None
                    has_answer = answer_has_content(
                        ans, has_attachments=ans is not None and ans.id in attached_answer_ids,
                    )
                    st = status_for_points(ans.points if ans else None, mp, ans.status if ans else None, has_answer)
                    # Ответ на проверке ещё не оценён: не показываем его как 0 баллов.
                    pts = None if st == STATUS_AWAITING_REVIEW else (ans.points if ans else None)
                    ans_text = ans.user_answer if ans else None
                    answered_at = ans.answered_at if ans else None
                    attempt_ref = str(att.id) if att else None
                    task_has_pending = st == STATUS_AWAITING_REVIEW
                if st in {"correct", "partial", "incorrect"}:
                    has_graded = True
                    graded_max += mp
                    graded_points += (pts or 0.0)
                row_statuses.append(st)
                row_pending_flags.append(task_has_pending)
                for o in orders_by_task.get(task.id, [order]):
                    cells[str(o)] = {
                        'status': st, 'points': pts, 'max_points': mp,
                        'attempt_id': attempt_ref, 'answered_at': answered_at, 'answer': ans_text,
                    }

            pending_row_count = sum(1 for flag in row_pending_flags if flag)
            if best_by_task:
                has_finished_physical = any(
                    a.finished_at is not None for a in finished_in_scope
                )
                row_is_finished = has_finished_physical
                row_physically_finished = has_finished_physical
                if has_finished_physical:
                    physical_status = 'finished'
                elif latest_any is not None and latest_any.finished_at is None:
                    physical_status = 'in_progress'
                else:
                    physical_status = 'not_started'
                if pending_row_count:
                    result_status = 'pending_review'
                elif has_finished_physical:
                    result_status = 'finished'
                elif latest_any is not None and latest_any.finished_at is None:
                    result_status = 'in_progress'
                else:
                    result_status = 'not_started'
                # Знаменатель raw/distribution — только graded-ячейки, pending отдельно.
                score = graded_points if (row_stat_eligible and has_graded) else None
                row_max_denominator = graded_max if score is not None else None
                attempt_for_times = max(
                    finished_in_scope,
                    key=lambda a: (a.finished_at or a.started_at, a.started_at, str(a.id)),
                ) if finished_in_scope else latest_any
                attempt_ref_id = None
            else:
                row_is_finished = bool(att is not None and att.finished_at is not None)
                row_physically_finished = row_is_finished
                if att is None:
                    physical_status = 'not_started'
                elif att.finished_at is not None:
                    physical_status = 'finished'
                else:
                    physical_status = 'in_progress'
                if att is not None and att.finished_at is not None:
                    result_status = attempt_display_status(att, row_statuses)
                    score = graded_points if has_graded else None
                    row_max_denominator = graded_max if score is not None else None
                    attempt_for_times = att
                    attempt_ref_id = att.id
                elif att is not None and row_stat_eligible:
                    # Сохранённый trainer-черновик: физически незавершён,
                    # но входит в статистику как полноценное наблюдение.
                    # Pending-ответы классифицируются отдельно, баллы — только graded.
                    result_status = (
                        'pending_review' if pending_row_count else 'in_progress'
                    )
                    score = graded_points if has_graded else None
                    row_max_denominator = graded_max if score is not None else None
                    attempt_for_times = att
                    attempt_ref_id = att.id
                elif att is not None:
                    # Незавершённая exam/simulation: только live-просмотр.
                    result_status = 'in_progress'
                    score = None
                    row_max_denominator = None
                    attempt_for_times = att
                    attempt_ref_id = att.id
                else:
                    result_status = 'not_started'
                    score = None
                    row_max_denominator = None
                    attempt_for_times = None
                    attempt_ref_id = None
            # Live-статус отражает последнюю попытку (in_progress + завершённая),
            # результат/баллы/ячейки — выбранную для оценки попытку.
            live_status = (
                'in_progress'
                if latest_any is not None and latest_any.finished_at is None
                else result_status
            )
            row_status = live_status
            # Воронка finished — только по физически завершённым попыткам:
            # pending trainer-черновик остаётся draft + pending, не finished.
            if row_physically_finished:
                if not row_has_finished_result:
                    finished_scope_rows += 1
                    row_has_finished_result = True
                finished_row_units += 1
            if row_stat_eligible:
                stat_eligible_row_units += 1
                if pending_row_count:
                    pending_all += 1
                else:
                    reviewed_all += 1
            elif result_status == 'pending_review':
                pending_all += 1

            include_in_metrics = (
                status_filter == 'all'
                or row_status == status_filter
                or (
                    status_filter == 'pending_review'
                    and result_status == 'pending_review'
                )
            )
            # В метрики входят stat-eligible строки: завершённые control и
            # trainer-черновики; live-only exam/simulation остаются в матрице.
            if include_in_metrics and row_stat_eligible:
                metrics_rows_count += 1
                for idx, (task, order) in enumerate(task_rows):
                    st = row_statuses[idx]
                    pending_flag = row_pending_flags[idx]
                    info_cell = cells[str(order)]
                    pts = info_cell['points']
                    mp = info_cell['max_points']
                    answered_at = info_cell['answered_at']
                    acc = task_acc[order]
                    if st == STATUS_AWAITING_REVIEW:
                        acc['pending_count'] += 1
                    elif st == 'no_answer':
                        acc['no_answer_count'] += 1
                    else:
                        acc['max_points_total'] += mp
                        acc['earned_points'] += (pts or 0.0)
                        if st == 'correct':
                            acc['correct_count'] += 1
                        elif st == 'partial':
                            acc['partial_count'] += 1
                        else:
                            acc['incorrect_count'] += 1
                        # best_by_task: pending из другой попытки считается отдельно.
                        if pending_flag:
                            acc['pending_count'] += 1
                    # Наблюдение mastery — по (попытка, task_id), без дублей позиций
                    # варианта, чтобы совпадать с /task-mastery.
                    if st != 'no_answer' and task.id not in row_mastery_seen:
                        row_mastery_seen.add(task.id)
                        add_task_obs(task, st, pts or 0.0, mp, answered_at)

            test_score = None
            if include_in_metrics and row_stat_eligible and score is not None:
                test_score = await _test_score_cached_local(
                    session, test_cache, template.subject, template.year, score
                )
                total_finished_for_dist += 1
                dist_primary[str(int(round(score)))] += 1
                if test_score is not None:
                    dist_test[str(test_score)] += 1

            exec_minutes = None
            if attempt_for_times and attempt_for_times.started_at and attempt_for_times.finished_at:
                exec_minutes = round((attempt_for_times.finished_at - attempt_for_times.started_at).total_seconds()/60, 1)

            legacy_orders = [o for o in [t['order'] for t in tasks_meta] if str(o) in cells and cells[str(o)]['status'] != 'no_answer']
            period_attempts_count = len(attempts_by_key.get(key, []))
            if best_by_task:
                selected_attempts_count = len(finished_in_scope)
            elif att is not None and attempt_is_stat_eligible(att.finished_at, row_mode):
                selected_attempts_count = 1
            else:
                selected_attempts_count = 0
            # Legacy: для last/best/first attempts_count = все попытки периода,
            # для all одна строка = одна выбранная попытка.
            total_attempts = 1 if attempt_rule == 'all' else period_attempts_count
            has_attempt = period_attempts_count > 0
            group_id_display = row['group_id']
            student_rows.append({
                'student_id': row['student_id'],
                'username': usernames.get(row['student_id'], '?'),
                'group_id': group_id_display,
                'assignment_group_id': row.get('assignment_group_id'),
                'group_name': groups_by_id.get(group_id_display).name if group_id_display and groups_by_id.get(group_id_display) else None,
                'assignment_id': row['assignment_id'],
                'mode': row.get('mode'),
                'attempt_id': attempt_ref_id,
                'live_attempt_id': latest_any.id if latest_any is not None else None,
                # Метаданные физически последней попытки: фронтенд отличает
                # новый trainer-черновик (stat-eligible) от live-only контроля.
                'latest_attempt_mode': row_mode if latest_any is not None else None,
                'latest_is_finished': bool(
                    latest_any is not None and latest_any.finished_at is not None
                ),
                'latest_is_draft': bool(
                    latest_any is not None and latest_any.finished_at is None
                ),
                'latest_is_live_only': bool(
                    latest_any is not None
                    and attempt_is_live_only(latest_any.finished_at, row_mode)
                ),
                'latest_stat_eligible': bool(
                    latest_any is not None
                    and attempt_is_stat_eligible(latest_any.finished_at, row_mode)
                ),
                'attempts_count': total_attempts,
                'period_attempts_count': period_attempts_count,
                'selected_attempts_count': selected_attempts_count,
                'all_time_attempts_count': all_time_attempt_counts.get(key, 0),
                'finished_attempts_count': finished_count,
                'draft_attempts_count': draft_attempts_count,
                'live_attempts_count': live_attempts_count,
                'stat_eligible_attempts_count': stat_eligible_attempts_count,
                'finished_count': finished_count,
                'draft_count': draft_attempts_count,
                'live_count': live_attempts_count,
                'stat_eligible_count': stat_eligible_attempts_count,
                'stat_eligible': row_stat_eligible,
                'is_draft': bool(att is not None and att.finished_at is None),
                'is_live_only': bool(
                    att is not None
                    and attempt_is_live_only(att.finished_at, row_mode)
                ),
                'score': score,
                'max_score': max_score,
                'graded_max_score': row_max_denominator,
                'test_score': test_score,
                'raw_score_percent': raw_score_percent(score, row_max_denominator) if score is not None and row_max_denominator is not None else None,
                'status': row_status,
                'result_status': result_status,
                'live_status': live_status,
                'physical_status': physical_status,
                'pending_count': pending_row_count,
                'is_finished': row_is_finished,
                'execution_time_minutes': exec_minutes,
                'started_at': attempt_for_times.started_at if attempt_for_times else None,
                'finished_at': attempt_for_times.finished_at if attempt_for_times else None,
                'answers': {str(o): cells[str(o)]['answer'] for o in legacy_orders if cells[str(o)]['answer'] is not None},
                'statuses': {str(o): cells[str(o)]['status'] for o in legacy_orders},
                'points': {str(o): cells[str(o)]['points'] for o in legacy_orders},
                'cells': cells,
                'has_attempt': has_attempt,
            })
            if best_by_task:
                break

    # Уникальный ключ строки для матрицы: для обычного случая это student_id,
    # а при дублях (несколько назначений/попыток одного ученика) — с уточнением.
    student_counts = Counter(str(r['student_id']) for r in student_rows)
    used_row_keys: Counter = Counter()
    for r in student_rows:
        base_key = str(r['student_id'])
        if student_counts[base_key] == 1:
            r['row_key'] = base_key
        else:
            suffix = f"{base_key}:{r['assignment_id']}"
            if r.get('attempt_id'):
                suffix = f"{suffix}:{r['attempt_id']}"
            occurrence = used_row_keys[suffix]
            used_row_keys[suffix] += 1
            r['row_key'] = suffix if occurrence == 0 else f"{suffix}:{occurrence}"

    # status filter: pending_review включает и trainer-черновик с pending-ответом
    # (его физический status остаётся in_progress в physical_status).
    filtered_rows = [
        r for r in student_rows
        if status_filter == 'all'
        or r['status'] == status_filter
        or (
            status_filter == 'pending_review'
            and r['result_status'] == 'pending_review'
        )
    ]
    filtered_rows.sort(key=lambda r: ((r.get('group_name') or '').lower(), (r.get('username') or '').lower(), str(r.get('student_id')), str(r.get('assignment_id')), str(r.get('attempt_id') or '')))
    total_rows = len(filtered_rows)
    if paginate:
        start_idx = (page - 1) * page_size
        paged_rows = filtered_rows[start_idx:start_idx + page_size]
        if len(paged_rows) * len(tasks_meta) > MAX_MATRIX_CELLS:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Матрица слишком большая: максимум {MAX_MATRIX_CELLS} ячеек на странице, "
                    "уменьшите page_size"
                ),
            )
    else:
        # Legacy-контракт возвращает полный список без постраничной обрезки,
        # но с тем же лимитом размера матрицы.
        if len(filtered_rows) * len(tasks_meta) > MAX_MATRIX_CELLS:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Матрица слишком большая: максимум {MAX_MATRIX_CELLS} ячеек, "
                    "уточните фильтры"
                ),
            )
        paged_rows = filtered_rows

    tasks_out = []
    for t in tasks_meta:
        acc = task_acc[t['order']]
        max_points_total = acc['max_points_total']
        task_raw_percent = raw_score_percent(acc['earned_points'], max_points_total)
        obs = mastery_obs.get(t['task_id'], [])
        agg = aggregate(obs, now)
        base_agg = baseline_by_number.get(baseline_number_by_task.get(t['task_id']))
        baseline_pct = baseline_percent(base_agg) if base_agg is not None else None
        mastery_pct = (
            calc_mastery_percent(agg, baseline_value(base_agg))
            if obs
            else None
        )
        tasks_out.append({
            'order': t['order'], 'number': t['number'], 'max_points': t['max_points'],
            'correct_answer': t['correct_answer'],
            'earned_points': round(acc['earned_points'], 2),
            'max_points_total': round(max_points_total, 2),
            'raw_score_percent': task_raw_percent,
            'correct_count': acc['correct_count'], 'partial_count': acc['partial_count'],
            'incorrect_count': acc['incorrect_count'], 'no_answer_count': acc['no_answer_count'], 'pending_count': acc['pending_count'],
            'mastery_percent': mastery_pct,
        })

    def _sort_buckets(d):
        items = list(d.items())
        def key(x):
            try: return (0, float(x[0]))
            except Exception: return (1, x[0])
        items.sort(key=key)
        total = sum(v for _,v in items) or 1
        return [{'bucket': k, 'count': v, 'total': total} for k,v in items]

    submissions = []
    for r in paged_rows:
        submissions.append({
            'row_key': r['row_key'], 'key': r['row_key'], 'id': r['row_key'],
            'attempt_id': r['attempt_id'],
            'live_attempt_id': r['live_attempt_id'],
            'latest_attempt_mode': r['latest_attempt_mode'],
            'latest_is_finished': r['latest_is_finished'],
            'latest_is_draft': r['latest_is_draft'],
            'latest_is_live_only': r['latest_is_live_only'],
            'latest_stat_eligible': r['latest_stat_eligible'],
            'assignment_id': r['assignment_id'],
            'assignment_group_id': r['assignment_group_id'],
            'group_id': r['group_id'], 'group_name': r['group_name'],
            'student_id': r['student_id'], 'username': r['username'], 'mode': r['mode'],
            'score': r['score'], 'test_score': r['test_score'], 'started_at': r['started_at'], 'finished_at': r['finished_at'],
            'is_finished': r['is_finished'],
            'has_attempt': r['has_attempt'],
            'attempts_count': r['attempts_count'],
            'period_attempts_count': r['period_attempts_count'],
            'selected_attempts_count': r['selected_attempts_count'],
            'all_time_attempts_count': r['all_time_attempts_count'],
            'finished_attempts_count': r['finished_attempts_count'],
            'draft_attempts_count': r['draft_attempts_count'],
            'live_attempts_count': r['live_attempts_count'],
            'stat_eligible_attempts_count': r['stat_eligible_attempts_count'],
            'finished_count': r['finished_count'],
            'draft_count': r['draft_count'],
            'live_count': r['live_count'],
            'stat_eligible_count': r['stat_eligible_count'],
            'stat_eligible': r['stat_eligible'],
            'is_draft': r['is_draft'],
            'is_live_only': r['is_live_only'],
            'execution_time_minutes': r['execution_time_minutes'],
            'statuses': r['statuses'], 'points': r['points'], 'answers': r['answers'],
            'status': r['status'], 'result_status': r['result_status'], 'live_status': r['live_status'],
            'physical_status': r['physical_status'],
            'pending_count': r['pending_count'], 'raw_score_percent': r['raw_score_percent'],
            'graded_max_score': r['graded_max_score'], 'cells': r['cells'],
        })

    assigned = len(rows_scope)
    modes = {r['mode'] for r in filtered_rows if r['mode'] is not None}
    legacy_submissions_count = sum(1 for r in filtered_rows if r['has_attempt'])
    filtered_by_key: Dict[tuple[int, str], list[dict]] = defaultdict(list)
    for r in filtered_rows:
        filtered_by_key[(r['assignment_id'], str(r['student_id']))].append(r)
    denominator_period_attempts = sum(
        rows[0]['period_attempts_count'] for rows in filtered_by_key.values()
    )
    denominator_all_time_attempts = sum(
        rows[0]['all_time_attempts_count'] for rows in filtered_by_key.values()
    )
    denominator_selected_attempts = sum(r['selected_attempts_count'] for r in filtered_rows)
    denominator_finished_attempts = sum(
        rows[0]['finished_attempts_count'] for rows in filtered_by_key.values()
    )
    denominator_draft_attempts = sum(
        rows[0]['draft_attempts_count'] for rows in filtered_by_key.values()
    )
    denominator_live_attempts = sum(
        rows[0]['live_attempts_count'] for rows in filtered_by_key.values()
    )
    denominator_stat_eligible_attempts = sum(
        rows[0]['stat_eligible_attempts_count'] for rows in filtered_by_key.values()
    )
    if attempt_rule == 'all':
        denominator_attempts_legacy = sum(len(rows) for rows in filtered_by_key.values())
    else:
        denominator_attempts_legacy = sum(
            rows[0]['period_attempts_count'] for rows in filtered_by_key.values()
        )
    result = {
        'context': {
            'test_template_id': template.id, 'variant_title': template.title, 'subject': template.subject,
            'assignment_id': assignment_id, 'group_id': group_id, 'without_group': without_group,
            'student_ids': [str(x) for x in selected_student_ids], 'status': status_filter, 'mode': mode,
            'date_from': date_from.isoformat() if date_from else None, 'date_to': date_to.isoformat() if date_to else None,
        },
        'attempt_rule': attempt_rule,
        'best_by_task': best_by_task,
        'denominator': {
            'assignments_count': len(assignments),
            'students_count': assigned,
            # Legacy: для last/best/first — все попытки периода, для all — число строк-попыток.
            'attempts_count': denominator_attempts_legacy,
            'period_attempts_count': denominator_period_attempts,
            'selected_attempts_count': denominator_selected_attempts,
            'attempts_all_time_count': denominator_all_time_attempts,
            'finished_attempts_count': denominator_finished_attempts,
            'draft_attempts_count': denominator_draft_attempts,
            'live_attempts_count': denominator_live_attempts,
            'stat_eligible_attempts_count': denominator_stat_eligible_attempts,
            'finished_count': denominator_finished_attempts,
            'draft_count': denominator_draft_attempts,
            'live_count': denominator_live_attempts,
            'stat_eligible_count': denominator_stat_eligible_attempts,
            'rows_count': total_rows,
            'metrics_rows_count': metrics_rows_count,
        },
        'funnel': {
            'assigned': {'count': assigned, 'total': assigned},
            'started': {'count': started_all, 'total': assigned},
            'in_progress': {'count': in_progress_all, 'total': assigned},
            'finished': {'count': finished_scope_rows, 'total': assigned},
            'trainer_drafts': {'count': trainer_drafts_all, 'total': assigned},
            'live': {'count': live_all, 'total': assigned},
            'stat_eligible': {'count': stat_eligible_row_units, 'total': assigned},
            'pending_review': {'count': pending_all, 'total': stat_eligible_row_units},
            'reviewed': {'count': reviewed_all, 'total': stat_eligible_row_units},
        },
        'tasks': tasks_out,
        'matrix': {
            'students': [{
                'key': r['row_key'], 'id': r['row_key'], 'row_key': r['row_key'],
                'student_id': r['student_id'], 'username': r['username'], 'group_id': r['group_id'],
                'assignment_group_id': r['assignment_group_id'],
                'group_name': r['group_name'], 'assignment_id': r['assignment_id'],
                'attempt_id': r['attempt_id'],
                'latest_attempt_mode': r['latest_attempt_mode'],
                'latest_is_finished': r['latest_is_finished'],
                'latest_is_draft': r['latest_is_draft'],
                'latest_is_live_only': r['latest_is_live_only'],
                'latest_stat_eligible': r['latest_stat_eligible'],
                'status': r['status'],
                'is_finished': r['is_finished'],
                'result_status': r['result_status'], 'live_status': r['live_status'],
                'physical_status': r['physical_status'],
                'attempts_count': r['attempts_count'],
                'period_attempts_count': r['period_attempts_count'],
                'selected_attempts_count': r['selected_attempts_count'],
                'finished_attempts_count': r['finished_attempts_count'],
                'draft_attempts_count': r['draft_attempts_count'],
                'live_attempts_count': r['live_attempts_count'],
                'stat_eligible_attempts_count': r['stat_eligible_attempts_count'],
                'stat_eligible': r['stat_eligible'],
                'is_draft': r['is_draft'],
                'is_live_only': r['is_live_only'],
                'solved_count': sum(1 for cell in (r.get('cells') or {}).values() if isinstance(cell, dict) and cell.get('status') != 'no_answer'),
                'total_tasks_count': len(tasks_meta),
            } for r in paged_rows],
            'tasks': [{
                'order': t['order'],
                'number': t['number'],
                'max_points': t['max_points'],
                'correct_answer': t['correct_answer'],
            } for t in tasks_meta],
            'cells': {r['row_key']: r['cells'] for r in paged_rows},
        },
        'distribution': {'primary': _sort_buckets(dist_primary), 'test': _sort_buckets(dist_test), 'total_finished': total_finished_for_dist},
        'students': [{
            'key': r['row_key'], 'id': r['row_key'], 'row_key': r['row_key'],
            'student_id': r['student_id'], 'username': r['username'], 'group_id': r['group_id'], 'group_name': r['group_name'],
            'assignment_id': r['assignment_id'], 'assignment_group_id': r['assignment_group_id'],
            'attempt_id': r['attempt_id'], 'live_attempt_id': r['live_attempt_id'],
            'latest_attempt_mode': r['latest_attempt_mode'],
            'latest_is_finished': r['latest_is_finished'],
            'latest_is_draft': r['latest_is_draft'],
            'latest_is_live_only': r['latest_is_live_only'],
            'latest_stat_eligible': r['latest_stat_eligible'],
            'attempts_count': r['attempts_count'],
            'period_attempts_count': r['period_attempts_count'],
            'selected_attempts_count': r['selected_attempts_count'],
            'all_time_attempts_count': r['all_time_attempts_count'],
            'finished_attempts_count': r['finished_attempts_count'],
            'draft_attempts_count': r['draft_attempts_count'],
            'live_attempts_count': r['live_attempts_count'],
            'stat_eligible_attempts_count': r['stat_eligible_attempts_count'],
            'finished_count': r['finished_count'],
            'draft_count': r['draft_count'],
            'live_count': r['live_count'],
            'stat_eligible_count': r['stat_eligible_count'],
            'stat_eligible': r['stat_eligible'],
            'is_draft': r['is_draft'],
            'is_live_only': r['is_live_only'],
            'score': r['score'], 'max_score': r['max_score'], 'graded_max_score': r['graded_max_score'],
            'raw_score_percent': r['raw_score_percent'], 'test_score': r['test_score'],
            'execution_time_minutes': r['execution_time_minutes'], 'status': r['status'],
            'is_finished': r['is_finished'],
            'result_status': r['result_status'], 'live_status': r['live_status'],
            'physical_status': r['physical_status'],
            'pending_count': r['pending_count'],
            'started_at': r['started_at'], 'finished_at': r['finished_at'],
            'solved_count': sum(1 for cell in (r.get('cells') or {}).values() if isinstance(cell, dict) and cell.get('status') != 'no_answer'),
            'total_tasks_count': len(tasks_meta),
        } for r in paged_rows],
        'test_template_id': template.id, 'variant_title': template.title, 'subject': template.subject,
        'group_id': group_id, 'mode': next(iter(modes)) if len(modes) == 1 else None,
        'max_score': max_score, 'assigned_count': assigned, 'submissions_count': legacy_submissions_count,
        'submissions': submissions,
    }
    if paginate:
        result['pagination'] = {
            'page': page,
            'page_size': page_size,
            'total_rows': total_rows,
            'total_pages': (total_rows + page_size - 1)//page_size,
        }
    return result


# ---------------------------------------------------------------------------
# Динамика (ТЗ №3, этап 2)
# ---------------------------------------------------------------------------


def dynamics_series_key(
    student_id: uuid.UUID, subject: str, test_template_id: int
) -> str:
    """Ключ серии пересдач: ученик + предмет + вариант, без привязки к назначению.

    Один и тот же вариант, назначенный ученику повторно другим назначением,
    остаётся одной серией: точки серии различаются ``attempt_id`` и
    ``assignment_id``, но не ключом.
    """
    return f"{student_id}:{subject}:{test_template_id}"


def mode_query_values(mode: str) -> Optional[list[str]]:
    """Режимы назначений для SQL-фильтра; ``None`` — без фильтра по режиму.

    ``control`` — контрольные работы (``exam``/``simulation``), ``all`` — все
    режимы, остальные значения (``exam``/``simulation``/``trainer``) — явный
    фильтр: тренировка не подмешивается в контрольные метрики по умолчанию.
    """
    if mode == "control":
        return ["exam", "simulation"]
    if mode == "all":
        return None
    return [mode]


async def _template_max_scores(
    session: AsyncSession, template_ids: list[int]
) -> Dict[int, float]:
    """Полный максимум первичного балла варианта (сумма максимумов заданий)."""
    if not template_ids:
        return {}
    rows = (
        await session.execute(
            select(
                TestTemplateTask.test_template_id,
                Task.number,
                Task.key,
                Task.max_score,
            )
            .join(Task, Task.id == TestTemplateTask.task_id)
            .where(TestTemplateTask.test_template_id.in_(template_ids))
        )
    ).all()
    totals: Dict[int, float] = defaultdict(float)
    for template_id, number, key, max_score in rows:
        totals[template_id] += task_max_points_for(number, key, max_score)
    return {template_id: round(value, 2) for template_id, value in totals.items()}


async def _finalize_dynamics_scope(
    session: AsyncSession,
    current_user: User,
    subject: str,
    *,
    assignment_id: Optional[int],
    test_template_id: Optional[int],
    group_id: Optional[int],
    group_member_ids: list[uuid.UUID],
    student_id: Optional[uuid.UUID],
    mode: str,
) -> None:
    """Закрывает просроченные попытки только в пределах доступного среза.

    Сначала отбираются назначения, которые относятся к предмету/варианту/
    назначению/группе/ученику/режиму и доступны учителю (владелец назначения
    или преподаватель его группы; администратор видит все). Только эти
    ``assignment_ids`` передаются в ``finalize_expired_attempts``, поэтому
    просмотр динамики не закрывает чужие попытки и попытки вне выбранного
    среза. Для среза «весь предмет» без уточнения финализацию выполняет
    фоновый монитор (см. ``app.main``), здесь ничего не закрывается.

    Ограничение: ``finalize_expired_attempts`` работает только с попытками,
    привязанными к назначению (INNER JOIN assignments), поэтому попытки без
    назначения этим путём не финализируются.
    """
    if (
        assignment_id is None
        and test_template_id is None
        and group_id is None
        and student_id is None
    ):
        return

    stmt = (
        select(Assignment.id, Assignment.group_id)
        .join(TestTemplate, TestTemplate.id == Assignment.test_template_id)
        .where(TestTemplate.subject == subject)
    )
    modes = mode_query_values(mode)
    if modes is not None:
        stmt = stmt.where(func.coalesce(Assignment.mode, "exam").in_(modes))
    if test_template_id is not None:
        stmt = stmt.where(Assignment.test_template_id == test_template_id)
    if assignment_id is not None:
        stmt = stmt.where(Assignment.id == assignment_id)
    if not is_admin(current_user):
        stmt = stmt.outerjoin(Group, Group.id == Assignment.group_id).where(
            or_(
                Assignment.assigned_by == current_user.id,
                and_(
                    Assignment.group_id.isnot(None),
                    Group.teacher_id == current_user.id,
                ),
            )
        )
    rows = (await session.execute(stmt)).all()
    if not rows:
        return

    if student_id is not None:
        await finalize_expired_attempts(
            session,
            assignment_ids=[aid for aid, _ in rows],
            student_ids=[student_id],
        )
        return

    if group_id is not None:
        group_assignment_ids = [aid for aid, gid in rows if gid == group_id]
        other_assignment_ids = [aid for aid, gid in rows if gid != group_id]
        if group_assignment_ids:
            await finalize_expired_attempts(
                session, assignment_ids=group_assignment_ids
            )
        if other_assignment_ids and group_member_ids:
            await finalize_expired_attempts(
                session,
                assignment_ids=other_assignment_ids,
                student_ids=group_member_ids,
            )
        return

    await finalize_expired_attempts(
        session, assignment_ids=[aid for aid, _ in rows]
    )


async def _resolve_dynamics_scope(
    session: AsyncSession,
    current_user: User,
    subject: str,
    *,
    test_template_id: Optional[int],
    student_id: Optional[uuid.UUID],
    group_id: Optional[int],
    assignment_id: Optional[int],
) -> tuple[Optional[TestTemplate], Optional[Group], list[uuid.UUID], Optional[Assignment]]:
    """Проверки доступа и контекст среза динамики (предмет/вариант/группа/назначение)."""
    if not await has_subject(session, current_user, subject):
        raise HTTPException(status_code=403, detail="Предмет не назначен пользователю")

    template: Optional[TestTemplate] = None
    if test_template_id is not None:
        template = (
            await session.execute(
                select(TestTemplate).where(TestTemplate.id == test_template_id)
            )
        ).scalar_one_or_none()
        if template is None or template.subject != subject:
            raise HTTPException(status_code=404, detail="Вариант не найден")
        if not await can_access_variant(session, current_user, template):
            raise HTTPException(status_code=403, detail="Нет доступа к варианту")

    group: Optional[Group] = None
    group_member_ids: list[uuid.UUID] = []
    if group_id is not None:
        group = (
            await session.execute(select(Group).where(Group.id == group_id))
        ).scalar_one_or_none()
        if group is None:
            raise HTTPException(status_code=404, detail="Группа не найдена")
        if not is_admin(current_user) and group.teacher_id != current_user.id:
            raise HTTPException(status_code=403, detail="Доступ запрещен")
        group_member_ids = (await collect_group_members(session, [group_id])).get(
            group_id, []
        )

    if student_id is not None:
        if not await can_access_student(session, current_user, student_id):
            raise HTTPException(status_code=403, detail="Доступ запрещен")
        exists = await session.scalar(select(User.id).where(User.id == student_id))
        if exists is None:
            raise HTTPException(status_code=404, detail="Ученик не найден")

    assignment: Optional[Assignment] = None
    if assignment_id is not None:
        assignment = (
            await session.execute(
                select(Assignment).where(Assignment.id == assignment_id)
            )
        ).scalar_one_or_none()
        if assignment is None:
            raise HTTPException(status_code=404, detail="Назначение не найдено")
        assignment_template = (
            await session.execute(
                select(TestTemplate).where(
                    TestTemplate.id == assignment.test_template_id
                )
            )
        ).scalar_one_or_none()
        # Предметная изоляция: назначение чужого предмета не раскрывается.
        if assignment_template is None or assignment_template.subject != subject:
            raise HTTPException(status_code=404, detail="Назначение не найдено")
        if template is not None and assignment.test_template_id != template.id:
            raise HTTPException(
                status_code=422,
                detail="Назначение не относится к выбранному варианту",
            )
        if group_id is not None and assignment.group_id != group_id:
            raise HTTPException(
                status_code=422,
                detail="Назначение не относится к выбранной группе",
            )
        if not is_admin(current_user):
            owner = assignment.assigned_by == current_user.id
            if not owner and assignment.group_id is not None:
                assignment_group = (
                    await session.execute(
                        select(Group).where(Group.id == assignment.group_id)
                    )
                ).scalar_one_or_none()
                owner = (
                    assignment_group is not None
                    and assignment_group.teacher_id == current_user.id
                )
            if not owner:
                raise HTTPException(status_code=403, detail="Доступ запрещен")

    return template, group, group_member_ids, assignment


async def fetch_dynamics_attempts(
    session: AsyncSession,
    current_user: User,
    subject: str,
    *,
    test_template_id: Optional[int] = None,
    student_id: Optional[uuid.UUID] = None,
    group_id: Optional[int] = None,
    group_member_ids: Optional[list[uuid.UUID]] = None,
    assignment_id: Optional[int] = None,
    mode: str = "control",
    date_from=None,
    date_to=None,
) -> list[tuple[TestAttempt, TestTemplate, Optional[Assignment]]]:
    """Stat-eligible попытки среза динамики: доступные ученики и предмет.

    Период задаёт когорту по дате начала: ``started_at >= date_from`` и
    ``started_at < date_to + 1 день`` (день включительно, naive UTC). Возвращаются
    stat-eligible попытки этой когорты: завершённые и trainer-черновики; live-only
    незавершённые exam/simulation в точки/метрики не попадают (видны только в
    счётчиках period/group_time_series).
    """
    stmt = (
        select(TestAttempt, TestTemplate, Assignment)
        .join(TestTemplate, TestTemplate.id == TestAttempt.test_template_id)
        .outerjoin(Assignment, Assignment.id == TestAttempt.assignment_id)
        .where(
            TestTemplate.subject == subject,
            stat_eligible_sql(TestAttempt, func.coalesce(Assignment.mode, "exam")),
        )
    )
    modes = mode_query_values(mode)
    if modes is not None:
        stmt = stmt.where(func.coalesce(Assignment.mode, "exam").in_(modes))
    if test_template_id is not None:
        stmt = stmt.where(TestAttempt.test_template_id == test_template_id)
    if assignment_id is not None:
        stmt = stmt.where(TestAttempt.assignment_id == assignment_id)
    if student_id is not None:
        stmt = stmt.where(TestAttempt.student_id == student_id)
    elif group_id is not None:
        # Ученик группы или участник её назначения (как в /task-mastery).
        conditions = [Assignment.group_id == group_id]
        if group_member_ids:
            conditions.append(TestAttempt.student_id.in_(group_member_ids))
        stmt = stmt.where(or_(*conditions))
    start = _dt_start(date_from)
    end = _dt_end_exclusive(date_to)
    if start is not None:
        stmt = stmt.where(TestAttempt.started_at >= start)
    if end is not None:
        stmt = stmt.where(TestAttempt.started_at < end)
    accessible = accessible_students_subquery(current_user)
    if accessible is not None:
        stmt = stmt.where(TestAttempt.student_id.in_(select(accessible.c.student_id)))
    stmt = stmt.limit(MAX_ATTEMPT_ROWS + 1)
    rows = list((await session.execute(stmt)).all())
    if len(rows) > MAX_ATTEMPT_ROWS:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Слишком много попыток в срезе динамики: максимум {MAX_ATTEMPT_ROWS}. "
                "Уточните период, вариант, группу или ученика"
            ),
        )
    # Точки сортируются по моменту (finished_at или started_at для trainer-
    # черновика), started_at, attempt_id — как в pick_attempts_by_rule. Нельзя
    # сравнивать None (черновик) с datetime (завершённая попытка).
    rows.sort(
        key=lambda row: (
            row[0].finished_at or row[0].started_at,
            row[0].started_at,
            str(row[0].id),
        )
    )
    return rows


def dynamics_period_start(moment: datetime | date, granularity: str) -> date:
    """Начало периода групповой time-series: день UTC или понедельник ISO-недели."""
    if isinstance(moment, datetime):
        day = moment.date()
    else:
        day = moment
    if granularity == "week":
        return day - timedelta(days=day.weekday())
    return day


def dynamics_period_starts(start: date, end: date, granularity: str) -> list[date]:
    """Все начала периодов ``[start, end]`` включительно, без пропуска пустых."""
    first = start if granularity == "day" else start - timedelta(days=start.weekday())
    step_days = 1 if granularity == "day" else 7
    if end < first:
        return []
    periods_count = (end - first).days // step_days + 1
    if periods_count > MAX_TIME_SERIES_PERIODS:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Слишком длинный период динамики: максимум {MAX_TIME_SERIES_PERIODS} "
                f"периодов ({granularity}). Уточните date_from/date_to"
            ),
        )
    step = timedelta(days=step_days)
    return [first + index * step for index in range(periods_count)]


async def fetch_dynamics_period_counts(
    session: AsyncSession,
    current_user: User,
    subject: str,
    *,
    test_template_id: Optional[int] = None,
    student_id: Optional[uuid.UUID] = None,
    group_id: Optional[int] = None,
    group_member_ids: Optional[list[uuid.UUID]] = None,
    assignment_id: Optional[int] = None,
    mode: str = "control",
    granularity: str = "day",
    date_from=None,
    date_to=None,
) -> Dict[date, dict]:
    """Начатые/завершённые попытки по периодам (UTC), агрегация в SQL.

    Когорта периода определяется датой начала попытки (``started_at``): тот же
    фильтр ``started_at`` по ``date_from``/``date_to`` и те же UTC-корзины, что и
    у точек динамики. ``completed`` означает факт наличия ``finished_at``, даже
    если попытка завершена позже конца периода. Правило выбора попыток здесь не
    применяется — это показатель активности среза.
    """
    period = func.date_trunc(granularity, TestAttempt.started_at)
    mode_expr = func.coalesce(Assignment.mode, "exam")
    trainer_draft_expr = func.sum(case(
        (
            and_(TestAttempt.finished_at.is_(None), mode_expr == "trainer"),
            1,
        ),
        else_=0,
    ))
    live_expr = func.sum(case(
        (
            and_(
                TestAttempt.finished_at.is_(None),
                mode_expr != "trainer",
            ),
            1,
        ),
        else_=0,
    ))
    stmt = (
        select(
            period,
            func.count(TestAttempt.id),
            func.count(TestAttempt.finished_at),
            trainer_draft_expr,
            live_expr,
        )
        .join(TestTemplate, TestTemplate.id == TestAttempt.test_template_id)
        .outerjoin(Assignment, Assignment.id == TestAttempt.assignment_id)
        .where(TestTemplate.subject == subject)
    )
    modes = mode_query_values(mode)
    if modes is not None:
        stmt = stmt.where(func.coalesce(Assignment.mode, "exam").in_(modes))
    if test_template_id is not None:
        stmt = stmt.where(TestAttempt.test_template_id == test_template_id)
    if assignment_id is not None:
        stmt = stmt.where(TestAttempt.assignment_id == assignment_id)
    if student_id is not None:
        stmt = stmt.where(TestAttempt.student_id == student_id)
    elif group_id is not None:
        conditions = [Assignment.group_id == group_id]
        if group_member_ids:
            conditions.append(TestAttempt.student_id.in_(group_member_ids))
        stmt = stmt.where(or_(*conditions))
    start = _dt_start(date_from)
    end = _dt_end_exclusive(date_to)
    if start is not None:
        stmt = stmt.where(TestAttempt.started_at >= start)
    if end is not None:
        stmt = stmt.where(TestAttempt.started_at < end)
    accessible = accessible_students_subquery(current_user)
    if accessible is not None:
        stmt = stmt.where(TestAttempt.student_id.in_(select(accessible.c.student_id)))
    stmt = stmt.group_by(period).order_by(period)
    rows = (await session.execute(stmt)).all()
    out: Dict[date, dict] = {}
    for period_start, started, completed, trainer_drafts, live in rows:
        if period_start is None:
            continue
        started_count = int(started or 0)
        completed_count = int(completed or 0)
        draft_count = int(trainer_drafts or 0)
        live_count = int(live or 0)
        out[period_start.date()] = {
            "started": started_count,
            "completed": completed_count,
            "trainer_drafts": draft_count,
            "live": live_count,
            "stat_eligible": started_count - live_count,
        }
    return out


async def build_dynamics_report(
    session: AsyncSession,
    current_user: User,
    subject: str,
    *,
    test_template_id: Optional[int] = None,
    student_id: Optional[uuid.UUID] = None,
    group_id: Optional[int] = None,
    assignment_id: Optional[int] = None,
    mode: str = "control",
    attempt_rule: str = DYNAMICS_DEFAULT_ATTEMPT_RULE,
    period_granularity: str = "day",
    date_from=None,
    date_to=None,
) -> dict:
    """Динамика результатов: реальные попытки, серии пересдач, тепловая карта.

    Каждая точка ``attempts[]`` — сохранённая завершённая попытка с собственным
    ``attempt_id`` (синтетических попыток нет). Пересдачи одного варианта
    связываются в серию ``(student_id, subject, test_template_id)`` независимо от
    ``assignment_id``. ``attempt_rule`` определяет, какие точки серии выбраны для
    метрик (``selected_by_rule``); ``all`` возвращает все завершённые попытки, а
    агрегаты считаются суммами баллов, без усреднения процентов.

    Период ``date_from``/``date_to`` (день включительно, naive UTC) задаёт
    когорту по ``started_at``: все попытки, начатые в периоде, относятся к ней.
    Точки ``attempts[]``, ``group_series`` и ``task_heatmap`` считают только
    завершённые попытки этой когорты (включая завершённые позже ``date_to``), а
    начатые до периода исключаются даже при завершении внутри него.

    ``group_time_series`` — активность среза по периодам UTC (``day``/``week``),
    включая пустые периоды: ``started``/``completed``/``completion_rate`` по
    всем попыткам той же когорты, сгруппированным по ``started_at`` (``completed``
    — у попытки есть ``finished_at``, даже если позже конца периода; правило не
    применяется), а ``attempts``/``avg_score`` — по выбранным правилом
    завершённым попыткам периода. Метрики согласованы с аналитикой варианта:
    ``raw_score_percent`` = ``sum(earned) / sum(graded max) * 100``,
    ``на_проверке`` исключён из graded-знаменателя (``pending_count`` отдельно),
    ``mastery_percent`` считается по единому baseline предмета отдельным полем.
    """
    if attempt_rule not in ATTEMPT_RULES:
        raise HTTPException(status_code=422, detail="Некорректный attempt_rule")
    if mode not in MODE_FILTERS:
        raise HTTPException(status_code=422, detail="Некорректный mode")
    if period_granularity not in DYNAMICS_PERIOD_GRANULARITIES:
        raise HTTPException(
            status_code=422, detail="Некорректный period_granularity"
        )
    if student_id is not None and group_id is not None:
        raise HTTPException(
            status_code=422, detail="student_id и group_id взаимоисключающие"
        )
    validate_date_range(date_from, date_to)

    template, group, group_member_ids, _assignment = await _resolve_dynamics_scope(
        session,
        current_user,
        subject,
        test_template_id=test_template_id,
        student_id=student_id,
        group_id=group_id,
        assignment_id=assignment_id,
    )

    await _finalize_dynamics_scope(
        session,
        current_user,
        subject,
        assignment_id=assignment_id,
        test_template_id=test_template_id,
        group_id=group_id,
        group_member_ids=group_member_ids,
        student_id=student_id,
        mode=mode,
    )

    rows = await fetch_dynamics_attempts(
        session,
        current_user,
        subject,
        test_template_id=test_template_id,
        student_id=student_id,
        group_id=group_id,
        group_member_ids=group_member_ids,
        assignment_id=assignment_id,
        mode=mode,
        date_from=date_from,
        date_to=date_to,
    )

    # Серии пересдач и выбранные правилом stat-eligible попытки.
    attempts_by_series: Dict[str, list[TestAttempt]] = defaultdict(list)
    assignment_modes: Dict[int, Optional[str]] = {}
    for attempt, row_template, row_assignment in rows:
        key = dynamics_series_key(attempt.student_id, row_template.subject, attempt.test_template_id)
        attempts_by_series[key].append(attempt)
        if attempt.assignment_id is not None:
            assignment_modes[attempt.assignment_id] = (
                row_assignment.mode if row_assignment is not None else None
            )
    selection_scores = await load_selection_scores_by_attempt(
        session,
        [attempt for attempt, _, _ in rows],
        assignment_modes=assignment_modes,
    )
    selected_attempt_ids: set[uuid.UUID] = set()
    for series_attempts in attempts_by_series.values():
        for attempt in pick_attempts_by_rule(
            series_attempts,
            attempt_rule,
            assignment_modes=assignment_modes,
            scores=selection_scores,
        ):
            selected_attempt_ids.add(attempt.id)

    template_ids = sorted({attempt.test_template_id for attempt, _, _ in rows})
    variant_titles: Dict[int, str] = {}
    for attempt, row_template, _ in rows:
        variant_titles[attempt.test_template_id] = row_template.title
    tasks_by_template = await load_task_rows_for_templates(session, template_ids)
    max_scores = await _template_max_scores(session, template_ids)

    attempt_ids = [attempt.id for attempt, _, _ in rows]
    answers_by_attempt = await fetch_answers_for_attempts(session, attempt_ids)
    attached_answer_ids = await fetch_answer_attachment_flags(
        session,
        [ans.id for answer_map in answers_by_attempt.values() for ans in answer_map.values()],
    )

    student_ids = {attempt.student_id for attempt, _, _ in rows}
    usernames: Dict[uuid.UUID, str] = {}
    if student_ids:
        usernames = dict(
            (
                await session.execute(
                    select(User.id, User.username).where(User.id.in_(student_ids))
                )
            ).all()
        )
    assignment_group_ids = {
        row_assignment.group_id
        for _, _, row_assignment in rows
        if row_assignment is not None and row_assignment.group_id is not None
    }
    group_names: Dict[int, str] = {}
    if assignment_group_ids:
        group_names = dict(
            (
                await session.execute(
                    select(Group.id, Group.name).where(
                        Group.id.in_(assignment_group_ids)
                    )
                )
            ).all()
        )

    # Единый baseline mastery предмета — как в overview/task-mastery, но с
    # когортой по started_at, согласованной с периодом динамики. Правило
    # попыток применяется по серии (student_id, test_template_id), как в
    # динамике, а не по отдельному назначению.
    baseline_modes = mode_query_values(mode) or ["exam", "trainer", "simulation"]
    baseline_allowed_ids = None
    if attempt_rule != "all":
        baseline_attempts = await fetch_subject_attempts_for_rule(
            session,
            current_user,
            subject,
            baseline_modes,
            date_from=date_from,
            date_to=date_to,
            date_by_started_only=True,
        )
        baseline_assignment_modes = await load_assignment_modes(
            session, baseline_attempts
        )
        baseline_selection_scores = await load_selection_scores_by_attempt(
            session, baseline_attempts, assignment_modes=baseline_assignment_modes
        )
        baseline_allowed_ids = allowed_attempt_ids_by_rule(
            baseline_attempts,
            attempt_rule,
            by_series=True,
            assignment_modes=baseline_assignment_modes,
            scores=baseline_selection_scores,
        )
    baseline_by_number = await load_subject_baseline_aggregates(
        session,
        current_user,
        subject,
        modes=baseline_modes,
        include_drafts=True,
        date_from=date_from,
        date_to=date_to,
        attempt_rule=attempt_rule,
        allowed_attempt_ids=baseline_allowed_ids,
        date_by_started_only=True,
    )

    now = datetime.utcnow()
    heatmap_cells: Dict[tuple, dict] = {}
    points: list[dict] = []
    total_graded_observations = 0
    total_pending_observations = 0

    for attempt, row_template, row_assignment in rows:
        answer_map = answers_by_attempt.get(attempt.id, {})
        # Метрики тепловой карты считаются только по попыткам, выбранным
        # правилом (attempt_rule); точка возвращается в любом случае, потому
        # что это реальная сохранённая попытка.
        selected = attempt.id in selected_attempt_ids

        def heatmap_cell(task: Task, order: int, max_points: float) -> dict:
            cell_key = (attempt.test_template_id, task.id, order)
            existing = heatmap_cells.get(cell_key)
            if existing is None:
                if len(heatmap_cells) >= MAX_HEATMAP_ROWS:
                    raise HTTPException(
                        status_code=422,
                        detail=(
                            f"Слишком много ячеек тепловой карты: максимум {MAX_HEATMAP_ROWS}. "
                            "Уточните период, вариант или группу"
                        ),
                    )
                number = task.exam_number if task.exam_number is not None else task.number
                existing = heatmap_cells[cell_key] = {
                    "key": f"{subject}:{attempt.test_template_id}:{task.id}:{order}",
                    "subject": subject,
                    "test_template_id": attempt.test_template_id,
                    "variant_title": variant_titles.get(attempt.test_template_id),
                    "task_id": task.id,
                    "position": order,
                    "number": number,
                    "max_points": max_points,
                    "earned_points": 0.0,
                    "max_points_total": 0.0,
                    "correct_count": 0,
                    "partial_count": 0,
                    "incorrect_count": 0,
                    "pending_count": 0,
                    "no_answer_count": 0,
                    "attempts_count": 0,
                    "student_ids": set(),
                    "observations": [],
                }
            existing["attempts_count"] += 1
            existing["student_ids"].add(attempt.student_id)
            return existing

        earned_points = 0.0
        graded_max = 0.0
        graded_count = 0
        pending_count = 0
        seen_task_ids: set[uuid.UUID] = set()
        for task, order in tasks_by_template.get(attempt.test_template_id, []):
            # Наблюдение уникально по паре (attempt_id, task_id): дубли позиций
            # одного задания не должны удваивать вклад попытки.
            if task.id in seen_task_ids:
                continue
            seen_task_ids.add(task.id)
            max_points = task_max_points_for(task.number, task.key, task.max_score)
            answer = answer_map.get(task.id)
            has_answer = answer is not None and answer_has_content(
                answer,
                has_attachments=answer is not None and answer.id in attached_answer_ids,
            )
            status = status_for_points(
                answer.points if answer else None,
                max_points,
                answer.status if answer else None,
                has_answer,
            )
            if status == "no_answer":
                if selected:
                    heatmap_cell(task, order, max_points)["no_answer_count"] += 1
                continue
            if status == STATUS_AWAITING_REVIEW:
                # На проверке: вне graded-числителя и знаменателя.
                pending_count += 1
                if selected:
                    heatmap_cell(task, order, max_points)["pending_count"] += 1
                    total_pending_observations += 1
                continue
            points_value = float(answer.points or 0.0) if answer else 0.0
            earned_points += points_value
            graded_max += max_points
            graded_count += 1
            if not selected:
                continue
            cell = heatmap_cell(task, order, max_points)
            if status == "correct":
                cell["correct_count"] += 1
            elif status == "partial":
                cell["partial_count"] += 1
            else:
                cell["incorrect_count"] += 1
            cell["earned_points"] += points_value
            cell["max_points_total"] += max_points
            cell["observations"].append(
                Observation(
                    value=observation_value(status, points_value, max_points) or 0.0,
                    answered_at=(answer.answered_at if answer else None) or now,
                    status=status,
                )
            )
            total_graded_observations += 1

        raw_percent = (
            raw_score_percent(earned_points, graded_max)
            if graded_count > 0
            else None
        )
        execution_minutes = None
        if attempt.started_at and attempt.finished_at:
            execution_minutes = round(
                (attempt.finished_at - attempt.started_at).total_seconds() / 60, 1
            )
        points.append(
            {
                "attempt_id": attempt.id,
                "series_key": dynamics_series_key(
                    attempt.student_id, row_template.subject, attempt.test_template_id
                ),
                "student_id": attempt.student_id,
                "username": usernames.get(attempt.student_id, "?"),
                "assignment_id": attempt.assignment_id,
                "assignment_group_id": (
                    row_assignment.group_id if row_assignment is not None else None
                ),
                "group_name": group_names.get(row_assignment.group_id)
                if row_assignment is not None
                else None,
                "test_template_id": attempt.test_template_id,
                "variant_title": row_template.title,
                "subject": row_template.subject,
                "mode": row_assignment.mode if row_assignment is not None else None,
                "attempt_number": attempt.attempt_number,
                "started_at": attempt.started_at,
                "finished_at": attempt.finished_at,
                "is_finished": attempt.finished_at is not None,
                "is_draft": attempt.finished_at is None,
                "status": "finished" if attempt.finished_at is not None else "in_progress",
                "stat_eligible": True,
                "execution_time_minutes": execution_minutes,
                "score": round(earned_points, 2),
                "graded_max_score": round(graded_max, 2),
                "max_score": max_scores.get(attempt.test_template_id),
                "raw_score_percent": raw_percent,
                "graded_count": graded_count,
                "pending_count": pending_count,
                "selected_by_rule": attempt.id in selected_attempt_ids,
            }
        )

    heatmap_tasks: list[dict] = []
    for cell in heatmap_cells.values():
        observations = cell.pop("observations")
        student_ids_in_cell = cell.pop("student_ids")
        base_agg = baseline_by_number.get(cell["number"])
        mastery = (
            calc_mastery_percent(aggregate(observations, now), baseline_value(base_agg))
            if observations
            else None
        )
        cell["graded_count"] = (
            cell["correct_count"] + cell["partial_count"] + cell["incorrect_count"]
        )
        cell["earned_points"] = round(cell["earned_points"], 2)
        cell["max_points_total"] = round(cell["max_points_total"], 2)
        cell["raw_score_percent"] = raw_score_percent(
            cell["earned_points"], cell["max_points_total"]
        )
        cell["mastery_percent"] = mastery
        cell["students_count"] = len(student_ids_in_cell)
        heatmap_tasks.append(cell)
    heatmap_tasks.sort(
        key=lambda item: (item["test_template_id"], item["position"], str(item["task_id"]))
    )

    # Групповой агрегат строится из показателей учеников, а не из сырых ответов:
    # сначала сырой процент ученика по выбранным попыткам варианта, затем среднее
    # по ученикам и прозрачные суммы баллов.
    selected_points = [point for point in points if point["selected_by_rule"]]
    buckets: Dict[int, dict] = {}
    for point in selected_points:
        bucket = buckets.get(point["test_template_id"])
        if bucket is None:
            bucket = buckets[point["test_template_id"]] = {
                "test_template_id": point["test_template_id"],
                "variant_title": point["variant_title"],
                "attempts_count": 0,
                "pending_count": 0,
                "first_finished_at": point["finished_at"],
                "last_finished_at": point["finished_at"],
                "students": {},
            }
        bucket["attempts_count"] += 1
        bucket["pending_count"] += point["pending_count"]
        if point["finished_at"] is not None:
            if bucket["first_finished_at"] is None or point["finished_at"] < bucket["first_finished_at"]:
                bucket["first_finished_at"] = point["finished_at"]
            if bucket["last_finished_at"] is None or point["finished_at"] > bucket["last_finished_at"]:
                bucket["last_finished_at"] = point["finished_at"]
        student_entry = bucket["students"].get(point["student_id"])
        if student_entry is None:
            student_entry = bucket["students"][point["student_id"]] = {
                "student_id": point["student_id"],
                "username": point["username"],
                "attempts_count": 0,
                "score": 0.0,
                "graded_max_score": 0.0,
                "graded_count": 0,
                "pending_count": 0,
            }
        student_entry["attempts_count"] += 1
        student_entry["score"] += point["score"]
        student_entry["graded_max_score"] += point["graded_max_score"]
        student_entry["graded_count"] += point["graded_count"]
        student_entry["pending_count"] += point["pending_count"]

    group_series: list[dict] = []
    for bucket in buckets.values():
        students_out = []
        earned_total = 0.0
        graded_max_total = 0.0
        student_percents: list[float] = []
        graded_students_count = 0
        for student_entry in bucket["students"].values():
            raw = (
                raw_score_percent(
                    student_entry["score"], student_entry["graded_max_score"]
                )
                if student_entry["graded_count"] > 0
                else None
            )
            if raw is not None:
                graded_students_count += 1
                student_percents.append(float(raw))
            earned_total += student_entry["score"]
            graded_max_total += student_entry["graded_max_score"]
            students_out.append(
                {
                    "student_id": student_entry["student_id"],
                    "username": student_entry["username"],
                    "attempts_count": student_entry["attempts_count"],
                    "score": round(student_entry["score"], 2),
                    "graded_max_score": round(student_entry["graded_max_score"], 2),
                    "graded_count": student_entry["graded_count"],
                    "pending_count": student_entry["pending_count"],
                    "raw_score_percent": raw,
                }
            )
        students_out.sort(key=lambda item: (item["username"] or "").lower())
        group_series.append(
            {
                "test_template_id": bucket["test_template_id"],
                "variant_title": bucket["variant_title"],
                "attempts_count": bucket["attempts_count"],
                # students_count — знаменатель avg_student_raw_score_percent
                # (ученики с graded-данными); participants_count — все ученики
                # варианта, включая только pending/no graded.
                "students_count": graded_students_count,
                "participants_count": len(students_out),
                "first_finished_at": bucket["first_finished_at"],
                "last_finished_at": bucket["last_finished_at"],
                "earned_points": round(earned_total, 2),
                "max_points_total": round(graded_max_total, 2),
                "raw_score_percent": raw_score_percent(earned_total, graded_max_total),
                # Среднее по ученикам: каждый ученик весит одинаково.
                "avg_student_raw_score_percent": (
                    round(sum(student_percents) / len(student_percents), 1)
                    if student_percents
                    else None
                ),
                "pending_count": bucket["pending_count"],
                "students": students_out,
            }
        )
    group_series.sort(
        key=lambda item: (
            item["first_finished_at"] is None,
            item["first_finished_at"] or datetime.min,
            item["test_template_id"],
        )
    )

    # Групповая time-series по периодам UTC (включая пустые периоды).
    # Знаменатели: completion_rate = completed / started по попыткам, начатым
    # в периоде (правило не применяется); avg_score — среднее по ученикам от
    # сырого процента каждого ученика по выбранным правилом попыткам периода.
    period_counts = await fetch_dynamics_period_counts(
        session,
        current_user,
        subject,
        test_template_id=test_template_id,
        student_id=student_id,
        group_id=group_id,
        group_member_ids=group_member_ids,
        assignment_id=assignment_id,
        mode=mode,
        granularity=period_granularity,
        date_from=date_from,
        date_to=date_to,
    )
    selected_by_period: Dict[date, list[dict]] = defaultdict(list)
    for point in selected_points:
        selected_by_period[
            dynamics_period_start(point["started_at"], period_granularity)
        ].append(point)
    data_periods = set(period_counts.keys()) | {
        dynamics_period_start(point["started_at"], period_granularity)
        for point in points
    }
    if date_from is not None:
        # Для week граница когорты (среда) может быть позже периода данных
        # (понедельник той же недели): выравниваем вниз до начала периода.
        range_start: Optional[date] = dynamics_period_start(
            date_from, period_granularity
        )
    elif data_periods:
        range_start = min(data_periods)
    elif date_to is not None:
        range_start = date_to
    else:
        range_start = None
    if date_to is not None:
        range_end: Optional[date] = date_to
    elif data_periods:
        range_end = max(data_periods)
    else:
        range_end = range_start

    group_time_series: list[dict] = []
    step_days = 1 if period_granularity == "day" else 7
    if range_start is not None and range_end is not None and range_start <= range_end:
        for period_start in dynamics_period_starts(
            range_start, range_end, period_granularity
        ):
            period_points = selected_by_period.get(period_start, [])
            counts = period_counts.get(period_start, {})
            started = counts.get("started", 0)
            completed = counts.get("completed", 0)
            trainer_drafts = counts.get("trainer_drafts", 0)
            live_only = counts.get("live", 0)
            stat_eligible = counts.get("stat_eligible", 0)
            scored_attempts = sum(
                1 for point in period_points if point["graded_count"] > 0
            )
            per_student: Dict[uuid.UUID, list[float]] = {}
            for point in period_points:
                if point["graded_count"] <= 0:
                    continue
                acc = per_student.setdefault(point["student_id"], [0.0, 0.0])
                acc[0] += point["score"]
                acc[1] += point["graded_max_score"]
            student_percents = [
                raw_score_percent(earned, max_score)
                for earned, max_score in per_student.values()
                if max_score > 0
            ]
            student_percents = [
                value for value in student_percents if value is not None
            ]
            participant_ids = {
                point["student_id"] for point in period_points
            }
            group_time_series.append(
                {
                    "period_start": period_start.isoformat(),
                    "period_end": (
                        period_start + timedelta(days=step_days)
                    ).isoformat(),
                    "started": started,
                    "completed": completed,
                    "trainer_drafts": trainer_drafts,
                    "live": live_only,
                    "stat_eligible": stat_eligible,
                    "completion_rate": (
                        round(completed / started * 100, 1) if started > 0 else None
                    ),
                    "attempts": len(period_points),
                    "scored_attempts": scored_attempts,
                    # students_count — знаменатель avg_score (ученики с graded);
                    # participants_count — все ученики с выбранными попытками
                    # периода, включая только pending.
                    "students_count": len(student_percents),
                    "participants_count": len(participant_ids),
                    "avg_score": (
                        round(sum(student_percents) / len(student_percents), 1)
                        if student_percents
                        else None
                    ),
                }
            )

    if group_id is not None:
        group_key = f"group:{group_id}"
        group_title = group.name if group is not None else None
    elif student_id is not None:
        group_key = f"student:{student_id}"
        group_title = usernames.get(student_id)
    else:
        group_key = "scope"
        group_title = None

    selected_student_ids = {point["student_id"] for point in selected_points}
    graded_student_ids = {
        point["student_id"] for point in selected_points if point["graded_count"] > 0
    }
    period_finished_total = sum(
        item["completed"] for item in period_counts.values()
    )
    period_trainer_drafts_total = sum(
        item["trainer_drafts"] for item in period_counts.values()
    )
    period_live_total = sum(item["live"] for item in period_counts.values())
    period_stat_eligible_total = sum(
        item["stat_eligible"] for item in period_counts.values()
    )
    modes_out = mode_query_values(mode) or ["exam", "simulation", "trainer"]
    return {
        "context": {
            "subject": subject,
            "test_template_id": test_template_id,
            "variant_title": template.title if template is not None else None,
            "student_id": student_id,
            "group_id": group_id,
            "assignment_id": assignment_id,
            "mode": mode,
            "modes": modes_out,
            "attempt_rule": attempt_rule,
            "period_granularity": period_granularity,
            "date_from": date_from.isoformat() if date_from else None,
            "date_to": date_to.isoformat() if date_to else None,
            "series_key_format": DYNAMICS_SERIES_KEY_FORMAT,
        },
        "period_granularity": period_granularity,
        "denominator": {
            # Stat-eligible попытки среза (каждая точка — TestAttempt):
            # завершённые control + trainer-черновики.
            "attempts_count": len(points),
            "finished_attempts_count": period_finished_total,
            "trainer_draft_attempts_count": period_trainer_drafts_total,
            "live_attempts_count": period_live_total,
            "stat_eligible_attempts_count": period_stat_eligible_total,
            "finished_count": period_finished_total,
            "draft_count": period_trainer_drafts_total,
            "live_count": period_live_total,
            "stat_eligible_count": period_stat_eligible_total,
            "selected_attempts_count": len(selected_attempt_ids),
            "series_count": len(attempts_by_series),
            "students_count": len(student_ids),
            "variants_count": len(template_ids),
            # Знаменатели метрик (тепловая карта/групповой агрегат) — только по
            # попыткам, выбранным правилом; pending отдельно от graded.
            "graded_observations": total_graded_observations,
            "pending_observations": total_pending_observations,
            "periods_count": len(group_time_series),
        },
        "attempts": points,
        "group_time_series": group_time_series,
        "group_series": {
            "key": group_key,
            "title": group_title,
            "metric": "avg_student_raw_score_percent",
            "attempts_count": len(selected_points),
            # students_count — ученики с graded-данными (знаменатель среднего);
            # participants_count — все ученики с выбранными попытками.
            "students_count": len(graded_student_ids),
            "participants_count": len(selected_student_ids),
            "series": group_series,
        },
        "task_heatmap": {
            "key_format": "subject:test_template_id:task_id:position",
            "graded_observations": total_graded_observations,
            "pending_observations": total_pending_observations,
            "tasks": heatmap_tasks,
        },
    }
