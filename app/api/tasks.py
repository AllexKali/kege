from typing import List, Optional
import uuid
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import delete, func
from sqlalchemy.orm import selectinload
from pydantic import BaseModel, Field

from app.core.database import get_db
from app.api.deps import require_role
from app.models.models import (
    Assignment,
    Task,
    TestAttempt,
    TestTemplate,
    TestTemplateTask,
    User,
)
from app.services.kege_importer import import_kim_to_db, KEGEImportError

router = APIRouter(prefix="/api/v1/tasks", tags=["Tasks / Import"])


# --- Pydantic схемы ---
class ImportVariantResponse(BaseModel):
    test_template_id: int
    external_kim: Optional[int]
    title: str
    tasks_count: int
    already_existed: bool = Field(
        ...,
        description="True, если этот вариант уже был импортирован ранее и повторно не создавался",
    )


class VariantResponse(BaseModel):
    id: int
    external_kim: Optional[int]
    title: str
    is_public: bool
    author_id: Optional[uuid.UUID]
    tasks_count: int
    created_at: Optional[object] = None

    class Config:
        from_attributes = True


# --- Эндпоинты ---

async def _count_tasks(session: AsyncSession, template_id: int) -> int:
    stmt = select(func.count()).select_from(TestTemplateTask).where(
        TestTemplateTask.test_template_id == template_id
    )
    res = await session.execute(stmt)
    return int(res.scalar_one())


@router.post(
    "/import/{kim_number}",
    response_model=ImportVariantResponse,
    status_code=status.HTTP_201_CREATED,
)
async def import_variant(
    kim_number: int,
    refresh: bool = Query(
        False,
        description="Пересинхронизировать уже импортированный вариант с kompege.ru (обновить условия и ответы)",
    ),
    title: Optional[str] = Query(
        None,
        max_length=255,
        description="Своё название варианта; если не задано — берётся описание с kompege.ru",
    ),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),  # Импортировать могут только учителя/админы
):
    """
    Импорт варианта (КИМ) с сайта kompege.ru по его номеру.

    Учитель вводит номер варианта — сервис скачивает весь вариант целиком
    (все задания с сохранением порядка 1..27), сохраняет задачи и файлы в БД
    и создаёт шаблон теста (TestTemplate), который затем можно назначать группам.

    Название варианта можно задать вручную (`?title=...`) либо оставить пустым —
    тогда берётся название с kompege.ru (поле `description`).

    `?refresh=true` заставляет заново скачать и обновить уже импортированный
    вариант (полезно, если условия/ответы на kompege.ru изменились).
    """
    if kim_number <= 0:
        raise HTTPException(status_code=400, detail="Номер варианта должен быть положительным числом")

    # Проверяем, был ли вариант импортирован ранее (для корректного флага already_existed)
    existing_stmt = select(TestTemplate).where(TestTemplate.external_kim == kim_number)
    existing_res = await session.execute(existing_stmt)
    existing_template = existing_res.scalars().first()

    try:
        template = await import_kim_to_db(
            kim_number, session, author_id=current_user.id, force_refresh=refresh, title=title
        )
    except KEGEImportError as e:
        # Ошибки внешнего сервиса / некорректного номера варианта
        raise HTTPException(status_code=502, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Ошибка при импорте варианта: {str(e)}")

    tasks_count = await _count_tasks(session, template.id)

    return ImportVariantResponse(
        test_template_id=template.id,
        external_kim=template.external_kim,
        title=template.title,
        tasks_count=tasks_count,
        already_existed=existing_template is not None,
    )


@router.get("/variants", response_model=List[VariantResponse])
async def list_variants(
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Список всех импортированных вариантов (шаблонов тестов) с числом заданий."""
    stmt = select(TestTemplate).order_by(TestTemplate.created_at.desc())
    res = await session.execute(stmt)
    templates = res.scalars().all()

    result = []
    for t in templates:
        result.append(
            VariantResponse(
                id=t.id,
                external_kim=t.external_kim,
                title=t.title,
                is_public=t.is_public,
                author_id=t.author_id,
                tasks_count=await _count_tasks(session, t.id),
                created_at=t.created_at,
            )
        )
    return result


# ------------------------------------------------------- предпросмотр и удаление варианта


class TaskFilePreview(BaseModel):
    id: uuid.UUID
    name: str
    relative_url: str

    class Config:
        from_attributes = True


class TaskPreview(BaseModel):
    task_id: uuid.UUID
    order: int
    number: int
    text: str
    key: str
    comment: Optional[str] = None
    solve_text: Optional[str] = None
    is_hidden: bool = False
    files: List[TaskFilePreview] = []


class VariantDetailResponse(BaseModel):
    id: int
    external_kim: Optional[int]
    title: str
    is_public: bool
    author_id: Optional[uuid.UUID]
    tasks_count: int
    tasks: List[TaskPreview]


@router.get("/variants/{variant_id}", response_model=VariantDetailResponse)
async def get_variant_details(
    variant_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Полный предпросмотр варианта: все задачи с ответами, решениями и файлами."""
    template = (
        await session.execute(select(TestTemplate).where(TestTemplate.id == variant_id))
    ).scalar_one_or_none()
    if not template:
        raise HTTPException(status_code=404, detail="Вариант не найден")

    rows = (
        await session.execute(
            select(Task, TestTemplateTask.order)
            .options(selectinload(Task.files))
            .join(TestTemplateTask, TestTemplateTask.task_id == Task.id)
            .where(TestTemplateTask.test_template_id == variant_id)
            .order_by(TestTemplateTask.order)
        )
    ).all()

    tasks = [
        TaskPreview(
            task_id=task.id,
            order=order,
            number=task.number,
            text=task.text,
            key=task.key,
            comment=task.comment,
            solve_text=task.solve_text,
            is_hidden=task.is_hidden,
            files=[TaskFilePreview.model_validate(f) for f in task.files],
        )
        for task, order in rows
    ]

    return VariantDetailResponse(
        id=template.id,
        external_kim=template.external_kim,
        title=template.title,
        is_public=template.is_public,
        author_id=template.author_id,
        tasks_count=len(tasks),
        tasks=tasks,
    )


class VariantUpdate(BaseModel):
    title: str = Field(..., min_length=1, max_length=255, description="Новое название варианта")


@router.patch("/variants/{variant_id}", response_model=VariantResponse)
async def rename_variant(
    variant_id: int,
    payload: VariantUpdate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Переименование варианта. Менять может автор варианта или супер-администратор."""
    template = (
        await session.execute(select(TestTemplate).where(TestTemplate.id == variant_id))
    ).scalar_one_or_none()
    if not template:
        raise HTTPException(status_code=404, detail="Вариант не найден")

    is_admin = "admin" in [r.name for r in current_user.roles]
    if not is_admin and template.author_id != current_user.id:
        raise HTTPException(status_code=403, detail="Изменять чужие варианты может только супер-администратор")

    new_title = payload.title.strip()
    if not new_title:
        raise HTTPException(status_code=400, detail="Название не может быть пустым")

    template.title = new_title
    await session.commit()
    await session.refresh(template)

    return VariantResponse(
        id=template.id,
        external_kim=template.external_kim,
        title=template.title,
        is_public=template.is_public,
        author_id=template.author_id,
        tasks_count=await _count_tasks(session, template.id),
        created_at=template.created_at,
    )


@router.delete("/variants/{variant_id}")
async def delete_variant(
    variant_id: int,
    force: bool = Query(False, description="Удалить даже если по варианту есть попытки прохождения"),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """
    Удаление варианта.

    Удалять можно только свои варианты (или любые — супер-администратору).
    Если по варианту уже проходили тест (`?force=true` не указан) — возвращается 409,
    чтобы случайно не стереть историю учеников.
    """
    template = (
        await session.execute(select(TestTemplate).where(TestTemplate.id == variant_id))
    ).scalar_one_or_none()
    if not template:
        raise HTTPException(status_code=404, detail="Вариант не найден")

    is_admin = "admin" in [r.name for r in current_user.roles]
    if not is_admin and template.author_id != current_user.id:
        raise HTTPException(status_code=403, detail="Удалять чужие варианты может только супер-администратор")

    attempts_count = (
        await session.execute(
            select(func.count()).select_from(TestAttempt).where(TestAttempt.test_template_id == variant_id)
        )
    ).scalar_one()

    if attempts_count and attempts_count > 0 and not force:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"По варианту уже есть попытки ({attempts_count}). "
                "Повторите запрос с ?force=true, чтобы удалить вариант вместе с историей."
            ),
        )

    # Каскадно удалятся связи варианта, назначения и попытки (см. ondelete в моделях)
    await session.execute(delete(TestTemplate).where(TestTemplate.id == variant_id))
    await session.commit()

    return {
        "message": "Вариант удалён",
        "variant_id": variant_id,
        "deleted_attempts": attempts_count,
    }


# ------------------------------------------------------- редактирование задачи


class TaskUpdate(BaseModel):
    key: Optional[str] = Field(None, description="Правильный ответ")
    text: Optional[str] = Field(None, description="Условие задачи (HTML)")
    comment: Optional[str] = Field(None, description="Автор / источник")
    solve_text: Optional[str] = Field(None, description="Авторское решение")
    is_hidden: Optional[bool] = Field(None, description="Скрыть/показать задачу")


class TaskResponse(BaseModel):
    id: uuid.UUID
    external_task_id: int
    number: int
    text: str
    key: str
    comment: Optional[str] = None
    solve_text: Optional[str] = None
    is_hidden: bool = False

    class Config:
        from_attributes = True


@router.patch("/{task_id}", response_model=TaskResponse)
async def update_task(
    task_id: uuid.UUID,
    data: TaskUpdate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Правка задачи: ключ (правильный ответ), текст, комментарий, решение, скрытие."""
    task = (
        await session.execute(select(Task).where(Task.id == task_id))
    ).scalar_one_or_none()
    if not task:
        raise HTTPException(status_code=404, detail="Задача не найдена")

    if data.key is not None:
        task.key = data.key
    if data.text is not None:
        task.text = data.text
    if data.comment is not None:
        task.comment = data.comment
    if data.solve_text is not None:
        task.solve_text = data.solve_text
    if data.is_hidden is not None:
        task.is_hidden = data.is_hidden

    await session.commit()
    await session.refresh(task)
    return task
