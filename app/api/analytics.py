from datetime import datetime
from typing import Dict, Optional
import uuid
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.api.access import can_access_student, is_admin
from app.api.deps import get_current_user, require_role
from app.core.grading import task_max_points_for
from app.models.models import (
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
) -> dict:
    """Строка матрицы: ученик и его последняя попытка (или её отсутствие)."""
    execution_time_minutes = None
    if attempt is not None and attempt.finished_at and attempt.started_at:
        delta = attempt.finished_at - attempt.started_at
        execution_time_minutes = round(delta.total_seconds() / 60, 1)

    return {
        "attempt_id": attempt.id if attempt is not None else None,
        "assignment_id": assignment_id,
        "group_id": group_id,
        "group_name": group_name,
        "student_id": student_id,
        "username": username,
        "mode": mode,
        "score": attempt.score if attempt is not None else None,
        "started_at": attempt.started_at if attempt is not None else None,
        "finished_at": attempt.finished_at if attempt is not None else None,
        "is_finished": bool(attempt is not None and attempt.finished_at is not None),
        "has_attempt": attempt is not None,
        "attempts_count": attempts_count,
        "execution_time_minutes": execution_time_minutes,
        "statuses": _statuses_for(answer_map, orders_by_task),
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

    # 2. Метаданные варианта: название и список заданий по порядку.
    template = (
        await session.execute(
            select(TestTemplate).where(TestTemplate.id == assignment.test_template_id)
        )
    ).scalar_one_or_none()

    tasks_meta, orders_by_task, max_score = await _load_tasks_meta(
        session, assignment.test_template_id
    )

    # 3. Кому назначен вариант: вся группа либо конкретный ученик.
    if assignment.group_id is not None:
        members_by_group = await _collect_group_members(session, [assignment.group_id])
        student_ids = members_by_group.get(assignment.group_id, [])
    elif assignment.student_id is not None:
        student_ids = [assignment.student_id]
    else:
        student_ids = []

    usernames = await _usernames_for(session, set(student_ids))

    # 4. Только последняя попытка каждого ученика по этому назначению.
    last, counts = await _last_attempts(session, [assignment_id])
    answers_by_attempt = await _answers_by_attempt(
        session, [attempt.id for attempt in last.values()]
    )

    results = []
    for student_id in student_ids:
        attempt = last.get((assignment_id, student_id))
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
                answer_map=answers_by_attempt.get(attempt.id, {}) if attempt else {},
                orders_by_task=orders_by_task,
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


@router.get("/variants/{test_template_id}")
async def get_variant_analytics(
    test_template_id: int,
    group_id: Optional[int] = Query(None, description="Показать только выбранную группу"),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher"))
):
    """
    Аналитика по варианту: все ученики, которым назначен этот вариант
    (во всех группах учителя), и их ПОСЛЕДНЯЯ попытка по каждому назначению.

    Можно отфильтровать по конкретной группе (`?group_id=`). Строки отсортированы
    по группе, затем по ученику — так удобно смотреть срез «по группам».
    """
    template = (
        await session.execute(select(TestTemplate).where(TestTemplate.id == test_template_id))
    ).scalar_one_or_none()
    if template is None:
        raise HTTPException(status_code=404, detail="Вариант не найден")

    user_is_admin = "admin" in [role.name for role in current_user.roles]

    stmt = select(Assignment).where(Assignment.test_template_id == test_template_id)
    if group_id is not None:
        stmt = stmt.where(Assignment.group_id == group_id)
    assignments = list((await session.execute(stmt)).scalars().all())

    # Доступ: админ — всё; учитель — свои назначения и назначения на свои группы.
    group_ids = {item.group_id for item in assignments if item.group_id is not None}
    groups_by_id: Dict[int, Group] = {}
    if group_ids:
        group_rows = (
            await session.execute(select(Group).where(Group.id.in_(group_ids)))
        ).scalars().all()
        groups_by_id = {group.id: group for group in group_rows}

    if not user_is_admin:
        assignments = [
            item for item in assignments
            if item.assigned_by == current_user.id
            or (
                item.group_id is not None
                and groups_by_id.get(item.group_id) is not None
                and groups_by_id[item.group_id].teacher_id == current_user.id
            )
        ]

    assignment_ids = [item.id for item in assignments]
    group_ids = {item.group_id for item in assignments if item.group_id is not None}

    tasks_meta, orders_by_task, max_score = await _load_tasks_meta(session, test_template_id)
    members_by_group = await _collect_group_members(session, list(group_ids))

    student_ids: set[uuid.UUID] = set()
    for item in assignments:
        if item.group_id is not None:
            student_ids.update(members_by_group.get(item.group_id, []))
        elif item.student_id is not None:
            student_ids.add(item.student_id)

    usernames = await _usernames_for(session, student_ids)
    last, counts = await _last_attempts(session, assignment_ids)
    answers_by_attempt = await _answers_by_attempt(
        session, [attempt.id for attempt in last.values()]
    )

    results = []
    for item in assignments:
        if item.group_id is not None:
            group = groups_by_id.get(item.group_id)
            group_name = group.name if group is not None else None
            members = members_by_group.get(item.group_id, [])
        else:
            group_name = None
            members = [item.student_id] if item.student_id is not None else []

        for student_id in members:
            attempt = last.get((item.id, student_id))
            results.append(
                _submission(
                    attempt,
                    assignment_id=item.id,
                    group_id=item.group_id,
                    group_name=group_name,
                    student_id=student_id,
                    username=usernames.get(student_id, "—"),
                    mode=item.mode,
                    attempts_count=counts.get((item.id, student_id), 0),
                    answer_map=answers_by_attempt.get(attempt.id, {}) if attempt else {},
                    orders_by_task=orders_by_task,
                )
            )

    # Сортировка «по группам»: сначала группа, затем ученик.
    results.sort(
        key=lambda item: ((item["group_name"] or "").lower(), item["username"].lower())
    )

    modes = {item["mode"] for item in results}
    return {
        "test_template_id": test_template_id,
        "variant_title": template.title,
        "group_id": group_id,
        "mode": modes.pop() if len(modes) == 1 else None,
        "max_score": max_score,
        "tasks": tasks_meta,
        "assigned_count": len(results),
        "submissions_count": sum(1 for item in results if item["has_attempt"]),
        "submissions": results,
    }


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

    # Получаем все попытки ученика
    attempts_stmt = select(TestAttempt).where(TestAttempt.student_id == student_id).order_by(TestAttempt.started_at.desc())
    res = await session.execute(attempts_stmt)
    attempts = res.scalars().all()

    attempts_data = []
    total_score = 0
    finished_count = 0

    for att in attempts:
        if att.score is not None:
            total_score += att.score
            finished_count += 1

        attempts_data.append({
            "attempt_id": att.id,
            "test_template_id": att.test_template_id,
            "score": att.score,
            "started_at": att.started_at,
            "finished_at": att.finished_at
        })

    avg_score = round(total_score / finished_count, 2) if finished_count > 0 else 0.0

    return {
        "student_id": student.id,
        "username": student.username,
        "total_attempts": len(attempts),
        "finished_attempts": finished_count,
        "average_score": avg_score,
        "attempts": attempts_data
    }


@router.get("/groups/{group_id}/tasks-stats")
async def get_group_tasks_statistics(
    group_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher"))
):
    """
    Срез по номерам заданий ЕГЭ (1-27) для группы:
    какие задачи вызывают наибольшие трудности (процент правильных решений по номерам).
    """
    # 1. Проверяем группу
    group_stmt = select(Group).where(Group.id == group_id)
    group_res = await session.execute(group_stmt)
    group = group_res.scalar_one_or_none()
    if not group or (group.teacher_id != current_user.id and not is_admin(current_user)):
        raise HTTPException(status_code=403, detail="Группа не найдена или нет доступа")

    # 2. Собираем все ответы студентов этой группы по всем попыткам
    # Связываем StudentAnswer -> TestAttempt -> Assignment -> Group (или через student_id в группе)
    from app.models.models import group_students
    
    # Запрос на получение всех ответов студентов, состоящих в этой группе
    stmt = (
        select(StudentAnswer, Task.number)
        .join(TestAttempt, TestAttempt.id == StudentAnswer.attempt_id)
        .join(Task, Task.id == StudentAnswer.task_id)
        .join(group_students, group_students.c.student_id == TestAttempt.student_id)
        .where(group_students.c.group_id == group_id)
    )
    res = await session.execute(stmt)
    rows = res.all()

    # Агрегируем статистику по номерам задач ЕГЭ (1-27)
    stats = {}  # { task_number: {"total": X, "correct": Y} }
    
    for answer, task_number in rows:
        if task_number not in stats:
            stats[task_number] = {"total": 0, "correct": 0}
        
        stats[task_number]["total"] += 1
        if answer.is_correct:
            stats[task_number]["correct"] += 1

    # Вычисляем процент успеха для каждого номера
    formatted_stats = []
    for task_num in sorted(stats.keys()):
        total = stats[task_num]["total"]
        correct = stats[task_num]["correct"]
        success_rate = round((correct / total) * 100, 1) if total > 0 else 0.0
        formatted_stats.append({
            "task_number": task_num,
            "total_answers": total,
            "correct_answers": correct,
            "success_rate_percent": success_rate
        })

    return {
        "group_id": group_id,
        "group_name": group.name,
        "tasks_statistics": formatted_stats
    }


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

    # 3. Получаем ответы ученика по этой попытке вместе с данными задач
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