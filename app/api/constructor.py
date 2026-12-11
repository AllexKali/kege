"""Конструктор вариантов: ручное создание и JSON-импорт/экспорт (ТЗ, разделы 8, 14).

Предметная структура проверяется по профилю предмета варианта: номер задания,
часть, максимум баллов и тип ответа должны ему соответствовать (иначе 422,
ТЗ раздел 4.2). Разметка ответа и правила проверки валидируются схемами
Pydantic (ТЗ раздел 16).

Формат обмена — ``kege-variant/1`` (ТЗ раздел 8): стимулы и задания, задания
ссылаются на стимулы по ``stimulus_ref``.
"""
import asyncio
import logging
import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.access import (
    can_access_variant,
    can_manage_stimulus,
    has_subject,
    is_admin,
    teacher_subject_codes,
)
from app.api.deps import require_role
from app.api.tasks import TaskResponse, VariantResponse, _count_tasks
from app.core.business_log import log_event
from app.core.database import get_db
from app.models.models import (
    Stimulus,
    Task,
    TestTemplate,
    TestTemplateTask,
    User,
)
from app.schemas.answer_spec import validate_task_config
from app.services.fipi_importer import import_fipi_selection, task_is_ready
from app.services.fipi_source import (
    fetch_tasks as fetch_fipi_tasks,
    fipi_subject_name,
    qkind_codes as fipi_qkind_codes,
    qkind_options as fipi_qkind_options,
    supported_subjects as fipi_supported_subjects,
)
from app.services.submission_config import clean_submission_config, validate_submission_config
from app.services.numbering import next_stimulus_kb_number, next_task_kb_number
from app.subjects import get_profile

router = APIRouter(prefix="/api/v1/tasks", tags=["Constructor"])

FORMAT = "kege-variant/1"


# --------------------------------------------------------------------- схемы

class VariantCreate(BaseModel):
    subject: str = Field(..., description="Код предмета")
    title: str = Field(..., min_length=1, max_length=255)
    kind: str = Field("exam", pattern="^(exam|topic)$", description="exam — полный вариант, topic — подборка")
    year: Optional[int] = Field(None, ge=2000, le=2100)
    is_public: bool = False
    submission_config: Optional[dict] = Field(
        None, description="Настройки дополнительных каналов сдачи по умолчанию"
    )


class TaskCreate(BaseModel):
    exam_number: int = Field(..., ge=1, description="Номер задания профиля")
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
    stimulus_id: Optional[uuid.UUID] = None
    # Привязка уже существующего задания (переиспользование вместо создания).
    task_id: Optional[uuid.UUID] = None


class ReorderRequest(BaseModel):
    order: List[uuid.UUID] = Field(..., description="task_id по позициям варианта, сверху вниз")


class ImportedStimulus(BaseModel):
    ref: str = Field(..., min_length=1)
    kind: str = "text"
    title: Optional[str] = Field(None, max_length=255)
    content: str = ""


class ImportedTask(BaseModel):
    exam_number: int = Field(..., ge=1)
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
    stimulus_ref: Optional[str] = None


class VariantDocument(BaseModel):
    """Формат обмена ``kege-variant/1`` (ТЗ, раздел 8)."""

    format: str = FORMAT
    subject: str
    title: str = Field(..., min_length=1, max_length=255)
    kind: str = Field("exam", pattern="^(exam|topic)$")
    year: Optional[int] = Field(None, ge=2000, le=2100)
    is_public: bool = False
    submission_config: Optional[dict] = Field(
        None, description="Настройки дополнительных каналов сдачи по умолчанию"
    )
    stimuli: List[ImportedStimulus] = Field(default_factory=list)
    tasks: List[ImportedTask] = Field(default_factory=list)


class ImportVariantJsonResponse(BaseModel):
    test_template_id: int
    title: str
    subject: str
    tasks_count: int
    stimuli_count: int


class FipiImportRequest(BaseModel):
    """Импорт подборки заданий открытого банка ФИПИ.

    ``tasks`` — задания в формате ``scripts/fipi_bank_parser.py`` (GUID,
    разметка условия, варианты ответа). Ответов ФИПИ не отдаёт, поэтому
    задания создаются черновиками до заполнения ключей учителем.
    """

    subject: str = Field(..., description="Код предмета: social_studies, history, informatics")
    title: Optional[str] = Field(None, max_length=255, description="Название варианта-подборки")
    kind: str = Field("topic", pattern="^(exam|topic)$")
    theme: str = Field("", max_length=255, description="Тема (КЭС) для автоназвания")
    exam_numbers: dict[str, int] = Field(
        default_factory=dict, description="Номер задания КИМ по GUID ФИПИ (если известен)"
    )
    tasks: List[dict] = Field(..., min_length=1, description="Задания из парсера ФИПИ")


class FipiImportResponse(BaseModel):
    test_template_id: int
    title: str
    subject: str
    kind: str
    imported: int
    reused: int
    already_in_variant: int
    skipped: int
    tasks_total: int
    drafts: int
    is_published: bool
    # Сколько заданий реально скачано из банка в этом запросе и сколько их
    # всего по выбранному фильтру (для сообщения «импортировано N из M»).
    fetched: int = 0
    total_in_bank: Optional[int] = None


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
    """Импорт подборки напрямую с ege.fipi.ru (без CLI и дампа JSON).

    Сервер сам скачивает задания по фильтру, поэтому ответ может занимать
    несколько секунд. Ответов ФИПИ не публикует — задания остаются черновиками.
    """

    subject: str = Field(..., description="Код предмета: social_studies, history, informatics")
    theme: str = Field("", max_length=255, description="Коды КЭС через запятую (пусто — все темы)")
    qkind: str = Field("", max_length=64, description="Тип задания ФИПИ (ILI_*), пусто — все")
    limit: int = Field(20, ge=1, le=200, description="Сколько заданий скачать (максимум 200)")
    title: Optional[str] = Field(None, max_length=255, description="Название варианта-подборки")
    kind: str = Field("topic", pattern="^(exam|topic)$")


class DuplicateVariantRequest(BaseModel):
    """Параметры дублирования варианта (ТЗ, раздел 8)."""

    title: Optional[str] = Field(None, max_length=255, description="Название копии")
    is_public: Optional[bool] = Field(None, description="Доступ копии (по умолчанию как у оригинала)")


# ----------------------------------------------------------- вспомогательное

async def _load_variant(session: AsyncSession, variant_id: int) -> TestTemplate:
    template = (
        await session.execute(select(TestTemplate).where(TestTemplate.id == variant_id))
    ).scalar_one_or_none()
    if not template:
        raise HTTPException(status_code=404, detail="Вариант не найден")
    return template


async def _require_manage(session: AsyncSession, user: User, template: TestTemplate) -> None:
    """Автор или администратор — и доступ к предмету варианта."""
    if not is_admin(user) and template.author_id != user.id:
        raise HTTPException(status_code=403, detail="Редактировать может только автор или администратор")
    if not await has_subject(session, user, template.subject):
        raise HTTPException(status_code=403, detail="Нет доступа к предмету варианта")


async def _require_stimulus_owned(
    session: AsyncSession, user: User, stimulus_id: Optional[uuid.UUID]
) -> None:
    """Привязать задание можно только к своей группе (ТЗ, раздел 8)."""
    if not stimulus_id:
        return
    stimulus = (
        await session.execute(select(Stimulus).where(Stimulus.id == stimulus_id))
    ).scalar_one_or_none()
    if not stimulus:
        raise HTTPException(status_code=404, detail="Общее условие не найдено")
    if not can_manage_stimulus(user, stimulus):
        raise HTTPException(
            status_code=403,
            detail="Привязать задание к чужой группе может только её автор",
        )


def _require_profile(subject: str):
    profile = get_profile(subject)
    if profile is None:
        raise HTTPException(status_code=422, detail=f"Неизвестный предмет: «{subject}»")
    return profile


def _resolve_fields(
    profile,
    *,
    exam_number,
    part,
    max_score,
    answer_type,
    key,
    answer_spec,
    scoring_config,
    submission_config,
    kind,
):
    """Проверяет поля задания по профилю и возвращает (part, max_score).

    Ошибки собираются в один список и превращаются в 422 с понятным текстом.
    """
    spec = profile.task_specs.get(exam_number)
    resolved_part = part if part is not None else (spec.part if spec else 1)
    if max_score is not None:
        resolved_max = max_score
    elif spec is not None and spec.max_score is not None:
        resolved_max = spec.max_score
    else:
        resolved_max = 1.0

    errors = profile.validate_task(
        exam_number=exam_number,
        part=part,
        max_score=max_score,
        answer_type=answer_type,
        kind=kind,
    )
    errors += validate_task_config(
        answer_type=answer_type,
        answer_spec=answer_spec,
        scoring_config=scoring_config,
        key=key,
    )
    errors += validate_submission_config(submission_config)
    if errors:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="; ".join(errors),
        )
    return resolved_part, resolved_max


async def _variant_response(session: AsyncSession, template: TestTemplate) -> VariantResponse:
    author_username = None
    if template.author_id:
        author_username = (
            await session.execute(select(User.username).where(User.id == template.author_id))
        ).scalar_one_or_none()
    return VariantResponse(
        id=template.id,
        external_kim=template.external_kim,
        title=template.title,
        is_public=template.is_public,
        author_id=template.author_id,
        author_username=author_username,
        tasks_count=await _count_tasks(session, template.id),
        created_at=template.created_at,
        subject=template.subject,
        kind=template.kind,
        year=template.year,
        source=template.source,
        submission_config=template.submission_config,
        is_published=template.is_published,
    )


# --------------------------------------------------------------- создание варианта

@router.post("/variants", response_model=VariantResponse, status_code=status.HTTP_201_CREATED)
async def create_variant(
    payload: VariantCreate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Ручное создание пустого варианта (ТЗ, раздел 8)."""
    if not await has_subject(session, current_user, payload.subject):
        raise HTTPException(status_code=403, detail="Нет доступа к предмету")
    _require_profile(payload.subject)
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
        # Пустой ручной вариант остаётся совместимым с прежним поведением;
        # добавление задания без ответа переводит вариант в черновик.
        is_published=True,
    )
    session.add(template)
    await session.commit()
    await session.refresh(template)

    log_event(
        "variant_created",
        "создан вариант вручную",
        username=current_user.username,
        template_id=template.id,
        subject=template.subject,
        kind=template.kind,
    )
    return await _variant_response(session, template)


# ------------------------------------------------------------ импорт ФИПИ

@router.post(
    "/variants/import-fipi",
    response_model=FipiImportResponse,
    status_code=status.HTTP_201_CREATED,
)
async def import_fipi_variant(
    payload: FipiImportRequest,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Импортирует подборку заданий ФИПИ по предмету, теме и количеству.

    Уже существующие задания (по GUID ФИПИ) переиспользуются из базы знаний,
    повторно не создаются. Задания без ответов остаются черновиками, а вариант
    нельзя назначить, пока учитель не заполнит ключи и не опубликует его.
    """
    if not await has_subject(session, current_user, payload.subject):
        raise HTTPException(status_code=403, detail="Нет доступа к предмету")
    _require_profile(payload.subject)

    result = await import_fipi_selection(
        session,
        subject=payload.subject,
        tasks=payload.tasks,
        title=payload.title,
        kind=payload.kind,
        author_id=current_user.id,
        exam_numbers=payload.exam_numbers,
        theme=payload.theme,
    )

    log_event(
        "fipi_variant_imported",
        "импортирована подборка заданий ФИПИ",
        username=current_user.username,
        template_id=result.test_template_id,
        subject=result.subject,
        imported=result.imported,
        reused=result.reused,
        drafts=result.drafts,
    )
    return FipiImportResponse(**result.__dict__)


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
    response_model=FipiImportResponse,
    status_code=status.HTTP_201_CREATED,
)
async def import_fipi_from_bank(
    payload: FipiBankImportRequest,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Скачивает подборку с ege.fipi.ru и импортирует её в базу знаний.

    В отличие от ``/variants/import-fipi`` задания не нужно готовить парсером
    вручную: сервер сам забирает страницы банка по предмету, теме (КЭС) и типу
    задания. Дедупликация и черновики — те же, что у JSON-импорта.
    """
    if not await has_subject(session, current_user, payload.subject):
        raise HTTPException(status_code=403, detail="Нет доступа к предмету")
    _require_profile(payload.subject)

    fipi_name = fipi_subject_name(payload.subject)
    if fipi_name is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Этот предмет нельзя импортировать из ФИПИ: нет встроенного профиля",
        )
    if payload.qkind and payload.qkind not in fipi_qkind_codes():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Неизвестный тип задания ФИПИ: «{payload.qkind}»",
        )

    try:
        # Парсер синхронный (urllib + time.sleep) — уводим его из event loop.
        fetched = await asyncio.to_thread(
            fetch_fipi_tasks,
            subject=payload.subject,
            theme=payload.theme,
            qkind=payload.qkind,
            limit=payload.limit,
        )
    except Exception as exc:  # сеть/SSL/таймаут — отдаём понятную ошибку
        logging.getLogger(__name__).warning(
            "Не удалось скачать задания ФИПИ (subject=%s, theme=%s, qkind=%s): %s",
            payload.subject,
            payload.theme,
            payload.qkind,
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
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="По выбранным предмету, теме и типу задания на ege.fipi.ru ничего не найдено",
        )

    result = await import_fipi_selection(
        session,
        subject=payload.subject,
        tasks=fetched.tasks,
        title=payload.title,
        kind=payload.kind,
        author_id=current_user.id,
        theme=payload.theme,
    )

    log_event(
        "fipi_variant_imported_from_bank",
        "импортирована подборка заданий ФИПИ напрямую из банка",
        username=current_user.username,
        template_id=result.test_template_id,
        subject=result.subject,
        theme=payload.theme,
        qkind=payload.qkind,
        fetched=len(fetched.tasks),
        imported=result.imported,
        reused=result.reused,
        drafts=result.drafts,
    )
    return FipiImportResponse(
        **result.__dict__,
        fetched=len(fetched.tasks),
        total_in_bank=fetched.total_in_bank,
    )


@router.post("/variants/{variant_id}/publish", response_model=VariantResponse)
async def publish_variant(
    variant_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Публикует вариант: все задания должны иметь ответы.

    Черновики (импорт ФИПИ без ключей) публиковать нельзя — сначала учитель
    заполняет правильные ответы. После публикации вариант можно назначать.
    """
    template = await _load_variant(session, variant_id)
    await _require_manage(session, current_user, template)

    tasks = (
        (
            await session.execute(
                select(Task)
                .join(TestTemplateTask, TestTemplateTask.task_id == Task.id)
                .where(TestTemplateTask.test_template_id == variant_id)
            )
        )
        .scalars()
        .all()
    )
    if not tasks:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="В варианте нет заданий — публиковать нечего",
        )

    drafts = [task for task in tasks if not task_is_ready(task.answer_type, task.key)]
    if drafts:
        numbers = ", ".join(
            str(task.exam_number or task.number or "—") for task in drafts[:20]
        )
        tail = "…" if len(drafts) > 20 else ""
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Нельзя опубликовать вариант: {len(drafts)} заданий без ответа "
                f"(№{numbers}{tail}). Заполните правильные ответы и повторите."
            ),
        )

    for task in tasks:
        task.is_published = True
    template.is_published = True
    await session.commit()
    await session.refresh(template)

    log_event(
        "variant_published",
        "вариант опубликован",
        username=current_user.username,
        template_id=template.id,
        subject=template.subject,
        tasks_count=len(tasks),
    )
    return await _variant_response(session, template)


# --------------------------------------------------------------- добавление задания

@router.post(
    "/variants/{variant_id}/tasks",
    response_model=TaskResponse,
    status_code=status.HTTP_201_CREATED,
)
async def add_task(
    variant_id: int,
    payload: TaskCreate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Добавляет задание в вариант (новое или переиспользуя существующее)."""
    template = await _load_variant(session, variant_id)
    await _require_manage(session, current_user, template)
    profile = _require_profile(template.subject)

    if payload.task_id is not None:
        task = (
            await session.execute(select(Task).where(Task.id == payload.task_id))
        ).scalar_one_or_none()
        if not task:
            raise HTTPException(status_code=404, detail="Задание не найдено")
        if task.subject != template.subject:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Нельзя добавить в вариант задание другого предмета",
            )
    else:
        key = payload.key or ""
        await _require_stimulus_owned(session, current_user, payload.stimulus_id)
        part, max_score = _resolve_fields(
            profile,
            exam_number=payload.exam_number,
            part=payload.part,
            max_score=payload.max_score,
            answer_type=payload.answer_type,
            key=key,
            answer_spec=payload.answer_spec,
            scoring_config=payload.scoring_config,
            submission_config=payload.submission_config,
            kind=template.kind,
        )
        task = Task(
            external_task_id=None,
            number=payload.exam_number,
            exam_number=payload.exam_number,
            kb_number=await next_task_kb_number(session, template.subject),
            part=part,
            max_score=max_score,
            answer_type=payload.answer_type,
            text=payload.text,
            key=key,
            comment=payload.comment,
            solve_text=payload.solve_text,
            answer_spec=payload.answer_spec,
            scoring_config=payload.scoring_config,
            submission_config=clean_submission_config(payload.submission_config),
            stimulus_id=payload.stimulus_id,
            subject=template.subject,
            author_id=current_user.id,
            is_published=task_is_ready(payload.answer_type, key),
        )
        session.add(task)
        await session.flush()

    next_order = await _next_order(session, variant_id)

    session.add(
        TestTemplateTask(
            test_template_id=variant_id,
            task_id=task.id,
            order=next_order,
            subject=template.subject,
        )
    )
    # Черновик в составе варианта делает черновиком и сам вариант: назначать
    # его ученикам нельзя до заполнения ответов и публикации.
    if not task.is_published:
        template.is_published = False
    await session.commit()
    await session.refresh(task)

    log_event(
        "task_created",
        "задание добавлено в вариант",
        username=current_user.username,
        template_id=variant_id,
        task_id=str(task.id),
        subject=task.subject,
        answer_type=task.answer_type,
        exam_number=task.exam_number,
    )
    return task


# --------------------------------------------------------------- удаление задания

@router.delete(
    "/variants/{variant_id}/tasks/{task_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_task(
    variant_id: int,
    task_id: uuid.UUID,
    order: Optional[int] = Query(None, description="Убрать только указанную позицию"),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Убирает задание из варианта (само задание сохраняется)."""
    template = await _load_variant(session, variant_id)
    await _require_manage(session, current_user, template)

    conditions = [
        TestTemplateTask.test_template_id == variant_id,
        TestTemplateTask.task_id == task_id,
    ]
    if order is not None:
        conditions.append(TestTemplateTask.order == order)

    result = await session.execute(delete(TestTemplateTask).where(*conditions))
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="Задание в варианте не найдено")
    await session.commit()
    return None


# --------------------------------------------------------------- переупорядочивание

@router.post("/variants/{variant_id}/reorder", response_model=VariantResponse)
async def reorder_tasks(
    variant_id: int,
    payload: ReorderRequest,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Переставляет задания варианта согласно `order` (список task_id по позициям)."""
    template = await _load_variant(session, variant_id)
    await _require_manage(session, current_user, template)

    rows = (
        await session.execute(
            select(TestTemplateTask).where(TestTemplateTask.test_template_id == variant_id)
        )
    ).scalars().all()
    existing = sorted(str(row.task_id) for row in rows)
    requested = sorted(str(tid) for tid in payload.order)
    if existing != requested:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Список order должен содержать ровно те же задания варианта",
        )

    await session.execute(
        delete(TestTemplateTask).where(TestTemplateTask.test_template_id == variant_id)
    )
    for position, task_id in enumerate(payload.order, start=1):
        session.add(
            TestTemplateTask(
                test_template_id=variant_id,
                task_id=task_id,
                order=position,
                subject=template.subject,
            )
        )
    await session.commit()
    await session.refresh(template)
    return await _variant_response(session, template)


# --------------------------------------------------------------- JSON-экспорт

@router.get("/variants/{variant_id}/export", response_model=VariantDocument)
async def export_variant(
    variant_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Экспорт варианта в формат ``kege-variant/1`` (ТЗ, раздел 8)."""
    template = await _load_variant(session, variant_id)
    if not is_admin(current_user) and template.author_id != current_user.id and not template.is_public:
        raise HTTPException(status_code=403, detail="Нет доступа к варианту")

    rows = (
        await session.execute(
            select(Task, TestTemplateTask.order)
            .join(TestTemplateTask, TestTemplateTask.task_id == Task.id)
            .where(TestTemplateTask.test_template_id == variant_id)
            .order_by(TestTemplateTask.order)
            .options(selectinload(Task.files))
        )
    ).all()

    # Нумеруем используемые стимулы ссылками s1, s2…
    stimulus_refs: dict[uuid.UUID, str] = {}
    stimuli_out: list[ImportedStimulus] = []
    for task, _order in rows:
        if task.stimulus_id and task.stimulus_id not in stimulus_refs:
            stimulus = (
                await session.execute(select(Stimulus).where(Stimulus.id == task.stimulus_id))
            ).scalar_one_or_none()
            if stimulus is not None:
                ref = f"s{len(stimulus_refs) + 1}"
                stimulus_refs[stimulus.id] = ref
                stimuli_out.append(
                    ImportedStimulus(
                        ref=ref,
                        kind=stimulus.kind,
                        title=stimulus.title,
                        content=stimulus.content,
                    )
                )

    tasks_out = [
        ImportedTask(
            exam_number=task.exam_number or task.number,
            part=task.part,
            max_score=task.max_score,
            answer_type=task.answer_type,
            text=task.text,
            key=task.key,
            comment=task.comment,
            solve_text=task.solve_text,
            answer_spec=task.answer_spec,
            scoring_config=task.scoring_config,
            submission_config=task.submission_config,
            stimulus_ref=stimulus_refs.get(task.stimulus_id) if task.stimulus_id else None,
        )
        for task, _order in rows
    ]

    return VariantDocument(
        format=FORMAT,
        subject=template.subject,
        title=template.title,
        kind=template.kind,
        year=template.year,
        is_public=template.is_public,
        submission_config=template.submission_config,
        stimuli=stimuli_out,
        tasks=tasks_out,
    )


# --------------------------------------------------------------- JSON-импорт

@router.post("/variants/import-json", response_model=ImportVariantJsonResponse, status_code=status.HTTP_201_CREATED)
async def import_variant_json(
    document: VariantDocument,
    subject: Optional[str] = Query(
        None, description="Ожидаемый предмет; должен совпадать с subject в файле"
    ),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Импорт варианта из JSON ``kege-variant/1`` (ТЗ, разделы 4.2, 8)."""
    def _fail(message: str) -> None:
        log_event(
            "variant_import_failed",
            "импорт варианта из JSON не удался",
            level=logging.WARNING,
            username=current_user.username,
            subject=document.subject,
            reason=message,
        )
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=message)

    if document.format != FORMAT:
        _fail(f"Ожидается формат {FORMAT}, получен «{document.format}»")
    if subject is not None and subject != document.subject:
        _fail("Предмет в файле не совпадает с выбранным предметом")

    if not await has_subject(session, current_user, document.subject):
        raise HTTPException(status_code=403, detail="Нет доступа к предмету")
    profile = _require_profile(document.subject)

    document_errors = validate_submission_config(document.submission_config)
    if document_errors:
        _fail("; ".join(document_errors))

    # Сначала валидируем все задания, потом создаём — чтобы не оставлять мусор.
    resolved: list[tuple[ImportedTask, int, float]] = []
    valid_refs = {stimulus.ref for stimulus in document.stimuli}
    for index, item in enumerate(document.tasks, start=1):
        if item.stimulus_ref and item.stimulus_ref not in valid_refs:
            _fail(f"Задание №{index}: неизвестная ссылка на условие «{item.stimulus_ref}»")
        spec = profile.task_specs.get(item.exam_number)
        part = item.part if item.part is not None else (spec.part if spec else 1)
        if item.max_score is not None:
            max_score = item.max_score
        elif spec is not None and spec.max_score is not None:
            max_score = spec.max_score
        else:
            max_score = 1.0
        errors = profile.validate_task(
            exam_number=item.exam_number,
            part=item.part,
            max_score=item.max_score,
            answer_type=item.answer_type,
            kind=document.kind,
        )
        errors += validate_task_config(
            answer_type=item.answer_type,
            answer_spec=item.answer_spec,
            scoring_config=item.scoring_config,
            key=item.key,
        )
        errors += validate_submission_config(item.submission_config)
        if errors:
            _fail(f"Задание №{index}: " + "; ".join(errors))
        resolved.append((item, part, max_score))

    template = TestTemplate(
        title=document.title,
        author_id=current_user.id,
        is_public=document.is_public,
        subject=document.subject,
        kind=document.kind,
        year=document.year,
        source="json_import",
        submission_config=clean_submission_config(document.submission_config),
        is_published=all(
            task_is_ready(item.answer_type, item.key) for item, _part, _score in resolved
        ),
    )
    session.add(template)
    await session.flush()

    stimulus_map: dict[str, Stimulus] = {}
    stimulus_kb_base = await next_stimulus_kb_number(session, document.subject)
    for offset, stimulus_in in enumerate(document.stimuli):
        stimulus = Stimulus(
            subject=document.subject,
            kind=stimulus_in.kind,
            title=stimulus_in.title,
            content=stimulus_in.content,
            kb_number=stimulus_kb_base + offset,
            author_id=current_user.id,
        )
        session.add(stimulus)
        await session.flush()
        stimulus_map[stimulus_in.ref] = stimulus

    task_kb_base = await next_task_kb_number(session, document.subject)
    for position, (item, part, max_score) in enumerate(resolved, start=1):
        task = Task(
            external_task_id=None,
            number=item.exam_number,
            exam_number=item.exam_number,
            kb_number=task_kb_base + position - 1,
            part=part,
            max_score=max_score,
            answer_type=item.answer_type,
            text=item.text,
            key=item.key,
            comment=item.comment,
            solve_text=item.solve_text,
            answer_spec=item.answer_spec,
            scoring_config=item.scoring_config,
            submission_config=clean_submission_config(item.submission_config),
            stimulus_id=stimulus_map[item.stimulus_ref].id if item.stimulus_ref else None,
            subject=document.subject,
            author_id=current_user.id,
            is_published=task_is_ready(item.answer_type, item.key),
        )
        session.add(task)
        await session.flush()
        session.add(
            TestTemplateTask(
                test_template_id=template.id,
                task_id=task.id,
                order=position,
                subject=document.subject,
            )
        )

    await session.commit()
    await session.refresh(template)

    log_event(
        "variant_imported_json",
        "вариант импортирован из JSON",
        username=current_user.username,
        template_id=template.id,
        subject=template.subject,
        tasks_count=len(resolved),
        stimuli_count=len(document.stimuli),
    )
    return ImportVariantJsonResponse(
        test_template_id=template.id,
        title=template.title,
        subject=template.subject,
        tasks_count=len(resolved),
        stimuli_count=len(document.stimuli),
    )


# --------------------------------------------------------------- дублирование

def _clone_task(source: Task, *, subject: str, author_id: Optional[uuid.UUID] = None) -> Task:
    """Копия задания с новым id (внешний taskId не переносим — иначе конфликт)."""
    return Task(
        external_task_id=None,
        # Копия не должна конфликтовать с оригиналом по внешнему GUID.
        external_guid=None,
        number=source.number,
        exam_number=source.exam_number,
        part=source.part,
        max_score=source.max_score,
        answer_type=source.answer_type,
        text=source.text,
        key=source.key,
        comment=source.comment,
        difficulty=source.difficulty,
        solve_text=source.solve_text,
        is_hidden=source.is_hidden,
        is_published=source.is_published,
        answer_spec=source.answer_spec,
        scoring_config=source.scoring_config,
        submission_config=source.submission_config,
        stimulus_id=source.stimulus_id,
        subject=subject,
        author_id=author_id,
    )


async def _next_order(session: AsyncSession, variant_id: int) -> int:
    return int(
        (
            await session.execute(
                select(func.coalesce(func.max(TestTemplateTask.order), 0)).where(
                    TestTemplateTask.test_template_id == variant_id
                )
            )
        ).scalar_one()
    ) + 1


@router.post(
    "/variants/{variant_id}/duplicate",
    response_model=VariantResponse,
    status_code=status.HTTP_201_CREATED,
)
async def duplicate_variant(
    variant_id: int,
    payload: DuplicateVariantRequest | None = None,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Дублирует вариант вместе с заданиями (ТЗ, раздел 8).

    Копия независима от оригинала: задания создаются заново (свои id), стимулы
    переиспользуются по ссылке как общие условия предмета. Дублировать можно свой
    вариант или доступный общий — при наличии доступа к предмету.
    """
    payload = payload or DuplicateVariantRequest()
    template = await _load_variant(session, variant_id)
    if not await has_subject(session, current_user, template.subject):
        raise HTTPException(status_code=403, detail="Нет доступа к предмету варианта")
    if not await can_access_variant(session, current_user, template):
        raise HTTPException(status_code=403, detail="Нет доступа к варианту")

    title = (payload.title or f"{template.title} (копия)").strip() or "Копия варианта"
    copy = TestTemplate(
        title=title[:255],
        author_id=current_user.id,
        is_public=payload.is_public if payload.is_public is not None else template.is_public,
        subject=template.subject,
        kind=template.kind,
        year=template.year,
        source=template.source,
        submission_config=template.submission_config,
        is_published=template.is_published,
    )
    session.add(copy)
    await session.flush()

    rows = (
        await session.execute(
            select(Task, TestTemplateTask.order)
            .join(TestTemplateTask, TestTemplateTask.task_id == Task.id)
            .where(TestTemplateTask.test_template_id == variant_id)
            .order_by(TestTemplateTask.order)
        )
    ).all()

    task_kb_base = await next_task_kb_number(session, template.subject)
    for offset, (task, order) in enumerate(rows):
        clone = _clone_task(task, subject=template.subject, author_id=current_user.id)
        clone.kb_number = task_kb_base + offset
        session.add(clone)
        await session.flush()
        session.add(
            TestTemplateTask(
                test_template_id=copy.id, task_id=clone.id, order=order, subject=template.subject
            )
        )

    await session.commit()
    await session.refresh(copy)

    log_event(
        "variant_duplicated",
        "вариант продублирован",
        username=current_user.username,
        source_template_id=variant_id,
        template_id=copy.id,
        subject=copy.subject,
        tasks_count=len(rows),
    )
    return await _variant_response(session, copy)


@router.post(
    "/variants/{variant_id}/tasks/{task_id}/duplicate",
    response_model=TaskResponse,
    status_code=status.HTTP_201_CREATED,
)
async def duplicate_task(
    variant_id: int,
    task_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Дублирует задание внутри варианта, добавляя копию в конец (ТЗ, раздел 8)."""
    template = await _load_variant(session, variant_id)
    await _require_manage(session, current_user, template)

    task = (
        await session.execute(select(Task).where(Task.id == task_id))
    ).scalar_one_or_none()
    if not task:
        raise HTTPException(status_code=404, detail="Задание не найдено")

    belongs = await session.scalar(
        select(TestTemplateTask.order)
        .where(
            TestTemplateTask.test_template_id == variant_id,
            TestTemplateTask.task_id == task_id,
        )
        .limit(1)
    )
    if belongs is None:
        raise HTTPException(status_code=404, detail="Задание не входит в этот вариант")
    if task.subject != template.subject:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Нельзя дублировать в вариант задание другого предмета",
        )

    clone = _clone_task(task, subject=template.subject, author_id=current_user.id)
    session.add(clone)
    await session.flush()
    session.add(
        TestTemplateTask(
            test_template_id=variant_id,
            task_id=clone.id,
            order=await _next_order(session, variant_id),
            subject=template.subject,
        )
    )
    if not clone.is_published:
        template.is_published = False
    await session.commit()
    await session.refresh(clone)

    log_event(
        "task_duplicated",
        "задание продублировано в варианте",
        username=current_user.username,
        template_id=variant_id,
        source_task_id=str(task_id),
        task_id=str(clone.id),
        subject=clone.subject,
    )
    return clone
