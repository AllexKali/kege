"""База знаний заданий (ТЗ, раздел 8): задания по предметам без привязки к варианту.

Задания уже хранятся глобально в таблице ``tasks`` и связываются с вариантами
через ``test_template_tasks``. Этот модуль даёт учителю отдельный вход в ту же
таблицу: список, создание, чтение и удаление заданий по предмету, а также
сборку варианта из выбранных заданий.

База знаний «общая по предмету»: учитель видит задания своего предмета
(включая импортированные и чужие общие), править и удалять может свои, задания
без автора и администратор. Общее условие (``Stimulus``) группирует связанные
задания (например, информатика 19–21, история 9–12).
"""
import asyncio
import logging
import re
import uuid
from datetime import datetime
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.access import (
    can_edit_task,
    can_manage_stimulus,
    can_manage_task,
    has_subject,
    is_admin,
    teacher_subject_codes,
)
from app.api.constructor import (
    _load_variant,
    _next_order,
    _require_manage,
    _require_profile,
    _resolve_fields,
    _variant_response,
)
from app.api.deps import require_role
from app.api.tasks import (
    TaskFilePreview,
    TaskUpdate,
    VariantResponse,
    _task_validation_errors,
)
from app.core.business_log import log_event
from app.core.database import get_db
from app.models.models import (
    Stimulus,
    StudentAnswer,
    Task,
    TaskFile,
    TestTemplate,
    TestTemplateTask,
    User,
)
from app.services.fipi_importer import import_fipi_tasks, task_is_ready
from app.services.fipi_source import (
    fetch_tasks as fetch_fipi_tasks,
    fipi_subject_name,
    qkind_codes as fipi_qkind_codes,
    qkind_options as fipi_qkind_options,
    supported_subjects as fipi_supported_subjects,
)
from app.services.kege_importer import import_kompege_task_by_id, KEGEImportError
from app.services.media_service import delete_media_file
from app.services.numbering import next_task_kb_number
from app.services.submission_config import (
    clean_submission_config,
    validate_submission_config,
)

router = APIRouter(prefix="/api/v1/knowledge", tags=["Knowledge Base"])


# --------------------------------------------------------------------- схемы


class StimulusRef(BaseModel):
    id: uuid.UUID
    kind: str
    title: Optional[str] = None
    # Подпись номерной группы («19–21»); None — выводится из состава.
    numbers: Optional[str] = None
    # Порядковый номер группы в базе знаний.
    kb_number: Optional[int] = None
    content: str = ""
    # Автор группы: править состав/содержимое может только он (или админ).
    author_id: Optional[uuid.UUID] = None

    class Config:
        from_attributes = True


class KnowledgeTaskCreate(BaseModel):
    """Создание задания в базе знаний — без привязки к варианту."""

    subject: str = Field(..., description="Код предмета")
    exam_number: Optional[int] = Field(None, ge=1, description="Номер задания профиля")
    is_free_response: bool = False
    part: Optional[int] = Field(None, ge=1, le=2)
    max_score: Optional[float] = Field(None, gt=0)
    answer_type: str = "text"
    text: str = ""
    key: str = ""
    comment: Optional[str] = Field(None, max_length=255)
    solve_text: Optional[str] = None
    answer_spec: Optional[dict] = None
    scoring_config: Optional[dict] = None
    submission_config: Optional[dict] = None
    stimulus_id: Optional[uuid.UUID] = Field(None, description="Общее условие (Stimulus)")


class KnowledgeTaskResponse(BaseModel):
    id: uuid.UUID
    # Дублируем id как task_id, чтобы форму задания можно было переиспользовать
    # и для задания из варианта, и для задания базы знаний.
    task_id: uuid.UUID
    subject: str
    number: int
    # Порядковый номер задания в базе знаний («№17»).
    kb_number: Optional[int] = None
    exam_number: Optional[int] = None
    part: int = 1
    max_score: Optional[float] = None
    answer_type: str = "text"
    is_free_response: bool = False
    text: str = ""
    key: str = ""
    comment: Optional[str] = None
    solve_text: Optional[str] = None
    is_hidden: bool = False
    # Опубликовано ли задание: импортированные задания без ответов — черновики.
    is_published: bool = False
    external_guid: Optional[str] = None
    answer_spec: Optional[dict] = None
    scoring_config: Optional[dict] = None
    submission_config: Optional[dict] = None
    stimulus_id: Optional[uuid.UUID] = None
    stimulus: Optional[StimulusRef] = None
    author_id: Optional[uuid.UUID] = None
    author_username: Optional[str] = None
    external_task_id: Optional[int] = None
    files: List[TaskFilePreview] = Field(default_factory=list)
    uses_count: int = 0
    created_at: Optional[datetime] = None


class VariantFromTasksRequest(BaseModel):
    """Создание варианта из выбранных заданий базы знаний."""

    subject: str = Field(..., description="Код предмета")
    title: str = Field(..., min_length=1, max_length=255)
    kind: str = Field("exam", pattern="^(exam|topic)$")
    year: Optional[int] = Field(None, ge=2000, le=2100)
    is_public: bool = False
    submission_config: Optional[dict] = Field(
        None, description="Настройки дополнительных каналов сдачи по умолчанию"
    )
    task_ids: List[uuid.UUID] = Field(default_factory=list)


class TaskIdsRequest(BaseModel):
    task_ids: List[uuid.UUID] = Field(..., min_length=1)


class BulkAddResponse(BaseModel):
    added: int
    tasks_count: int


class FipiSubjectOption(BaseModel):
    """Предмет ФИПИ, поддерживаемый импортом платформы."""

    subject: str = Field(..., description="Код предмета платформы")
    fipi: str = Field(..., description="Название предмета в банке ФИПИ")
    label: str = Field(..., description="Отображаемое название")


class FipiQkindOption(BaseModel):
    value: str
    label: str


class FipiOptionsResponse(BaseModel):
    subjects: List[FipiSubjectOption]
    qkinds: List[FipiQkindOption]


class FipiBankImportRequest(BaseModel):
    """Импорт подборки напрямую с ege.fipi.ru в базу знаний.

    Сервер сам скачивает задания по фильтру, поэтому ответ может занимать
    несколько секунд. Ответов ФИПИ не публикует — задания остаются черновиками.
    """

    subject: str = Field(..., description="Код предмета: social_studies, history, informatics")
    theme: str = Field("", max_length=255, description="Коды КЭС через запятую (пусто — все темы)")
    qkind: str = Field("", max_length=64, description="Тип задания ФИПИ (ILI_*), пусто — все")
    qid: str = Field(
        "",
        max_length=64,
        description=(
            "Номер задания в банке ФИПИ (например, 4F4A4E). "
            "Если задан, тема и тип задания не учитываются"
        ),
    )
    limit: int = Field(20, ge=1, le=200, description="Сколько заданий скачать (максимум 200)")


class FipiBankImportResponse(BaseModel):
    subject: str
    imported: int
    reused: int
    skipped: int
    drafts: int
    fetched: int
    total_in_bank: Optional[int] = None


class KompegeTaskImportRequest(BaseModel):
    task_id: int = Field(..., ge=1, description="Номер задачи на kompege.ru (например, 31498)")
    subject: str = Field("informatics", description="Код предмета")
    add_to_variant_id: Optional[int] = Field(None, description="ID варианта (в базе знаний), в который добавить задачу")


class KompegeTaskImportResponse(BaseModel):
    task_id: uuid.UUID
    external_task_id: Optional[int]
    subject: str
    text_preview: str = ""


# ----------------------------------------------------------- вспомогательное


async def _build_responses(
    session: AsyncSession, tasks: List[Task]
) -> List[KnowledgeTaskResponse]:
    """Собирает ответы с числом вариантов и связанным условием (без N+1)."""
    if not tasks:
        return []

    ids = [task.id for task in tasks]

    uses_rows = await session.execute(
        select(TestTemplateTask.task_id, func.count())
        .where(TestTemplateTask.task_id.in_(ids))
        .group_by(TestTemplateTask.task_id)
    )
    uses: Dict[uuid.UUID, int] = {row[0]: int(row[1]) for row in uses_rows}

    stimulus_ids = {task.stimulus_id for task in tasks if task.stimulus_id}
    stimuli: Dict[uuid.UUID, Stimulus] = {}
    if stimulus_ids:
        rows = (
            await session.execute(select(Stimulus).where(Stimulus.id.in_(stimulus_ids)))
        ).scalars().all()
        stimuli = {stimulus.id: stimulus for stimulus in rows}

    author_ids = {task.author_id for task in tasks if task.author_id}
    usernames: Dict[uuid.UUID, str] = {}
    if author_ids:
        rows = await session.execute(
            select(User.id, User.username).where(User.id.in_(author_ids))
        )
        usernames = {row[0]: row[1] for row in rows}

    file_rows = (
        await session.execute(select(TaskFile).where(TaskFile.task_id.in_(ids)))
    ).scalars().all()
    files: Dict[uuid.UUID, List[TaskFilePreview]] = {}
    for task_file in file_rows:
        files.setdefault(task_file.task_id, []).append(
            TaskFilePreview.model_validate(task_file)
        )

    responses: List[KnowledgeTaskResponse] = []
    for task in tasks:
        stimulus = stimuli.get(task.stimulus_id) if task.stimulus_id else None
        responses.append(
            KnowledgeTaskResponse(
                id=task.id,
                task_id=task.id,
                subject=task.subject,
                number=task.number,
                kb_number=task.kb_number,
                exam_number=task.exam_number,
                part=task.part,
                max_score=task.max_score,
                answer_type=task.answer_type,
                is_free_response=task.is_free_response,
                text=task.text or "",
                key=task.key or "",
                comment=task.comment,
                solve_text=task.solve_text,
                is_hidden=task.is_hidden,
                is_published=task.is_published,
                external_guid=task.external_guid,
                answer_spec=task.answer_spec,
                scoring_config=task.scoring_config,
                submission_config=task.submission_config,
                stimulus_id=task.stimulus_id,
                stimulus=StimulusRef.model_validate(stimulus) if stimulus else None,
                author_id=task.author_id,
                author_username=usernames.get(task.author_id) if task.author_id else None,
                external_task_id=task.external_task_id,
                files=files.get(task.id, []),
                uses_count=uses.get(task.id, 0),
                created_at=task.created_at,
            )
        )
    return responses


async def _allowed_subject(
    session: AsyncSession, user: User, subject: Optional[str]
) -> List[str]:
    """Проверяет доступ к предмету и возвращает коды для фильтра списка."""
    if is_admin(user):
        return [subject] if subject else []
    codes = await teacher_subject_codes(session, user)
    if subject:
        if subject not in codes:
            raise HTTPException(status_code=403, detail="Нет доступа к предмету")
        return [subject]
    return sorted(codes)


async def _load_task(session: AsyncSession, task_id: uuid.UUID) -> Task:
    task = (
        await session.execute(select(Task).where(Task.id == task_id))
    ).scalar_one_or_none()
    if not task:
        raise HTTPException(status_code=404, detail="Задание не найдено")
    return task


async def _ensure_stimulus_owned(
    session: AsyncSession, current_user: User, stimulus_id: uuid.UUID
) -> None:
    """Запрещает привязку задания к чужой группе (ТЗ, раздел 8).

    Состав группы — часть её содержимого: добавить своё задание в чужую группу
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


# ------------------------------------------------------------------ список


@router.get("/tasks", response_model=List[KnowledgeTaskResponse])
async def list_knowledge_tasks(
    subject: Optional[str] = Query(None, description="Фильтр по предмету"),
    exam_number: Optional[int] = Query(None, ge=1, description="Фильтр по номеру задания"),
    is_draft: Optional[bool] = Query(
        None,
        description="true — только черновики, false — только опубликованные",
    ),
    stimulus_id: Optional[uuid.UUID] = Query(None, description="Фильтр по общему условию"),
    search: Optional[str] = Query(None, max_length=255, description="Поиск по тексту/ответу/источнику"),
    unassigned: bool = Query(False, description="Только задания, не входящие ни в один вариант"),
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Список заданий базы знаний по предметам учителя."""
    conditions = []
    codes = await _allowed_subject(session, current_user, subject)
    if codes:
        conditions.append(Task.subject.in_(codes))
    if exam_number is not None:
        conditions.append(or_(Task.exam_number == exam_number, Task.number == exam_number))
    if is_draft is not None:
        conditions.append(Task.is_published.is_(not is_draft))
    if stimulus_id is not None:
        conditions.append(Task.stimulus_id == stimulus_id)
    if unassigned:
        conditions.append(~Task.id.in_(select(TestTemplateTask.task_id)))
    if search and search.strip():
        term_text = search.strip()
        term = f"%{term_text}%"
        matches = [Task.text.ilike(term), Task.key.ilike(term), Task.comment.ilike(term)]
        if term_text.isdigit():
            num = int(term_text)
            matches.append(Task.kb_number == num)
            matches.append(Task.exam_number == num)
            matches.append(Task.number == num)
            matches.append(Task.external_task_id == num)
        try:
            import uuid as _uuid
            uid = _uuid.UUID(term_text)
            matches.append(Task.id == uid)
        except Exception:
            pass
        conditions.append(or_(*matches))

    stmt = select(Task)
    if conditions:
        stmt = stmt.where(*conditions)
    stmt = (
        stmt.order_by(Task.subject, Task.exam_number.asc().nulls_last(), Task.created_at.asc())
        .limit(limit)
        .offset(offset)
    )
    tasks = list((await session.execute(stmt)).scalars().all())
    return await _build_responses(session, tasks)


# ----------------------------------------------------------------- создание


@router.post("/tasks", response_model=KnowledgeTaskResponse, status_code=status.HTTP_201_CREATED)
async def create_knowledge_task(
    payload: KnowledgeTaskCreate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Создаёт задание в базе знаний (без варианта)."""
    if not await has_subject(session, current_user, payload.subject):
        raise HTTPException(status_code=403, detail="Нет доступа к предмету")
    if payload.stimulus_id:
        await _ensure_stimulus_owned(session, current_user, payload.stimulus_id)
    key = payload.key or ""
    submission_errors = validate_submission_config(payload.submission_config)
    if payload.is_free_response:
        from app.schemas.answer_spec import validate_task_config

        errors = validate_task_config(
            answer_type=payload.answer_type,
            answer_spec=payload.answer_spec,
            scoring_config=payload.scoring_config,
            key=key,
        )
        errors += submission_errors
        if errors:
            raise HTTPException(status_code=422, detail="; ".join(errors))
        part, max_score = payload.part or 1, payload.max_score or 1.0
    else:
        profile = _require_profile(payload.subject)
        if payload.exam_number is None:
            raise HTTPException(status_code=422, detail="Укажите номер задания")
        part, max_score = _resolve_fields(
            profile, exam_number=payload.exam_number, part=payload.part,
            max_score=payload.max_score, answer_type=payload.answer_type, key=key,
            answer_spec=payload.answer_spec, scoring_config=payload.scoring_config,
            submission_config=payload.submission_config, kind="exam",
        )

    kb_number = await next_task_kb_number(session, payload.subject)
    task = Task(
        external_task_id=None,
        number=payload.exam_number or kb_number,
        exam_number=payload.exam_number,
        kb_number=kb_number,
        part=part,
        max_score=max_score,
        answer_type=payload.answer_type,
        is_free_response=payload.is_free_response,
        text=payload.text,
        key=key,
        comment=payload.comment,
        solve_text=payload.solve_text,
        answer_spec=payload.answer_spec,
        scoring_config=payload.scoring_config,
        submission_config=clean_submission_config(payload.submission_config),
        stimulus_id=payload.stimulus_id,
        subject=payload.subject,
        author_id=current_user.id,
        is_published=task_is_ready(payload.answer_type, key),
    )
    session.add(task)
    await session.commit()
    await session.refresh(task)

    log_event(
        "knowledge_task_created",
        "задание создано в базе знаний",
        username=current_user.username,
        task_id=str(task.id),
        subject=task.subject,
        answer_type=task.answer_type,
        exam_number=task.exam_number,
    )
    return (await _build_responses(session, [task]))[0]


# --------------------------------------------------------- чтение и удаление


@router.get("/tasks/{task_id}", response_model=KnowledgeTaskResponse)
async def get_knowledge_task(
    task_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Карточка задания базы знаний."""
    task = await _load_task(session, task_id)
    if not await has_subject(session, current_user, task.subject):
        raise HTTPException(status_code=404, detail="Задание не найдено")
    return (await _build_responses(session, [task]))[0]


@router.patch("/tasks/{task_id}", response_model=KnowledgeTaskResponse)
async def update_knowledge_task(
    task_id: uuid.UUID,
    data: TaskUpdate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Правка задания базы знаний.

    Переиспользует те же поля и правила, что и ``PATCH /api/v1/tasks/{id}``
    (конструктор варианта): правка текста/ключа/разметки и структурных полей
    по профилю предмета. Отдельно поддержана привязка/отвязка группы номеров
    (``stimulus_id``): явный ``null`` убирает задание из группы, отсутствие
    поля привязку не трогает.
    """
    task = await _load_task(session, task_id)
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
        task.number = data.exam_number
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
    # Явный null отвязывает задание от группы; отсутствие поля — не трогает.
    if "stimulus_id" in data.model_fields_set:
        if data.stimulus_id:
            await _ensure_stimulus_owned(session, current_user, data.stimulus_id)
        task.stimulus_id = data.stimulus_id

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

    log_event(
        "knowledge_task_updated",
        "задание изменено в базе знаний",
        username=current_user.username,
        task_id=str(task.id),
        subject=task.subject,
        stimulus_id=str(task.stimulus_id) if task.stimulus_id else None,
    )
    return (await _build_responses(session, [task]))[0]


@router.delete("/tasks/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_knowledge_task(
    task_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Удаляет задание из базы знаний.

    Запрещено, если по заданию уже отвечали ученики — иначе каскадно пропала бы
    история. Связи с вариантами при удалении снимаются автоматически.
    """
    task = await _load_task(session, task_id)
    if not await can_manage_task(session, current_user, task):
        raise HTTPException(status_code=403, detail="Нет доступа к заданию")

    answers = (
        await session.execute(
            select(func.count()).select_from(StudentAnswer).where(StudentAnswer.task_id == task.id)
        )
    ).scalar_one()
    if answers:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"По заданию уже есть ответы учеников ({answers}). "
                "Удаление стёрло бы их результаты — сначала удалите связанные варианты."
            ),
        )

    subject = task.subject
    # Вместе с заданием каскадно удаляются TaskFile и их MediaAsset. Записи
    # в БД уберёт SQLAlchemy, а файлы с диска нужно удалить явно.
    task_files = (
        await session.execute(select(TaskFile).where(TaskFile.task_id == task.id))
    ).scalars().all()
    for task_file in task_files:
        if task_file.media_asset is not None:
            await delete_media_file(task_file.media_asset)
    await session.delete(task)
    await session.commit()

    log_event(
        "knowledge_task_deleted",
        "задание удалено из базы знаний",
        username=current_user.username,
        task_id=str(task_id),
        subject=subject,
    )
    return None


# --------------------------------------------------- сборка варианта из заданий


async def _attach_tasks(
    session: AsyncSession,
    template: TestTemplate,
    tasks: List[Task],
    *,
    start_order: Optional[int] = None,
) -> int:
    """Привязывает задания к варианту, сохраняя порядок; возвращает число связей."""
    order = start_order if start_order is not None else await _next_order(session, template.id)
    added = 0
    for task in tasks:
        if task.subject != template.subject:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Нельзя добавить в вариант задание другого предмета",
            )
        session.add(
            TestTemplateTask(
                test_template_id=template.id,
                task_id=task.id,
                order=order,
                subject=template.subject,
            )
        )
        if not task.is_published:
            template.is_published = False
        order += 1
        added += 1
    return added


@router.post(
    "/variants/from-tasks",
    response_model=VariantResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_variant_from_tasks(
    payload: VariantFromTasksRequest,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Создаёт вариант из выбранных заданий базы знаний (сортирует по номеру)."""
    if not await has_subject(session, current_user, payload.subject):
        raise HTTPException(status_code=403, detail="Нет доступа к предмету")
    _require_profile(payload.subject)

    tasks: List[Task] = []
    if payload.task_ids:
        rows = (
            await session.execute(select(Task).where(Task.id.in_(payload.task_ids)))
        ).scalars().all()
        found = {task.id: task for task in rows}
        missing = [str(tid) for tid in payload.task_ids if tid not in found]
        if missing:
            raise HTTPException(status_code=404, detail="Часть заданий не найдена")
        tasks = list(found.values())
        for task in tasks:
            if task.subject != payload.subject:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Нельзя включить в вариант задание другого предмета",
                )
        tasks.sort(key=lambda task: (task.exam_number or task.number, str(task.id)))

    errors = validate_submission_config(payload.submission_config)
    if errors:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="; ".join(errors),
        )

    template = TestTemplate(
        title=payload.title,
        author_id=current_user.id,
        is_public=payload.is_public,
        subject=payload.subject,
        kind=payload.kind,
        year=payload.year,
        source="manual",
        submission_config=clean_submission_config(payload.submission_config),
        # Пустой вариант совместим с прежним поведением; задания-черновики
        # переводят его в черновик в _attach_tasks.
        is_published=True,
    )
    session.add(template)
    await session.flush()

    await _attach_tasks(session, template, tasks, start_order=1)
    await session.commit()
    await session.refresh(template)

    log_event(
        "variant_created_from_kb",
        "вариант собран из заданий базы знаний",
        username=current_user.username,
        template_id=template.id,
        subject=template.subject,
        tasks_count=len(tasks),
    )
    return await _variant_response(session, template)


@router.post(
    "/variants/{variant_id}/tasks/bulk",
    response_model=BulkAddResponse,
    status_code=status.HTTP_201_CREATED,
)
async def add_tasks_to_variant(
    variant_id: int,
    payload: TaskIdsRequest,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Добавляет несколько заданий базы знаний в существующий вариант."""
    template = await _load_variant(session, variant_id)
    await _require_manage(session, current_user, template)

    rows = (
        await session.execute(select(Task).where(Task.id.in_(payload.task_ids)))
    ).scalars().all()
    found = {task.id: task for task in rows}
    missing = [str(tid) for tid in payload.task_ids if tid not in found]
    if missing:
        raise HTTPException(status_code=404, detail="Часть заданий не найдена")
    tasks = sorted(found.values(), key=lambda task: (task.exam_number or task.number, str(task.id)))

    added = await _attach_tasks(session, template, tasks)
    await session.commit()

    total = int(
        (
            await session.execute(
                select(func.count()).select_from(TestTemplateTask).where(
                    TestTemplateTask.test_template_id == variant_id
                )
            )
        ).scalar_one()
    )

    log_event(
        "variant_tasks_added_from_kb",
        "в вариант добавлены задания из базы знаний",
        username=current_user.username,
        template_id=variant_id,
        subject=template.subject,
        tasks_count=added,
    )
    return BulkAddResponse(added=added, tasks_count=total)


# ------------------------------------------------------------ импорт ФИПИ


@router.get("/fipi/options", response_model=FipiOptionsResponse)
async def fipi_options(
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Предметы и типы заданий, доступные для импорта из открытого банка ФИПИ.

    Возвращаются только предметы со встроенным профилем и доступом у текущего
    пользователя. Темы (КЭС) вводятся как коды — банк не отдаёт их списком в
    стабильном виде.
    """
    allowed = await teacher_subject_codes(session, current_user)
    subjects = [
        subject
        for subject in fipi_supported_subjects()
        if subject["subject"] in allowed
    ]
    return FipiOptionsResponse(
        subjects=[FipiSubjectOption(**subject) for subject in subjects],
        qkinds=[FipiQkindOption(**item) for item in fipi_qkind_options()],
    )


@router.post(
    "/fipi/import",
    response_model=FipiBankImportResponse,
    status_code=status.HTTP_201_CREATED,
)
async def import_fipi_to_knowledge(
    payload: FipiBankImportRequest,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Скачивает подборку с ege.fipi.ru и добавляет задания в базу знаний.

    Вариант не создаётся: учитель сам выбирает импортированные задания и
    собирает из них вариант. Дедупликация по GUID ФИПИ и черновики — те же,
    что у JSON-импорта ``/api/v1/tasks/variants/import-fipi``.
    """
    if not await has_subject(session, current_user, payload.subject):
        raise HTTPException(status_code=403, detail="Нет доступа к предмету")
    _require_profile(payload.subject)

    if fipi_subject_name(payload.subject) is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Этот предмет нельзя импортировать из ФИПИ: нет встроенного профиля",
        )
    qid = payload.qid.strip()
    if qid[:1].lower() == "q":
        qid = qid[1:]
    if qid and not re.fullmatch(r"[0-9A-Za-z]+", qid):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Номер задания ФИПИ должен состоять из букв и цифр, например 4F4A4E",
        )
    # ID задания однозначно определяет задание: тема и тип к нему не применяются.
    theme = "" if qid else payload.theme
    qkind = "" if qid else payload.qkind

    if qkind and qkind not in fipi_qkind_codes():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Неизвестный тип задания ФИПИ: «{qkind}»",
        )

    try:
        # Парсер синхронный (urllib + time.sleep) — уводим его из event loop.
        fetched = await asyncio.to_thread(
            fetch_fipi_tasks,
            subject=payload.subject,
            theme=theme,
            qkind=qkind,
            qid=qid,
            limit=payload.limit,
        )
    except Exception as exc:  # сеть/SSL/таймаут — отдаём понятную ошибку
        logging.getLogger(__name__).warning(
            "Не удалось скачать задания ФИПИ (subject=%s, theme=%s, qkind=%s, qid=%s): %s",
            payload.subject,
            theme,
            qkind,
            qid,
            exc,
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=(
                "Не удалось получить задания с ege.fipi.ru. "
                "Проверьте соединение сервера с банком ФИПИ и повторите попытку."
            ),
        ) from exc

    if not fetched.tasks:
        detail = (
            f"Задание с номером «{qid}» не найдено на ege.fipi.ru"
            if qid
            else "По выбранным предмету, теме и типу задания на ege.fipi.ru ничего не найдено"
        )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=detail,
        )

    result = await import_fipi_tasks(
        session,
        subject=payload.subject,
        tasks=fetched.tasks,
        author_id=current_user.id,
    )

    log_event(
        "fipi_knowledge_imported",
        "задания ФИПИ импортированы в базу знаний",
        username=current_user.username,
        subject=result.subject,
        theme=theme,
        qkind=qkind,
        qid=qid,
        fetched=len(fetched.tasks),
        imported=result.imported,
        reused=result.reused,
        drafts=result.drafts,
    )
    return FipiBankImportResponse(
        subject=result.subject,
        imported=result.imported,
        reused=result.reused,
        skipped=result.skipped,
        drafts=result.drafts,
        fetched=len(fetched.tasks),
        total_in_bank=fetched.total_in_bank,
    )


@router.post("/kompege-task/import", response_model=KompegeTaskImportResponse)
async def import_kompege_task_endpoint(
    payload: KompegeTaskImportRequest,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Import a single task from kompege.ru by its task number (e.g. 31498)."""
    try:
        task = await import_kompege_task_by_id(
            task_id=payload.task_id,
            session=session,
            subject=payload.subject,
            author_id=current_user.id,
        )
    except KEGEImportError as e:
        raise HTTPException(status_code=502, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Ошибка импорта: {e!r}")

    if payload.add_to_variant_id is not None:
        from app.api.constructor import _load_variant, _next_order, _require_manage
        from app.models import TestTemplateTask
        template = await _load_variant(session, payload.add_to_variant_id)
        await _require_manage(session, current_user, template)
        exists = (await session.execute(
            select(TestTemplateTask).where(
                TestTemplateTask.test_template_id == template.id,
                TestTemplateTask.task_id == task.id,
            )
        )).scalar_one_or_none()
        if exists is None:
            order = await _next_order(session, template.id)
            session.add(TestTemplateTask(
                test_template_id=template.id,
                task_id=task.id,
                order=order,
                subject=template.subject,
            ))
            await session.commit()

    preview = (task.text or "")[:200]
    return KompegeTaskImportResponse(
        task_id=task.id,
        external_task_id=task.external_task_id,
        subject=task.subject,
        text_preview=preview,
    )
