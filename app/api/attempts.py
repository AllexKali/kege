from datetime import datetime
from typing import Dict, List
import uuid
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.api.deps import get_current_user
from app.models.models import (
    Assignment,
    StudentAnswer,
    Task,
    TestAttempt,
    TestTemplate,
    TestTemplateTask,
    User,
)
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/v1/attempts", tags=["Attempts & Solving"])

# --- Pydantic схемы ---
class StartAttemptRequest(BaseModel):
    assignment_id: int = Field(..., description="ID назначения (Assignment)")


class SubmitAnswerItem(BaseModel):
    task_id: uuid.UUID
    user_answer: str


class SubmitAttemptRequest(BaseModel):
    answers: List[SubmitAnswerItem]


# --- Эндпоинты ---

@router.post("/start", status_code=status.HTTP_201_CREATED)
async def start_test_attempt(
    data: StartAttemptRequest,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Начало прохождения теста учеником"""
    
    # 1. Проверяем существование назначения
    assignment_stmt = select(Assignment).where(Assignment.id == data.assignment_id)
    assignment_res = await session.execute(assignment_stmt)
    assignment = assignment_res.scalar_one_or_none()

    if not assignment:
        raise HTTPException(status_code=404, detail="Назначение не найдено")

    # 2. Проверяем дедлайн, если он установлен
    if assignment.deadline and datetime.utcnow() > assignment.deadline:
        raise HTTPException(status_code=400, detail="Срок сдачи этого теста уже истек")

    # 3. Получаем задачи варианта (TestTemplateTask) вместе с самими задачами (Task), отсортированные по порядку
    tasks_stmt = (
        select(Task, TestTemplateTask.order)
        .join(TestTemplateTask, TestTemplateTask.task_id == Task.id)
        .where(TestTemplateTask.test_template_id == assignment.test_template_id)
        .order_by(TestTemplateTask.order)
    )
    tasks_res = await session.execute(tasks_stmt)
    rows = tasks_res.all()

    if not rows:
        raise HTTPException(status_code=400, detail="В этом варианте пока нет задач")

    # 4. Создаем попытку (TestAttempt)
    new_attempt = TestAttempt(
        assignment_id=assignment.id,
        test_template_id=assignment.test_template_id,
        student_id=current_user.id,
        started_at=datetime.utcnow()
    )
    session.add(new_attempt)
    await session.commit()
    await session.refresh(new_attempt)

    # 5. Формируем список задач для ученика (скрываем правильные ответы!)
    tasks_for_student = []
    for task, order in rows:
        tasks_for_student.append({
            "order": order,
            "task_id": task.id,
            "number": task.number,  # Номер задания из ЕГЭ (1-27)
            "text": task.text,
            "file_id": task.file_id
        })

    return {
        "attempt_id": new_attempt.id,
        "started_at": new_attempt.started_at,
        "tasks": tasks_for_student
    }


@router.post("/{attempt_id}/submit")
async def submit_test_attempt(
    attempt_id: uuid.UUID,
    data: SubmitAttemptRequest,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Отправка ответов, автоматическая проверка и завершение попытки"""
    
    # 1. Ищем попытку
    attempt_stmt = select(TestAttempt).where(TestAttempt.id == attempt_id)
    attempt_res = await session.execute(attempt_stmt)
    attempt = attempt_res.scalar_one_or_none()

    if not attempt:
        raise HTTPException(status_code=404, detail="Попытка не найдена")

    if attempt.student_id != current_user.id:
        raise HTTPException(status_code=403, detail="Это чужая попытка")

    if attempt.finished_at:
        raise HTTPException(status_code=400, detail="Эта попытка уже завершена и сдана")

    # 2. Получаем все правильные ответы для задач этого варианта
    tasks_in_test_stmt = (
        select(Task.id, Task.answer)
        .join(TestTemplateTask, TestTemplateTask.task_id == Task.id)
        .where(TestTemplateTask.test_template_id == attempt.test_template_id)
    )
    tasks_res = await session.execute(tasks_in_test_stmt)
    correct_answers_map = {row.id: row.answer for row in tasks_res.all()}

    # 3. Обрабатываем каждый ответ ученика
    correct_count = 0
    total_tasks = len(correct_answers_map)
    student_answers_to_save = []

    for ans in data.answers:
        if ans.task_id not in correct_answers_map:
            continue  # Пропускаем чужие/несуществующие задачи
        
        correct_answer = correct_answers_map[ans.task_id]
        # Простая проверка на точное совпадение строки (можно сделать с trim / lowercase по необходимости)
        is_correct = (ans.user_answer.strip().lower() == correct_answer.strip().lower())

        if is_correct:
            correct_count += 1

        student_answers_to_save.append(
            StudentAnswer(
                attempt_id=attempt.id,
                task_id=ans.task_id,
                user_answer=ans.user_answer,
                is_correct=is_correct
            )
        )

    # 4. Сохраняем ответы и закрываем попытку
    session.add_all(student_answers_to_save)
    
    attempt.finished_at = datetime.utcnow()
    # Простая оценка: количество правильных ответов (или можно пересчитывать в первичные/тестовые баллы ЕГЭ позже)
    attempt.score = float(correct_count)

    await session.commit()

    return {
        "message": "Тест успешно сдан",
        "attempt_id": attempt.id,
        "correct_answers": correct_count,
        "total_tasks": total_tasks,
        "score": attempt.score,
        "finished_at": attempt.finished_at
    }