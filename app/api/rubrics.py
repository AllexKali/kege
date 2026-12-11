"""Рубрики заданий Части 2 (ТЗ, разделы 9.2, 14).

``GET /api/v1/tasks/{task_id}/rubric`` — прочитать рубрику задания;
``PUT /api/v1/tasks/{task_id}/rubric`` — создать/обновить её целиком.

Рубрика доступна только для заданий с развёрнутым ответом (``extended``);
доступ проверяется ``can_edit_task`` (автор варианта и его предмет; задания
ФИПИ дополнительно доступны учителю предмета, чтобы завести рубрику).
Сумма баллов критериев должна совпадать с ``max_score`` задания.
"""
import logging
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from app.api.access import can_edit_task
from app.api.deps import require_role
from app.core.business_log import log_event
from app.core.database import get_db
from app.models.models import Rubric, RubricCriterion, Task, User
from app.schemas.rubric import (
    RubricIn,
    RubricResponse,
    rubric_total_points,
    validate_rubric,
)

router = APIRouter(prefix="/api/v1/tasks", tags=["Rubrics"])


async def _load_task(session: AsyncSession, task_id: uuid.UUID) -> Task:
    task = (
        await session.execute(select(Task).where(Task.id == task_id))
    ).scalar_one_or_none()
    if task is None:
        raise HTTPException(status_code=404, detail="Задача не найдена")
    return task


def _ensure_extended(task: Task) -> None:
    if task.answer_type != "extended":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Рубрика доступна только для заданий с развёрнутым ответом (extended)",
        )


def _criterion_view(criterion: RubricCriterion) -> dict:
    return {
        "id": str(criterion.id),
        "code": criterion.code,
        "title": criterion.title,
        "max_points": criterion.max_points,
        "mode": criterion.mode,
        "elements": criterion.elements or [],
        "scale": criterion.scale or {},
        "cancel_on_wrong": criterion.cancel_on_wrong,
        "penalty": criterion.penalty,
        "notes": criterion.notes,
    }


def _rubric_response(rubric: Optional[Rubric], task: Task) -> RubricResponse:
    if rubric is None:
        return RubricResponse(
            task_id=str(task.id),
            subject=task.subject,
            max_score=task.max_score,
            exists=False,
            criteria=[],
        )
    return RubricResponse(
        task_id=str(task.id),
        subject=rubric.subject,
        max_score=task.max_score,
        exists=True,
        reference_answer=rubric.reference_answer,
        guidance=rubric.guidance,
        typical_reasons=rubric.typical_reasons or [],
        criteria=[_criterion_view(criterion) for criterion in rubric.criteria],
    )


async def _load_rubric(session: AsyncSession, task_id: uuid.UUID) -> Optional[Rubric]:
    return (
        await session.execute(
            select(Rubric)
            .options(selectinload(Rubric.criteria))
            .where(Rubric.task_id == task_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


@router.get("/{task_id}/rubric", response_model=RubricResponse)
async def get_rubric(
    task_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Рубрика задания (пустая структура, если ещё не заведена)."""
    task = await _load_task(session, task_id)
    _ensure_extended(task)
    if not await can_edit_task(session, current_user, task):
        raise HTTPException(status_code=403, detail="Нет доступа к заданию")

    rubric = await _load_rubric(session, task_id)
    return _rubric_response(rubric, task)


@router.put("/{task_id}/rubric", response_model=RubricResponse)
async def save_rubric(
    task_id: uuid.UUID,
    data: RubricIn,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Создать или заменить рубрику задания (критерии сохраняются целиком)."""
    task = await _load_task(session, task_id)
    _ensure_extended(task)
    if not await can_edit_task(session, current_user, task):
        raise HTTPException(status_code=403, detail="Нет доступа к заданию")

    errors = validate_rubric(data, task.max_score)
    if errors:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="; ".join(errors),
        )

    total = rubric_total_points(data.criteria)

    rubric = await _load_rubric(session, task_id)
    if rubric is None:
        rubric = Rubric(task_id=task.id, subject=task.subject, author_id=current_user.id)
        session.add(rubric)
        await session.flush()
    else:
        # Полная замена критериев: редактор присылает рубрику целиком.
        await session.execute(
            delete(RubricCriterion).where(RubricCriterion.rubric_id == rubric.id)
        )
        await session.flush()

    rubric.subject = task.subject
    rubric.reference_answer = data.reference_answer
    rubric.guidance = data.guidance
    rubric.typical_reasons = data.typical_reasons or None
    if rubric.author_id is None:
        rubric.author_id = current_user.id

    for position, criterion in enumerate(data.criteria, start=1):
        session.add(
            RubricCriterion(
                rubric_id=rubric.id,
                order=position,
                code=criterion.code,
                title=criterion.title,
                max_points=criterion.max_points,
                mode=criterion.mode,
                elements=[element.model_dump() for element in criterion.elements] or None,
                scale=criterion.scale or None,
                cancel_on_wrong=criterion.cancel_on_wrong,
                penalty=criterion.penalty,
                notes=criterion.notes,
            )
        )

    # Удобство: если у задания не задан максимум, берём его из рубрики.
    if task.max_score is None:
        task.max_score = total

    await session.commit()
    rubric = await _load_rubric(session, task_id)

    log_event(
        "rubric_saved",
        "рубрика задания сохранена",
        level=logging.INFO,
        task_id=str(task.id),
        subject=task.subject,
        exam_number=task.exam_number,
        criteria_count=len(data.criteria),
        total_points=total,
        user_id=str(current_user.id),
    )

    return _rubric_response(rubric, task)
