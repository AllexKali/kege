import logging
from typing import Dict, List, Optional
import uuid
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import delete, func, or_, update
from sqlalchemy.orm import selectinload
from pydantic import BaseModel, Field

from app.core.business_log import log_event
from app.core.database import get_db
from app.api.deps import require_role
from app.api.access import (
    can_edit_task,
    can_manage_stimulus,
    can_manage_task,
    has_subject,
    teacher_subject_codes,
)
from app.core.grading import task_max_points
from app.schemas.answer_spec import validate_task_config
from app.services.submission_config import (
    clean_submission_config,
    validate_submission_config,
)
from app.subjects import get_profile
from app.models.models import (
    Assignment,
    Stimulus,
    Task,
    TaskFile,
    TestAttempt,
    TestTemplate,
    TestTemplateTask,
    User,
)
from app.services.fipi_importer import task_is_ready
from app.services.kege_importer import import_kim_to_db, KEGEImportError
from app.services.media_service import (
    MediaValidationError,
    delete_media_file,
    store_media,
)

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
    author_username: Optional[str] = None
    tasks_count: int
    created_at: Optional[object] = None
    subject: str = "informatics"
    kind: str = "exam"
    year: Optional[int] = None
    source: str = "kompege"
    # Настройки дополнительных каналов сдачи по умолчанию для заданий варианта.
    submission_config: Optional[dict] = None
    # Опубликован ли вариант (черновик назначать нельзя).
    is_published: bool = False

    class Config:
        from_attributes = True


# --- Эндпоинты ---

def _is_admin(user: User) -> bool:
    """Является ли пользователь супер-администратором."""
    return any(role.name == "admin" for role in user.roles)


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
    is_public: bool = Query(
        False,
        description="Сделать вариант общим (виден всем учителям). По умолчанию — личный (только автор)",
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

    # Предметная изоляция: импорт с kompege.ru всегда даёт информатику, поэтому
    # учителю нужен доступ именно к этому предмету (администратору — всегда).
    if not await has_subject(session, current_user, "informatics"):
        codes = await teacher_subject_codes(session, current_user)
        if not codes:
            raise HTTPException(
                status_code=403,
                detail="Нет доступных предметов. Обратитесь к администратору",
            )
        raise HTTPException(status_code=403, detail="Нет доступа к предмету «Информатика»")

    # Проверяем, был ли вариант импортирован ранее (для корректного флага already_existed)
    existing_stmt = select(TestTemplate).where(TestTemplate.external_kim == kim_number)
    existing_res = await session.execute(existing_stmt)
    existing_template = existing_res.scalars().first()

    try:
        template = await import_kim_to_db(
            kim_number,
            session,
            author_id=current_user.id,
            force_refresh=refresh,
            title=title,
            is_public=is_public,
        )
    except KEGEImportError as e:
        # Ошибки внешнего сервиса / некорректного номера варианта
        log_event(
            "kim_import_failed",
            "импорт КИМ не удался",
            level=logging.WARNING,
            kim_number=kim_number,
            user_id=str(current_user.id),
            reason=str(e),
        )
        raise HTTPException(status_code=502, detail=str(e))
    except Exception as e:
        log_event(
            "kim_import_failed",
            "импорт КИМ завершился ошибкой",
            level=logging.ERROR,
            kim_number=kim_number,
            user_id=str(current_user.id),
            reason=str(e),
        )
        raise HTTPException(status_code=500, detail=f"Ошибка при импорте варианта: {str(e)}")

    tasks_count = await _count_tasks(session, template.id)

    log_event(
        "kim_imported",
        "КИМ импортирован",
        kim_number=kim_number,
        template_id=template.id,
        tasks_count=tasks_count,
        already_existed=existing_template is not None,
        refreshed=refresh,
        is_public=is_public,
        user_id=str(current_user.id),
    )

    return ImportVariantResponse(
        test_template_id=template.id,
        external_kim=template.external_kim,
        title=template.title,
        tasks_count=tasks_count,
        already_existed=existing_template is not None,
    )


@router.get("/variants", response_model=List[VariantResponse])
async def list_variants(
    scope: Optional[str] = Query(
        None,
        pattern="^(shared|personal)$",
        description="shared — только общие, personal — только личные; без параметра — все доступные",
    ),
    subject: Optional[str] = Query(
        None, description="Фильтр по коду предмета (например, history)"
    ),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """
    Список доступных вариантов (шаблонов тестов) с числом заданий.

    Учитель видит общие варианты (`is_public`) и свои личные — только по своим
    предметам; супер-администратор — все. Общий вариант по чужому предмету
    учителю не показывается (ТЗ, раздел 4.4).
    `?scope=shared` — только общие, `?scope=personal` — только личные (не общие).
    `?subject=history` — только выбранный предмет.
    """
    conditions = []
    if not _is_admin(current_user):
        codes = await teacher_subject_codes(session, current_user)
        if not codes:
            return []
        conditions.append(
            or_(TestTemplate.is_public.is_(True), TestTemplate.author_id == current_user.id)
        )
        conditions.append(TestTemplate.subject.in_(codes))
    if scope == "shared":
        conditions.append(TestTemplate.is_public.is_(True))
    elif scope == "personal":
        conditions.append(TestTemplate.is_public.is_(False))
    if subject:
        conditions.append(TestTemplate.subject == subject)

    stmt = select(TestTemplate)
    if conditions:
        stmt = stmt.where(*conditions)
    stmt = stmt.order_by(TestTemplate.created_at.desc())
    templates = (await session.execute(stmt)).scalars().all()

    # Имена авторов — чтобы в таблице было видно, чей вариант.
    author_ids = {t.author_id for t in templates if t.author_id is not None}
    author_names: Dict[uuid.UUID, str] = {}
    if author_ids:
        rows = await session.execute(
            select(User.id, User.username).where(User.id.in_(author_ids))
        )
        author_names = {uid: username for uid, username in rows.all()}

    result = []
    for t in templates:
        result.append(
            VariantResponse(
                id=t.id,
                external_kim=t.external_kim,
                title=t.title,
                is_public=t.is_public,
                author_id=t.author_id,
                author_username=author_names.get(t.author_id) if t.author_id else None,
                tasks_count=await _count_tasks(session, t.id),
                created_at=t.created_at,
                subject=t.subject,
                kind=t.kind,
                year=t.year,
                source=t.source,
                submission_config=t.submission_config,
                is_published=t.is_published,
            )
        )
    return result


# ------------------------------------------------------- предпросмотр и удаление варианта


class TaskFilePreview(BaseModel):
    id: uuid.UUID
    name: str
    relative_url: str
    media_asset_id: Optional[uuid.UUID] = None

    class Config:
        from_attributes = True


@router.post(
    "/{task_id}/files",
    response_model=TaskFilePreview,
    status_code=status.HTTP_201_CREATED,
)
async def upload_task_attachment(
    task_id: uuid.UUID,
    file: UploadFile = File(..., description="Файл задания: документ, архив, изображение или PDF"),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Прикрепляет загруженный файл к заданию.

    В отличие от файлов kompege (``task_files.relative_url``), содержимое
    хранится в собственном медиахранилище. Файл доступен по той же ссылке
    ``/api/v1/files/{id}``, что и остальные файлы задания, поэтому его видят
    ученики в предпросмотре и в ZIP-архиве варианта.
    """
    task = (
        await session.execute(select(Task).where(Task.id == task_id))
    ).scalar_one_or_none()
    if not task:
        raise HTTPException(status_code=404, detail="Задание не найдено")
    if not await can_manage_task(session, current_user, task):
        raise HTTPException(status_code=403, detail="Нет доступа к заданию")

    data = await file.read()
    try:
        asset = await store_media(
            filename=file.filename or "file",
            content_type=file.content_type or "application/octet-stream",
            data=data,
            subject=task.subject,
            author_id=current_user.id,
        )
    except MediaValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    try:
        session.add(asset)
        await session.flush()
        task_file = TaskFile(
            task_id=task.id,
            name=asset.filename,
            relative_url=f"/api/v1/media/{asset.id}",
            media_asset_id=asset.id,
        )
        session.add(task_file)
        await session.commit()
        await session.refresh(task_file)
    except Exception:
        # Сначала убираем файл, пока объект asset ещё не «протух» после rollback.
        try:
            await delete_media_file(asset)
        finally:
            await session.rollback()
        raise

    log_event(
        "task_attachment_uploaded",
        "к заданию прикреплён файл",
        username=current_user.username,
        task_id=str(task.id),
        file_id=str(task_file.id),
        file_name=task_file.name,
        size=asset.size,
    )
    return TaskFilePreview.model_validate(task_file)


@router.delete("/{task_id}/files/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_task_attachment(
    task_id: uuid.UUID,
    file_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Удаляет файл задания (внешний или загруженный)."""
    task = (
        await session.execute(select(Task).where(Task.id == task_id))
    ).scalar_one_or_none()
    if not task:
        raise HTTPException(status_code=404, detail="Задание не найдено")
    if not await can_manage_task(session, current_user, task):
        raise HTTPException(status_code=403, detail="Нет доступа к заданию")

    task_file = (
        await session.execute(
            select(TaskFile).where(TaskFile.id == file_id, TaskFile.task_id == task.id)
        )
    ).scalar_one_or_none()
    if not task_file:
        raise HTTPException(status_code=404, detail="Файл не найден")

    asset = task_file.media_asset
    await session.delete(task_file)
    if asset is not None:
        # Запись media_asset удалится каскадом вместе с TaskFile; с диска
        # файл убираем явно.
        await delete_media_file(asset)
    await session.commit()

    log_event(
        "task_attachment_deleted",
        "файл задания удалён",
        username=current_user.username,
        task_id=str(task.id),
        file_id=str(file_id),
    )
    return None


class TaskPreview(BaseModel):
    task_id: uuid.UUID
    order: int
    number: int
    exam_number: Optional[int] = None
    text: str
    key: str
    comment: Optional[str] = None
    solve_text: Optional[str] = None
    is_hidden: bool = False
    # Черновик (не заполнен ответ) нельзя включить в опубликованный вариант.
    is_published: bool = False
    external_guid: Optional[str] = None
    part: int = 1
    max_score: Optional[float] = None
    answer_type: str = "text"
    answer_spec: Optional[dict] = None
    scoring_config: Optional[dict] = None
    submission_config: Optional[dict] = None
    stimulus_id: Optional[uuid.UUID] = None
    # Автор задания: править задание может только он (или администратор).
    author_id: Optional[uuid.UUID] = None
    files: List[TaskFilePreview] = []


class VariantDetailResponse(BaseModel):
    id: int
    external_kim: Optional[int]
    title: str
    is_public: bool
    author_id: Optional[uuid.UUID]
    author_username: Optional[str] = None
    tasks_count: int
    subject: str = "informatics"
    kind: str = "exam"
    year: Optional[int] = None
    source: str = "kompege"
    submission_config: Optional[dict] = None
    # Опубликован ли вариант (черновик назначать нельзя).
    is_published: bool = False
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

    # Личный вариант другого учителя недоступен (администратор видит всё).
    if not _is_admin(current_user) and not template.is_public and template.author_id != current_user.id:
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
            exam_number=task.exam_number,
            text=task.text,
            key=task.key,
            comment=task.comment,
            solve_text=task.solve_text,
            is_hidden=task.is_hidden,
            is_published=task.is_published,
            external_guid=task.external_guid,
            part=task.part,
            max_score=task.max_score,
            answer_type=task.answer_type,
            answer_spec=task.answer_spec,
            scoring_config=task.scoring_config,
            submission_config=task.submission_config,
            stimulus_id=task.stimulus_id,
            author_id=task.author_id,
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
        author_username=(
            await session.execute(select(User.username).where(User.id == template.author_id))
        ).scalar_one_or_none() if template.author_id else None,
        tasks_count=len(tasks),
        subject=template.subject,
        kind=template.kind,
        year=template.year,
        source=template.source,
        submission_config=template.submission_config,
        is_published=template.is_published,
        tasks=tasks,
    )


class VariantUpdate(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=255, description="Новое название варианта")
    is_public: Optional[bool] = Field(
        None, description="Общий доступ: True — виден всем учителям, False — только автору"
    )
    subject: Optional[str] = Field(
        None, description="Предмет варианта. Менять нельзя: PATCH с другим значением возвращает 422"
    )
    submission_config: Optional[dict] = Field(
        None,
        description=(
            "Настройки дополнительных каналов сдачи по умолчанию. "
            "null или {} очищают настройки; задания без своего конфига наследуют их."
        ),
    )


@router.patch("/variants/{variant_id}", response_model=VariantResponse)
async def update_variant(
    variant_id: int,
    payload: VariantUpdate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Переименование и/или смена доступа варианта. Менять может автор или супер-администратор.

    Предмет варианта неизменяем: попытка передать другое значение даёт 422
    (ТЗ, раздел 4.2). То же значение допускается (идемпотентный no-op).
    """
    template = (
        await session.execute(select(TestTemplate).where(TestTemplate.id == variant_id))
    ).scalar_one_or_none()
    if not template:
        raise HTTPException(status_code=404, detail="Вариант не найден")

    if not _is_admin(current_user) and template.author_id != current_user.id:
        raise HTTPException(status_code=403, detail="Изменять чужие варианты может только супер-администратор")

    if payload.subject is not None and payload.subject != template.subject:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Предмет варианта нельзя изменить",
        )

    has_submission_update = "submission_config" in payload.model_fields_set
    if (
        payload.title is None
        and payload.is_public is None
        and payload.subject is None
        and not has_submission_update
    ):
        raise HTTPException(
            status_code=400,
            detail="Укажите название, доступ или настройки дополнительных каналов",
        )

    if has_submission_update:
        errors = validate_submission_config(payload.submission_config)
        if errors:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="; ".join(errors),
            )
        template.submission_config = clean_submission_config(
            payload.submission_config
        )

    if payload.title is not None:
        new_title = payload.title.strip()
        if not new_title:
            raise HTTPException(status_code=400, detail="Название не может быть пустым")
        template.title = new_title

    if payload.is_public is not None:
        template.is_public = payload.is_public

    await session.commit()
    await session.refresh(template)

    return VariantResponse(
        id=template.id,
        external_kim=template.external_kim,
        title=template.title,
        is_public=template.is_public,
        author_id=template.author_id,
        author_username=(
            await session.execute(select(User.username).where(User.id == template.author_id))
        ).scalar_one_or_none() if template.author_id else None,
        tasks_count=await _count_tasks(session, template.id),
        created_at=template.created_at,
        subject=template.subject,
        kind=template.kind,
        year=template.year,
        source=template.source,
        submission_config=template.submission_config,
        is_published=template.is_published,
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
    # Предметные поля (конструктор заданий, ТЗ раздел 8).
    exam_number: Optional[int] = Field(None, ge=1, description="Номер задания профиля")
    part: Optional[int] = Field(None, ge=1, le=2, description="Часть экзамена (1 — краткий, 2 — развёрнутый)")
    max_score: Optional[float] = Field(None, gt=0, description="Максимум первичных баллов")
    answer_type: Optional[str] = Field(None, description="Тип ответа из реестра виджетов")
    answer_spec: Optional[dict] = Field(None, description="Разметка ответа (JSON)")
    scoring_config: Optional[dict] = Field(None, description="Правила проверки (JSON)")
    submission_config: Optional[dict] = Field(
        None, description="Дополнительные каналы сдачи: файлы, код, комментарий (JSON)"
    )
    stimulus_id: Optional[uuid.UUID] = Field(None, description="Общее условие (Stimulus)")
    is_published: Optional[bool] = Field(
        None, description="Опубликовать задание (нужен заполненный ответ для автопроверки)"
    )


class TaskResponse(BaseModel):
    id: uuid.UUID
    external_task_id: Optional[int] = None
    external_guid: Optional[str] = None
    number: int
    # Порядковый номер задания в базе знаний («№17»).
    kb_number: Optional[int] = None
    text: str
    key: str
    comment: Optional[str] = None
    solve_text: Optional[str] = None
    is_hidden: bool = False
    is_published: bool = False
    subject: str = "informatics"
    exam_number: Optional[int] = None
    part: int = 1
    max_score: Optional[float] = None
    answer_type: str = "text"
    answer_spec: Optional[dict] = None
    scoring_config: Optional[dict] = None
    submission_config: Optional[dict] = None
    stimulus_id: Optional[uuid.UUID] = None

    class Config:
        from_attributes = True


def _task_validation_errors(task: Task, data: TaskUpdate) -> list[str]:
    """Проверяет структурные поля задачи по профилю её предмета.

    Вызывается только при изменении «структурных» полей: тип ответа, номер,
    часть, баллы, разметка и правила проверки. Правка ключа/текста сохраняет
    прежнее поведение и профиль не навязывает.
    """
    profile = get_profile(task.subject)
    submission_errors = validate_submission_config(data.submission_config)
    if task.is_free_response:
        answer_type = data.answer_type if data.answer_type is not None else task.answer_type
        answer_spec = data.answer_spec if data.answer_spec is not None else task.answer_spec
        scoring_config = data.scoring_config if data.scoring_config is not None else task.scoring_config
        key = data.key if data.key is not None else task.key
        errors = validate_task_config(
            answer_type=answer_type,
            answer_spec=answer_spec,
            scoring_config=scoring_config,
            key=key,
        )
        if data.max_score is not None and data.max_score <= 0:
            errors.append("Максимум баллов должен быть больше нуля")
        return submission_errors + errors
    if profile is None:
        return submission_errors

    exam_number = data.exam_number if data.exam_number is not None else task.exam_number
    # При смене номера задания профиль может требовать другую часть и максимум
    # баллов. Если клиент их не прислал, берём значения из профиля, иначе
    # правка номера упиралась бы в старые часть/баллы.
    new_spec = profile.task_spec(data.exam_number) if data.exam_number is not None else None
    if data.part is not None:
        part = data.part
    elif new_spec is not None:
        part = new_spec.part
    else:
        part = task.part
    if data.max_score is not None:
        max_score = data.max_score
    elif new_spec is not None and new_spec.max_score is not None:
        max_score = new_spec.max_score
    else:
        max_score = task.max_score
    answer_type = data.answer_type if data.answer_type is not None else task.answer_type
    answer_spec = data.answer_spec if data.answer_spec is not None else task.answer_spec
    scoring_config = data.scoring_config if data.scoring_config is not None else task.scoring_config
    key = data.key if data.key is not None else task.key

    errors = profile.validate_task(
        exam_number=exam_number,
        part=part,
        max_score=max_score,
        answer_type=answer_type,
        kind="exam",
    )
    errors += validate_task_config(
        answer_type=answer_type,
        answer_spec=answer_spec,
        scoring_config=scoring_config,
        key=key,
    )
    return submission_errors + errors


async def _ensure_stimulus_owned(
    session: AsyncSession, current_user: User, stimulus_id: uuid.UUID
) -> None:
    """Запрещает привязку задания к чужой группе (ТЗ, раздел 8).

    Состав группы — часть её содержимого: добавить задание в чужую группу
    (в том числе общедоступную) может только её автор или администратор.
    """
    stimulus = (
        await session.execute(select(Stimulus).where(Stimulus.id == stimulus_id))
    ).scalar_one_or_none()
    if not stimulus:
        raise HTTPException(status_code=404, detail="Общее условие не найдено")
    if not can_manage_stimulus(current_user, stimulus):
        raise HTTPException(
            status_code=403,
            detail="Привязать задание к чужой группе может только её автор",
        )


@router.patch("/{task_id}", response_model=TaskResponse)
async def update_task(
    task_id: uuid.UUID,
    data: TaskUpdate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Правка задачи: ключ, текст, решение, скрытие и предметные поля (конструктор)."""
    task = (
        await session.execute(select(Task).where(Task.id == task_id))
    ).scalar_one_or_none()
    if not task:
        raise HTTPException(status_code=404, detail="Задача не найдена")

    if not await can_edit_task(session, current_user, task):
        raise HTTPException(status_code=403, detail="Нет доступа к заданию")

    structural = any(
        value is not None
        for value in (
            data.exam_number,
            data.part,
            data.max_score,
            data.answer_type,
            data.answer_spec,
            data.scoring_config,
            data.submission_config,
        )
    )
    if structural:
        errors = _task_validation_errors(task, data)
        if errors:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="; ".join(errors),
            )

    if data.key is not None:
        task.key = data.key
        # Для информатики максимум баллов зависит от ключа (задания 26/27 с
        # ответом из двух частей весят 2 балла). Если у задания нет собственной
        # стратегии проверки — пересчитываем максимум вслед за ключом.
        if task.subject == "informatics" and task.scoring_config is None:
            task.max_score = task_max_points(task.number, task.key)
    if data.text is not None:
        task.text = data.text
    if data.comment is not None:
        task.comment = data.comment
    if data.solve_text is not None:
        task.solve_text = data.solve_text
    if data.is_hidden is not None:
        task.is_hidden = data.is_hidden
    if data.exam_number is not None:
        task.exam_number = data.exam_number
        # number — номер задания ЕГЭ (KIM), по нему считается максимум баллов
        # и легаси-проверка информатики. Держим его синхронным с exam_number.
        task.number = data.exam_number
        spec = get_profile(task.subject) if not task.is_free_response else None
        spec = spec.task_spec(data.exam_number) if spec is not None else None
        if data.part is None and spec is not None:
            task.part = spec.part
        if (
            data.max_score is None
            and spec is not None
            and spec.max_score is not None
        ):
            task.max_score = spec.max_score
        elif (
            data.max_score is None
            and not task.is_free_response
            and task.subject == "informatics"
            and task.scoring_config is None
        ):
            task.max_score = task_max_points(task.number, task.key)
    if data.part is not None:
        task.part = data.part
    if data.max_score is not None:
        task.max_score = data.max_score
    if data.answer_type is not None:
        task.answer_type = data.answer_type
    if data.answer_spec is not None:
        task.answer_spec = data.answer_spec
    if data.scoring_config is not None:
        task.scoring_config = data.scoring_config
    if "submission_config" in data.model_fields_set:
        task.submission_config = clean_submission_config(data.submission_config)
    # Привязка/отвязка группы (stimulus): срабатывает и на явный null —
    # иначе нельзя убрать задание из группы. Отсутствие поля в запросе
    # привязку не трогает. Привязаться можно только к своей группе (ТЗ, раздел 8).
    if "stimulus_id" in data.model_fields_set:
        if data.stimulus_id:
            await _ensure_stimulus_owned(session, current_user, data.stimulus_id)
        task.stimulus_id = data.stimulus_id

    # Публикация задания: автопроверяемое задание нельзя опубликовать без
    # заполненного ключа. Заполнение ключа автоматически снимает с задания
    # статус черновика; очистка ключа возвращает его обратно и снимает с
    # публикации варианты, в которые задание входит.
    was_published = task.is_published
    if data.is_published is not None:
        if data.is_published and not task_is_ready(task.answer_type, task.key):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Нельзя опубликовать задание: сначала заполните правильный ответ",
            )
        task.is_published = data.is_published
    elif data.key is not None or data.answer_type is not None:
        task.is_published = task_is_ready(task.answer_type, task.key)
    if was_published and not task.is_published:
        template_ids = select(TestTemplateTask.test_template_id).where(
            TestTemplateTask.task_id == task.id
        )
        await session.execute(
            update(TestTemplate)
            .where(TestTemplate.id.in_(template_ids))
            .values(is_published=False)
        )

    await session.commit()
    await session.refresh(task)
    return task
