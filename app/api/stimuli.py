"""Общие условия заданий — Stimulus (ТЗ, раздел 7).

Стимул — это текст источника, схема, таблица или набор фрагментов, общий для
группы заданий (например, ист. 13–15). Учитель создаёт стимулы по своим
предметам; ученик видит стимул, если по варианту с этим заданием у него есть
попытка.
"""
import logging
import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from pydantic import BaseModel, Field

from app.api.access import has_subject, is_admin, teacher_subject_codes
from app.api.deps import get_current_user, require_role
from app.core.business_log import log_event
from app.core.database import get_db
from app.models.models import (
    Stimulus,
    StudentAnswer,
    Task,
    TestAttempt,
    TestTemplateTask,
    User,
)
from app.services.numbering import next_stimulus_kb_number

router = APIRouter(prefix="/api/v1/stimuli", tags=["Stimuli"])

ALLOWED_KINDS = ("text", "image", "scheme", "table", "fragments")


class StimulusCreate(BaseModel):
    subject: str = Field(..., description="Код предмета")
    kind: str = Field("text", description=f"Тип: {', '.join(ALLOWED_KINDS)}")
    title: Optional[str] = Field(None, max_length=255)
    # Подпись номерной группы («19–21»); пусто — выводится из состава.
    numbers: Optional[str] = Field(None, max_length=64)
    content: str = Field("", description="Markdown-содержимое условия")
    is_public: bool = False


class StimulusUpdate(BaseModel):
    kind: Optional[str] = None
    title: Optional[str] = Field(None, max_length=255)
    numbers: Optional[str] = Field(
        None, max_length=64, description="Подпись группы; пустая строка — вернуть авто-подпись"
    )
    content: Optional[str] = None
    is_public: Optional[bool] = None


class StimulusResponse(BaseModel):
    id: uuid.UUID
    subject: str
    kind: str
    title: Optional[str] = None
    numbers: Optional[str] = None
    # Порядковый номер группы в базе знаний («Группа №3»).
    kb_number: Optional[int] = None
    content: str
    is_public: bool
    author_id: Optional[uuid.UUID] = None

    class Config:
        from_attributes = True


def _check_kind(kind: str) -> None:
    if kind not in ALLOWED_KINDS:
        raise HTTPException(
            status_code=422,
            detail=f"Недопустимый тип условия: «{kind}». Разрешены: {', '.join(ALLOWED_KINDS)}",
        )


async def _load(session: AsyncSession, stimulus_id: uuid.UUID) -> Stimulus:
    stimulus = (
        await session.execute(select(Stimulus).where(Stimulus.id == stimulus_id))
    ).scalar_one_or_none()
    if not stimulus:
        raise HTTPException(status_code=404, detail="Общее условие не найдено")
    return stimulus


@router.post("", response_model=StimulusResponse, status_code=status.HTTP_201_CREATED)
@router.post("/", response_model=StimulusResponse, status_code=status.HTTP_201_CREATED, include_in_schema=False)
async def create_stimulus(
    payload: StimulusCreate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Создание общего условия по предмету учителя (ТЗ, раздел 7)."""
    _check_kind(payload.kind)
    if not await has_subject(session, current_user, payload.subject):
        raise HTTPException(status_code=403, detail="Нет доступа к предмету")

    stimulus = Stimulus(
        subject=payload.subject,
        kind=payload.kind,
        title=payload.title,
        numbers=(payload.numbers or "").strip() or None,
        kb_number=await next_stimulus_kb_number(session, payload.subject),
        content=payload.content,
        is_public=payload.is_public,
        author_id=current_user.id,
    )
    session.add(stimulus)
    await session.commit()
    await session.refresh(stimulus)

    log_event(
        "stimulus_created",
        "создано общее условие",
        username=current_user.username,
        stimulus_id=str(stimulus.id),
        subject=stimulus.subject,
        kind=stimulus.kind,
    )
    return stimulus


@router.get("", response_model=List[StimulusResponse])
@router.get("/", response_model=List[StimulusResponse], include_in_schema=False)
async def list_stimuli(
    subject: Optional[str] = Query(None, description="Фильтр по предмету"),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Список стимулов: свои и общие — по предметам учителя."""
    if is_admin(current_user):
        stmt = select(Stimulus)
    else:
        codes = await teacher_subject_codes(session, current_user)
        if not codes:
            return []
        stmt = select(Stimulus).where(
            Stimulus.subject.in_(codes),
            or_(Stimulus.is_public.is_(True), Stimulus.author_id == current_user.id),
        )
    if subject:
        stmt = stmt.where(Stimulus.subject == subject)
    stimuli = (await session.execute(stmt.order_by(Stimulus.created_at.desc()))).scalars().all()
    return list(stimuli)


async def _can_read(session: AsyncSession, user: User, stimulus: Stimulus) -> bool:
    if is_admin(user) or stimulus.author_id == user.id:
        return True
    roles = {role.name for role in user.roles}
    if "teacher" in roles:
        # Публичное условие доступно учителям того же предмета; чужой предмет
        # (даже публичный) — недоступен: изоляция по предмету (ТЗ, раздел 4).
        if not await has_subject(session, user, stimulus.subject):
            return False
        return bool(stimulus.is_public)
    if "student" in roles:
        found = await session.scalar(
            select(TestAttempt.id)
            .join(TestTemplateTask, TestTemplateTask.test_template_id == TestAttempt.test_template_id)
            .join(Task, Task.id == TestTemplateTask.task_id)
            .where(
                TestAttempt.student_id == user.id,
                Task.stimulus_id == stimulus.id,
            )
            .limit(1)
        )
        return found is not None
    return False


@router.get("/{stimulus_id}", response_model=StimulusResponse)
async def get_stimulus(
    stimulus_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Чтение общего условия с проверкой доступа."""
    stimulus = await _load(session, stimulus_id)
    if not await _can_read(session, current_user, stimulus):
        raise HTTPException(status_code=404, detail="Общее условие не найдено")
    return stimulus


@router.patch("/{stimulus_id}", response_model=StimulusResponse)
async def update_stimulus(
    stimulus_id: uuid.UUID,
    payload: StimulusUpdate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Правка общего условия (автор или администратор)."""
    stimulus = await _load(session, stimulus_id)
    if not is_admin(current_user) and stimulus.author_id != current_user.id:
        raise HTTPException(status_code=403, detail="Изменять может только автор или администратор")

    if payload.kind is not None:
        _check_kind(payload.kind)
        stimulus.kind = payload.kind
    if payload.title is not None:
        stimulus.title = payload.title
    if payload.content is not None:
        stimulus.content = payload.content
    if payload.is_public is not None:
        stimulus.is_public = payload.is_public
    if payload.numbers is not None:
        # Пустая строка сбрасывает подпись в режим авто (вывод из состава).
        stimulus.numbers = payload.numbers.strip() or None

    await session.commit()
    await session.refresh(stimulus)
    return stimulus


@router.delete("/{stimulus_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_stimulus(
    stimulus_id: uuid.UUID,
    with_tasks: bool = Query(
        False,
        description="Удалить вместе с заданиями группы (номерами), а не только отвязать их",
    ),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Удаление общего условия (автор или администратор).

    По умолчанию задания, ссылающиеся на стимул, остаются: ``tasks.stimulus_id``
    станет NULL (``ondelete=SET NULL``). При ``with_tasks=true`` вместе с группой
    удаляются и её задания (номера). Если по кому-то из них уже отвечали ученики —
    удаление отклоняется (409), чтобы не потерять историю. Чужие задания
    (созданные другим учителем) не удаляются, а только отвязываются от группы.
    """
    stimulus = await _load(session, stimulus_id)
    if not is_admin(current_user) and stimulus.author_id != current_user.id:
        raise HTTPException(status_code=403, detail="Удалять может только автор или администратор")

    removed_tasks = 0
    if with_tasks:
        tasks = (
            await session.execute(select(Task).where(Task.stimulus_id == stimulus.id))
        ).scalars().all()
        if not is_admin(current_user):
            # Учитель удаляет только свои задания: чужие просто отвязываются.
            tasks = [task for task in tasks if task.author_id == current_user.id]
        if tasks:
            task_ids = [task.id for task in tasks]
            answers = (
                await session.execute(
                    select(func.count())
                    .select_from(StudentAnswer)
                    .where(StudentAnswer.task_id.in_(task_ids))
                )
            ).scalar_one()
            if answers:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        f"По заданиям группы уже есть ответы учеников ({answers}). "
                        "Удаление стёрло бы их результаты — сначала удалите связанные варианты."
                    ),
                )
            # Задания удаляем по одному через ORM: срабатывают каскады на связи с
            # вариантами, файлы и рубрики (ondelete=CASCADE на FK).
            for task in tasks:
                await session.delete(task)
            removed_tasks = len(tasks)

    log_event(
        "stimulus_deleted",
        "удалено общее условие",
        username=current_user.username,
        stimulus_id=str(stimulus.id),
        subject=stimulus.subject,
        with_tasks=with_tasks,
        removed_tasks=removed_tasks,
    )
    await session.delete(stimulus)
    await session.commit()
    return None
