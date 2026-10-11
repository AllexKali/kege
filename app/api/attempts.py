from datetime import datetime
from typing import Dict, List, Optional
import uuid
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func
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

    # 2. Проверяем, что назначение адресовано этому ученику
    user_roles = [role.name for role in current_user.roles]
    is_staff = ("teacher" in user_roles) or ("admin" in user_roles)
    if not is_staff:
        if assignment.student_id is not None and assignment.student_id != current_user.id:
            raise HTTPException(status_code=403, detail="Это назначение предназначено другому ученику")
        if assignment.group_id is not None:
            from app.models.models import group_students

            member = (
                await session.execute(
                    select(group_students.c.group_id).where(
                        group_students.c.group_id == assignment.group_id,
                        group_students.c.student_id == current_user.id,
                    )
                )
            ).first() is not None
            if not member:
                raise HTTPException(status_code=403, detail="Вы не состоите в группе этого назначения")

    # 3. Проверяем время открытия, если оно задано
    if assignment.start_time and datetime.utcnow() < assignment.start_time:
        raise HTTPException(status_code=400, detail="Этот вариант ещё не открыт для прохождения")

    # 4. Проверяем дедлайн, если он задан
    if assignment.deadline and datetime.utcnow() > assignment.deadline:
        raise HTTPException(status_code=400, detail="Срок сдачи этого теста уже истек")

    # 5. Проверяем лимит попыток, если он задан
    if assignment.max_attempts is not None:
        attempts_made = (
            await session.execute(
                select(func.count())
                .select_from(TestAttempt)
                .where(
                    TestAttempt.assignment_id == assignment.id,
                    TestAttempt.student_id == current_user.id,
                )
            )
        ).scalar_one()
        if attempts_made >= assignment.max_attempts:
            raise HTTPException(
                status_code=400,
                detail=f"Исчерпан лимит попыток ({assignment.max_attempts})",
            )

    # 4. Получаем задачи варианта (TestTemplateTask) вместе с самими задачами (Task), отсортированные по порядку
    tasks_stmt = (
        select(Task, TestTemplateTask.order)
        .options(selectinload(Task.files))  # Подгружаем файлы сразу, иначе lazy-load упадёт в async-контексте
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
            "files": [{"id": f.id, "name": f.name, "relative_url": f.relative_url} for f in task.files]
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
        select(Task.id, Task.key)
        .join(TestTemplateTask, TestTemplateTask.task_id == Task.id)
        .where(TestTemplateTask.test_template_id == attempt.test_template_id)
    )
    tasks_res = await session.execute(tasks_in_test_stmt)
    correct_answers_map = {row.id: row.key for row in tasks_res.all()}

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


# ------------------------------------------------------------------ история попыток


class AttemptSummary(BaseModel):
    attempt_id: uuid.UUID
    assignment_id: Optional[int]
    test_template_id: int
    is_finished: bool
    score: Optional[float] = None
    started_at: datetime
    finished_at: Optional[datetime] = None


@router.get("/", response_model=List[AttemptSummary])
async def list_my_attempts(
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """История попыток текущего пользователя (новые сверху)."""
    rows = (
        await session.execute(
            select(TestAttempt)
            .where(TestAttempt.student_id == current_user.id)
            .order_by(TestAttempt.started_at.desc())
        )
    ).scalars().all()

    return [
        AttemptSummary(
            attempt_id=a.id,
            assignment_id=a.assignment_id,
            test_template_id=a.test_template_id,
            is_finished=a.finished_at is not None,
            score=a.score,
            started_at=a.started_at,
            finished_at=a.finished_at,
        )
        for a in rows
    ]


class AttemptFile(BaseModel):
    id: uuid.UUID
    name: str
    relative_url: str

    class Config:
        from_attributes = True


class AttemptTaskDetail(BaseModel):
    task_id: uuid.UUID
    order: int
    number: int
    text: str
    key: Optional[str] = None
    user_answer: Optional[str] = None
    is_correct: Optional[bool] = None
    files: List[AttemptFile] = []


@router.get("/{attempt_id}")
async def get_attempt_details(
    attempt_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Подробный разбор попытки с правильными ответами.

    Ученик видит только свою и только после сдачи. Учитель/админ — любую.
    """
    attempt = (
        await session.execute(select(TestAttempt).where(TestAttempt.id == attempt_id))
    ).scalar_one_or_none()
    if not attempt:
        raise HTTPException(status_code=404, detail="Попытка не найдена")

    user_roles = [role.name for role in current_user.roles]
    is_staff = ("teacher" in user_roles) or ("admin" in user_roles)
    is_owner = attempt.student_id == current_user.id

    if not (is_owner or is_staff):
        raise HTTPException(status_code=403, detail="Это чужая попытка")

    if is_owner and not is_staff and attempt.finished_at is None:
        raise HTTPException(
            status_code=403,
            detail="Попытка ещё не завершена — правильные ответы будут доступны после сдачи",
        )

    # Учитываем настройку назначения «показывать ли ответы ученику».
    # Учитель/админ всегда видят правильные ответы.
    reveal_answers = True
    if is_owner and not is_staff and attempt.assignment_id is not None:
        assignment = (
            await session.execute(select(Assignment).where(Assignment.id == attempt.assignment_id))
        ).scalar_one_or_none()
        if assignment is not None and not assignment.show_answers:
            reveal_answers = False

    # Задачи варианта
    rows = (
        await session.execute(
            select(Task, TestTemplateTask.order)
            .options(selectinload(Task.files))
            .join(TestTemplateTask, TestTemplateTask.task_id == Task.id)
            .where(TestTemplateTask.test_template_id == attempt.test_template_id)
            .order_by(TestTemplateTask.order)
        )
    ).all()

    # Ответы ученика
    answer_rows = (
        await session.execute(select(StudentAnswer).where(StudentAnswer.attempt_id == attempt.id))
    ).scalars().all()
    answers_by_task = {a.task_id: a for a in answer_rows}

    tasks = []
    for task, order in rows:
        ans = answers_by_task.get(task.id)
        tasks.append(
            AttemptTaskDetail(
                task_id=task.id,
                order=order,
                number=task.number,
                text=task.text,
                key=task.key if reveal_answers else None,
                user_answer=ans.user_answer if ans else None,
                is_correct=(ans.is_correct if ans else None) if reveal_answers else None,
                files=[AttemptFile.model_validate(f) for f in task.files],
            )
        )

    correct_answers = sum(1 for a in answer_rows if a.is_correct)

    return {
        "attempt_id": attempt.id,
        "assignment_id": attempt.assignment_id,
        "test_template_id": attempt.test_template_id,
        "is_finished": attempt.finished_at is not None,
        "score": attempt.score,
        "correct_answers": correct_answers,
        "total_tasks": len(tasks),
        "answers_revealed": reveal_answers,
        "started_at": attempt.started_at,
        "finished_at": attempt.finished_at,
        "tasks": tasks,
    }