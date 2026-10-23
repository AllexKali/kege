"""Справочник предметов и настройки их структуры.

* администратор видит все активные предметы и может создавать новые;
* учитель — только назначенные ему (`user_subjects`);
* ученик — предметы вариантов, которые ему назначены.

Структура встроенных экзаменов по-прежнему живёт в коде (`app.subjects`).
Администратор может создать предмет (структура сохраняется в БД) и
переопределить максимум баллов за конкретный номер задания.
"""
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.business_log import log_event
from app.core.database import get_db
from app.api.access import has_subject, is_admin
from app.api.deps import get_current_user, require_role
from app.core.grading import strategy_names
from app.models.models import (
    Assignment,
    Subject,
    SubjectProfileRecord,
    SubjectTaskSetting,
    Task,
    TestTemplate,
    User,
    UserSubject,
    group_students,
)
from app.schemas.answer_spec import ANSWER_SPEC_SCHEMAS
from app.schemas.user import SubjectResponse
from app.subjects import (
    SubjectProfile,
    TaskSpec,
    build_profile,
    get_profile,
    load_profiles_from_db,
    spec_to_dict,
)

router = APIRouter(prefix="/api/v1/subjects", tags=["Subjects"])


class SubjectTaskSpecResponse(BaseModel):
    """Один номер экзамена в профиле предмета (для формы конструктора)."""

    exam_number: int
    part: int
    max_score: Optional[float] = None
    answer_types: List[str]
    # Метка номерной группы («19–21»), если номер входит в блок с общим
    # условием; None — сольный номер.
    group: Optional[str] = None


class SubjectProfileResponse(BaseModel):
    """Профиль предмета: структура экзамена и доступные типы/стратегии."""

    code: str
    name: str
    part1_max: float
    part2_max: float
    # Максимум первичного балла за полный вариант (значение по умолчанию для шкалы).
    max_primary_score: float
    manual_review: bool
    default_source: str
    answer_types: List[str]
    strategies: List[str]
    tasks: List[SubjectTaskSpecResponse]


class SubjectTaskSpecInput(BaseModel):
    """Описание номера задания при создании предмета."""

    exam_number: int = Field(..., ge=1)
    part: int = Field(1, ge=1, le=2)
    max_score: Optional[float] = Field(None, gt=0)
    answer_types: List[str] = Field(default_factory=lambda: ["text"])
    group: Optional[str] = Field(None, max_length=64)

    @model_validator(mode="after")
    def _validate_answer_types(self):
        if not self.answer_types:
            raise ValueError("Укажите хотя бы один тип ответа")
        unknown = [item for item in self.answer_types if item not in ANSWER_SPEC_SCHEMAS]
        if unknown:
            raise ValueError(f"Неизвестные типы ответа: {', '.join(unknown)}")
        return self


class SubjectCreate(BaseModel):
    """Создание нового предмета администратором.

    Структуру можно скопировать у существующего предмета (``copy_from``) либо
    передать списком ``tasks``. Копирование удобно для типовых экзаменов:
    номера, части и типы ответов берутся из шаблона, а максимумы можно
    поправить сразу.
    """

    code: str = Field(
        ...,
        pattern=r"^[a-z][a-z0-9_]{1,49}$",
        description="Код предмета: латиница в нижнем регистре, цифры и подчёркивания",
    )
    name: str = Field(..., min_length=1, max_length=100)
    copy_from: Optional[str] = Field(None, description="Код предмета-шаблона")
    part1_max: Optional[float] = Field(None, ge=0)
    part2_max: Optional[float] = Field(None, ge=0)
    default_source: Literal["kompege", "manual", "json_import"] = "manual"
    manual_review: bool = False
    tasks: Optional[List[SubjectTaskSpecInput]] = None

    @model_validator(mode="after")
    def _validate_structure(self):
        if self.tasks is not None:
            numbers = [item.exam_number for item in self.tasks]
            if len(numbers) != len(set(numbers)):
                raise ValueError("Номера заданий не должны повторяться")
        if self.tasks is None and not self.copy_from:
            raise ValueError("Укажите структуру заданий (tasks) или предмет-шаблон (copy_from)")
        return self


class SubjectTaskMaxUpdate(BaseModel):
    """Новый максимум баллов за номер задания."""

    max_score: float = Field(..., gt=0, description="Максимум первичных баллов")


async def _student_subject_codes(session: AsyncSession, user: User) -> set[str]:
    """Предметы вариантов, назначенных ученику (напрямую или через группу)."""
    rows = (
        await session.execute(
            select(TestTemplate.subject)
            .join(Assignment, Assignment.test_template_id == TestTemplate.id)
            .outerjoin(group_students, group_students.c.group_id == Assignment.group_id)
            .where(
                or_(
                    Assignment.student_id == user.id,
                    group_students.c.student_id == user.id,
                )
            )
            .distinct()
        )
    ).scalars().all()
    return set(rows)


def _profile_response(profile: SubjectProfile) -> SubjectProfileResponse:
    """Единое представление профиля для API."""
    specs = sorted(profile.task_specs.values(), key=lambda spec: spec.exam_number)
    return SubjectProfileResponse(
        code=profile.code,
        name=profile.name,
        part1_max=profile.part1_max,
        part2_max=profile.part2_max,
        max_primary_score=profile.max_primary_score,
        manual_review=profile.manual_review,
        default_source=profile.default_source,
        answer_types=list(ANSWER_SPEC_SCHEMAS),
        strategies=list(strategy_names()),
        tasks=[
            SubjectTaskSpecResponse(
                exam_number=spec.exam_number,
                part=spec.part,
                max_score=spec.max_score,
                answer_types=list(spec.answer_types),
                group=spec.group,
            )
            for spec in specs
        ],
    )


async def _require_admin(session: AsyncSession, user: User) -> None:
    """Дополнительная проверка для операций изменения справочника."""
    if not is_admin(user):
        raise HTTPException(status_code=403, detail="Требуется роль администратора")


@router.get("", response_model=List[SubjectResponse])
@router.get("/", response_model=List[SubjectResponse], include_in_schema=False)
async def list_subjects(
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Предметы, доступные текущему пользователю (ТЗ, раздел 4.4)."""
    if is_admin(current_user):
        codes = None  # все активные
    elif "teacher" in {role.name for role in current_user.roles}:
        codes = (
            await session.execute(
                select(UserSubject.subject_code).where(UserSubject.user_id == current_user.id)
            )
        ).scalars().all()
    else:
        codes = await _student_subject_codes(session, current_user)

    stmt = select(Subject)
    if codes is None:
        stmt = stmt.where(Subject.is_active.is_(True))
    else:
        codes = list(codes)
        if not codes:
            return []
        stmt = stmt.where(Subject.code.in_(codes))
    stmt = stmt.order_by(Subject.name)

    subjects = (await session.execute(stmt)).scalars().all()
    return [
        SubjectResponse(code=s.code, name=s.name, is_active=s.is_active) for s in subjects
    ]


@router.post(
    "",
    response_model=SubjectProfileResponse,
    status_code=status.HTTP_201_CREATED,
)
@router.post(
    "/",
    response_model=SubjectProfileResponse,
    status_code=status.HTTP_201_CREATED,
    include_in_schema=False,
)
async def create_subject(
    data: SubjectCreate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("admin")),
):
    """Создаёт новый предмет и регистрирует его профиль.

    Если передан ``copy_from``, номера, части и типы ответов копируются у
    существующего предмета; иначе используется явный список ``tasks``.
    """
    await _require_admin(session, current_user)

    existing = (
        await session.execute(select(Subject.code).where(Subject.code == data.code))
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(status_code=409, detail="Предмет с таким кодом уже существует")

    source: Optional[SubjectProfile] = None
    if data.copy_from:
        source = get_profile(data.copy_from)
        if source is None:
            raise HTTPException(status_code=404, detail="Предмет-шаблон не найден")

    if data.tasks is not None:
        specs = {
            item.exam_number: TaskSpec(
                exam_number=item.exam_number,
                part=item.part,
                max_score=item.max_score,
                answer_types=tuple(item.answer_types),
                group=item.group,
            )
            for item in data.tasks
        }
    else:
        specs = dict(source.task_specs) if source is not None else {}

    profile = build_profile(
        code=data.code,
        name=data.name,
        part1_max=(
            data.part1_max
            if data.part1_max is not None
            else (source.part1_max if source is not None else 0)
        ),
        part2_max=(
            data.part2_max
            if data.part2_max is not None
            else (source.part2_max if source is not None else 0)
        ),
        default_source=data.default_source,
        manual_review=data.manual_review,
        task_specs=specs,
    )

    session.add(Subject(code=data.code, name=data.name, is_active=True))
    session.add(
        SubjectProfileRecord(
            code=data.code,
            part1_max=profile.part1_max,
            part2_max=profile.part2_max,
            default_source=profile.default_source,
            manual_review=profile.manual_review,
            task_specs=[spec_to_dict(item) for item in specs.values()],
        )
    )
    await session.commit()
    await load_profiles_from_db(session)

    log_event(
        "subject_created",
        "создан новый предмет",
        username=current_user.username,
        subject=data.code,
        copied_from=data.copy_from,
        tasks_count=len(specs),
    )
    created = get_profile(data.code)
    assert created is not None
    return _profile_response(created)


@router.get("/{code}/profile", response_model=SubjectProfileResponse)
async def get_subject_profile(
    code: str,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Профиль предмета для конструктора (ТЗ, разделы 5, 8).

    Отдаёт доступные номера заданий, их части, максимумы баллов, допустимые типы
    ответа, а также общий список типов ответов и стратегий проверки. Ядро при
    этом не ветвится по коду предмета — структура берётся из реестра профилей.
    """
    if not await has_subject(session, current_user, code):
        raise HTTPException(status_code=403, detail="Предмет не назначен пользователю")

    profile = get_profile(code)
    if profile is None:
        raise HTTPException(status_code=404, detail="Профиль предмета не найден")
    return _profile_response(profile)


@router.put(
    "/{code}/tasks/{exam_number}",
    response_model=SubjectProfileResponse,
)
async def set_task_max_score(
    code: str,
    exam_number: int,
    data: SubjectTaskMaxUpdate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("admin")),
):
    """Переопределяет максимум баллов за номер задания (только администратор).

    Значение применяется к профилю (новые задания и импорт) и к уже
    существующим заданиям этого предмета и номера.
    """
    await _require_admin(session, current_user)
    profile = get_profile(code)
    if profile is None:
        raise HTTPException(status_code=404, detail="Профиль предмета не найден")
    if profile.task_spec(exam_number) is None:
        raise HTTPException(
            status_code=404,
            detail=f"В профиле предмета нет задания №{exam_number}",
        )

    setting = (
        await session.execute(
            select(SubjectTaskSetting).where(
                SubjectTaskSetting.subject == code,
                SubjectTaskSetting.exam_number == exam_number,
            )
        )
    ).scalar_one_or_none()
    if setting is None:
        session.add(
            SubjectTaskSetting(
                subject=code,
                exam_number=exam_number,
                max_score=float(data.max_score),
            )
        )
    else:
        setting.max_score = float(data.max_score)

    await session.flush()
    await session.execute(
        update(Task)
        .where(Task.subject == code, Task.exam_number == exam_number)
        .values(max_score=float(data.max_score))
    )
    await session.commit()
    await load_profiles_from_db(session)

    log_event(
        "subject_task_max_updated",
        "изменён максимум баллов за задание",
        username=current_user.username,
        subject=code,
        exam_number=exam_number,
        max_score=float(data.max_score),
    )
    updated = get_profile(code)
    assert updated is not None
    return _profile_response(updated)


@router.delete(
    "/{code}/tasks/{exam_number}",
    response_model=SubjectProfileResponse,
)
async def reset_task_max_score(
    code: str,
    exam_number: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("admin")),
):
    """Сбрасывает переопределение максимума к значению профиля."""
    await _require_admin(session, current_user)
    profile = get_profile(code)
    if profile is None:
        raise HTTPException(status_code=404, detail="Профиль предмета не найден")
    if profile.task_spec(exam_number) is None:
        raise HTTPException(
            status_code=404,
            detail=f"В профиле предмета нет задания №{exam_number}",
        )

    setting = (
        await session.execute(
            select(SubjectTaskSetting).where(
                SubjectTaskSetting.subject == code,
                SubjectTaskSetting.exam_number == exam_number,
            )
        )
    ).scalar_one_or_none()
    if setting is None:
        return _profile_response(profile)

    old_max = setting.max_score
    await session.delete(setting)
    await session.commit()
    await load_profiles_from_db(session)

    base = get_profile(code)
    assert base is not None
    base_spec = base.task_spec(exam_number)
    base_max = base_spec.max_score if base_spec is not None else None

    # Возвращаем существующим заданиям значение профиля; явные индивидуальные
    # значения, отличающиеся от переопределения, не трогаем.
    await session.execute(
        update(Task)
        .where(
            Task.subject == code,
            Task.exam_number == exam_number,
            Task.max_score == old_max,
        )
        .values(max_score=base_max)
    )
    await session.commit()

    log_event(
        "subject_task_max_reset",
        "сброшен максимум баллов за задание",
        username=current_user.username,
        subject=code,
        exam_number=exam_number,
    )
    return _profile_response(base)
