from datetime import datetime
from typing import Dict
import uuid
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.api.deps import get_current_user, require_role
from app.core.grading import task_max_points
from app.models.models import (
    Assignment,
    Group,
    StudentAnswer,
    Task,
    TestAttempt,
    TestTemplate,
    TestTemplateTask,
    User,
)

router = APIRouter(prefix="/api/v1/analytics", tags=["Analytics"])


@router.get("/assignments/{assignment_id}")
async def get_assignment_analytics(
    assignment_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher"))
):
    """
    Сводная статистика по конкретному назначению (варианту для группы):
    список всех попыток учеников, статусы, баллы и время выполнения.
    """
    # 1. Проверяем назначение и принадлежность группы учителю
    assignment_stmt = select(Assignment).where(Assignment.id == assignment_id)
    assignment_res = await session.execute(assignment_stmt)
    assignment = assignment_res.scalar_one_or_none()

    if not assignment:
        raise HTTPException(status_code=404, detail="Назначение не найдено")

    group_stmt = select(Group).where(Group.id == assignment.group_id)
    group_res = await session.execute(group_stmt)
    group = group_res.scalar_one_or_none()

    if group and group.teacher_id != current_user.id:
        raise HTTPException(status_code=403, detail="Доступ запрещен")

    # 2. Метаданные варианта: название, режим и список заданий по порядку.
    template = (
        await session.execute(
            select(TestTemplate).where(TestTemplate.id == assignment.test_template_id)
        )
    ).scalar_one_or_none()

    task_rows = (
        await session.execute(
            select(Task, TestTemplateTask.order)
            .join(TestTemplateTask, TestTemplateTask.task_id == Task.id)
            .where(TestTemplateTask.test_template_id == assignment.test_template_id)
            .order_by(TestTemplateTask.order)
        )
    ).all()

    tasks_meta = [
        {
            "order": order,
            "number": task.number,
            "max_points": task_max_points(task.number, task.key),
        }
        for task, order in task_rows
    ]
    max_score = sum(item["max_points"] for item in tasks_meta)

    # Одной задаче может соответствовать несколько позиций в варианте — держим список.
    orders_by_task: Dict[uuid.UUID, list[int]] = {}
    for task, order in task_rows:
        orders_by_task.setdefault(task.id, []).append(order)

    # 2. Получаем все попытки по этому назначению вместе с логинами учеников
    attempts_with_users_stmt = (
        select(TestAttempt, User.username)
        .join(User, User.id == TestAttempt.student_id)
        .where(TestAttempt.assignment_id == assignment_id)
    )
    res = await session.execute(attempts_with_users_stmt)
    rows = res.all()

    # Ответы по всем попыткам одним запросом — чтобы показать динамику по заданиям,
    # включая незавершённые тренировки (статус меняется в реальном времени).
    attempt_ids = [attempt.id for attempt, _ in rows]
    answers_by_attempt: Dict[uuid.UUID, Dict[uuid.UUID, StudentAnswer]] = {}
    if attempt_ids:
        answer_rows = (
            await session.execute(
                select(StudentAnswer).where(StudentAnswer.attempt_id.in_(attempt_ids))
            )
        ).scalars().all()
        for answer in answer_rows:
            answers_by_attempt.setdefault(answer.attempt_id, {})[answer.task_id] = answer

    results = []
    for attempt, username in rows:
        # Считаем время выполнения в минутах, если попытка завершена
        execution_time_minutes = None
        if attempt.finished_at and attempt.started_at:
            delta = attempt.finished_at - attempt.started_at
            execution_time_minutes = round(delta.total_seconds() / 60, 1)

        answers = answers_by_attempt.get(attempt.id, {})
        statuses = {}
        for task_id, orders in orders_by_task.items():
            answer = answers.get(task_id)
            if answer is not None and answer.status is not None:
                for order in orders:
                    statuses[str(order)] = answer.status

        results.append({
            "attempt_id": attempt.id,
            "student_id": attempt.student_id,
            "username": username,
            "score": attempt.score,
            "started_at": attempt.started_at,
            "finished_at": attempt.finished_at,
            "is_finished": attempt.finished_at is not None,
            "execution_time_minutes": execution_time_minutes,
            "statuses": statuses,
        })

    return {
        "assignment_id": assignment_id,
        "test_template_id": assignment.test_template_id,
        "variant_title": template.title if template is not None else None,
        "mode": assignment.mode,
        "group_id": assignment.group_id,
        "deadline": assignment.deadline,
        "max_score": max_score,
        "tasks": tasks_meta,
        "submissions_count": len(results),
        "submissions": results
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

    Доступ: учитель/админ — любому ученику; ученик — только себе.
    """
    user_roles = [role.name for role in current_user.roles]
    is_staff = ("teacher" in user_roles) or ("admin" in user_roles)
    if not is_staff and student_id != current_user.id:
        raise HTTPException(status_code=403, detail="Можно смотреть только свою статистику")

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
    if not group or group.teacher_id != current_user.id:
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

    # 2. Получаем ответы ученика по этой попытке вместе с данными задач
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