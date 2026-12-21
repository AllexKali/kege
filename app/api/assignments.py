from datetime import datetime
from typing import Dict, List, Literal, Optional
import uuid
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import delete, or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.api.deps import get_current_user, require_role
from app.api.access import has_subject, teacher_subject_codes
from app.models.models import (
    Assignment,
    Group,
    Task,
    TestTemplate,
    TestTemplateTask,
    User,
    group_students,
)
from app.services.fipi_importer import task_is_ready
from pydantic import BaseModel, Field, model_validator

router = APIRouter(prefix="/api/v1/assignments", tags=["Assignments"])


# --- Pydantic схемы ---
class AssignmentCreate(BaseModel):
    """Назначение варианта группе ИЛИ конкретному ученику (ровно одно)."""

    test_template_id: int = Field(..., description="ID варианта (TestTemplate) для назначения")
    group_id: Optional[int] = Field(None, description="ID группы, которой назначается вариант")
    student_id: Optional[uuid.UUID] = Field(None, description="ID ученика, которому назначается вариант")
    start_time: Optional[datetime] = Field(None, description="Доступен с — когда вариант открывается для учеников")
    soft_deadline: Optional[datetime] = Field(None, description="РњСЏРіРєРёР№ СЂРµРєРѕРјРµРЅРґСѓРµРјС‹Р№ СЃСЂРѕРє")
    deadline: Optional[datetime] = Field(None, description="Время окончания — когда вариант закрывается")
    duration_minutes: Optional[int] = Field(
        None,
        ge=1,
        le=10080,
        description=(
            "Длительность попытки в минутах (None — без ограничения по времени; "
            "дефолта по предмету нет). Если задана, отсчёт от начала попытки, "
            "но не позже крайнего срока"
        ),
    )
    max_attempts: Optional[int] = Field(None, ge=1, description="Сколько попыток разрешено (None — без ограничений)")
    show_answers: bool = Field(True, description="Показывать ли ученику правильные ответы после сдачи")
    show_solution: bool = Field(
        False, description="Показывать ли ученику авторское решение после сдачи"
    )
    solution_from_attempt: int = Field(
        1, ge=1, description="С какой попытки показывать решение"
    )
    show_review: bool = Field(
        True, description="Показывать ли ученику результаты ручной проверки Части 2 (ТЗ, 10.4)"
    )
    allow_resubmit_part2: bool = Field(
        False, description="Разрешить менять ответы Части 2 после сдачи (ТЗ, 11)"
    )
    mode: Literal["trainer", "exam", "simulation"] = Field(
        "exam",
        description=(
            "Режим прохождения: trainer — проверка после каждого задания, "
            "exam — сдача ответов в конце, simulation — станция КЕГЭ "
            "(регистрация, инструкция, активация и полноэкранное прохождение)"
        ),
    )
    show_intro: bool = Field(
        True,
        description="Показывать ли ученику вводный слайд с соглашениями об обозначениях",
    )

    full_simulation: bool = Field(
        False,
        description="Полная имитация бланка регистрации (только simulation)",
    )

    @model_validator(mode="after")
    def _exactly_one_target(self):
        if (self.group_id is None) == (self.student_id is None):
            raise ValueError("Укажите ровно одно из полей: group_id или student_id")
        if self.start_time and self.deadline and self.start_time >= self.deadline:
            raise ValueError("Время начала доступа должно быть раньше времени окончания")
        if self.start_time and self.soft_deadline and self.start_time >= self.soft_deadline:
            raise ValueError("Мягкий срок должен быть позже начала доступа")
        if self.soft_deadline and self.deadline and self.soft_deadline >= self.deadline:
            raise ValueError("Мягкий срок должен быть раньше крайнего срока")
        if self.full_simulation and self.mode != "simulation":
            raise ValueError("full_simulation допустим только для режима simulation")
        if self.mode != "simulation":
            self.full_simulation = False
        return self


class AssignmentUpdate(BaseModel):
    """Частичное изменение настроек назначения."""

    start_time: Optional[datetime] = Field(None, description="Доступен с — когда вариант открывается")
    soft_deadline: Optional[datetime] = Field(None, description="Мягкий рекомендуемый срок")
    deadline: Optional[datetime] = Field(None, description="Время окончания — когда вариант закрывается")
    duration_minutes: Optional[int] = Field(
        None,
        ge=1,
        le=10080,
        description="Длительность попытки в минутах (None — без ограничения по времени; дефолта по предмету нет)",
    )
    max_attempts: Optional[int] = Field(None, ge=1, description="Сколько попыток разрешено")
    show_answers: Optional[bool] = Field(None, description="Показывать ли правильные ответы")
    show_solution: Optional[bool] = Field(None, description="Показывать ли авторское решение")
    solution_from_attempt: Optional[int] = Field(
        None, ge=1, description="С какой попытки показывать решение"
    )
    show_review: Optional[bool] = Field(None, description="Показывать ли результаты проверки Части 2")
    allow_resubmit_part2: Optional[bool] = Field(None, description="Разрешить менять ответы Части 2")
    mode: Optional[Literal["trainer", "exam", "simulation"]] = Field(
        None, description="Режим прохождения"
    )
    show_intro: Optional[bool] = Field(None, description="Показывать ли вводный слайд")
    full_simulation: Optional[bool] = Field(None, description="Полная имитация бланка регистрации (только simulation)")


class AssignmentBulkCreate(BaseModel):
    """Назначение одного варианта сразу нескольким группам и/или ученикам."""

    test_template_id: int = Field(..., description="ID варианта (TestTemplate) для назначения")
    group_ids: List[int] = Field(default_factory=list, description="ID групп")
    student_ids: List[uuid.UUID] = Field(default_factory=list, description="ID учеников")
    start_time: Optional[datetime] = Field(None, description="Доступен с — когда вариант открывается для учеников")
    soft_deadline: Optional[datetime] = Field(None, description="Мягкий рекомендуемый срок")
    deadline: Optional[datetime] = Field(None, description="Время окончания — когда вариант закрывается")
    duration_minutes: Optional[int] = Field(
        None,
        ge=1,
        le=10080,
        description=(
            "Длительность попытки в минутах (None — без ограничения по времени; "
            "дефолта по предмету нет). Если задана, отсчёт от начала попытки, "
            "но не позже крайнего срока"
        ),
    )
    max_attempts: Optional[int] = Field(None, ge=1, description="Сколько попыток разрешено (None — без ограничений)")
    show_answers: bool = Field(True, description="Показывать ли ученику правильные ответы после сдачи")
    show_solution: bool = Field(
        False, description="Показывать ли ученику авторское решение после сдачи"
    )
    solution_from_attempt: int = Field(
        1, ge=1, description="С какой попытки показывать решение"
    )
    show_review: bool = Field(True, description="Показывать ли результаты ручной проверки Части 2")
    allow_resubmit_part2: bool = Field(False, description="Разрешить менять ответы Части 2 после сдачи")
    mode: Literal["trainer", "exam", "simulation"] = Field(
        "exam", description="Режим прохождения"
    )
    show_intro: bool = Field(True, description="Показывать ли вводный слайд")

    full_simulation: bool = Field(
        False,
        description="Полная имитация бланка регистрации (только simulation)",
    )

    @model_validator(mode="after")
    def _validate_targets(self):
        # Убираем дубли, сохраняя порядок; пустые цели запрещены.
        self.group_ids = list(dict.fromkeys(self.group_ids))
        self.student_ids = list(dict.fromkeys(self.student_ids))
        if not self.group_ids and not self.student_ids:
            raise ValueError("Укажите хотя бы одну группу или ученика")
        if self.start_time and self.deadline and self.start_time >= self.deadline:
            raise ValueError("Время начала доступа должно быть раньше времени окончания")
        if self.start_time and self.soft_deadline and self.start_time >= self.soft_deadline:
            raise ValueError("Мягкий срок должен быть позже начала доступа")
        if self.soft_deadline and self.deadline and self.soft_deadline >= self.deadline:
            raise ValueError("Мягкий срок должен быть раньше крайнего срока")
        if self.full_simulation and self.mode != "simulation":
            raise ValueError("full_simulation допустим только для режима simulation")
        if self.mode != "simulation":
            self.full_simulation = False
        return self


class AssignmentResponse(BaseModel):
    id: int
    created_at: datetime
    test_template_id: int
    variant_title: Optional[str] = None
    # Номер КИМ (из внешнего источника). Используется станцией КЕГЭ в шапке.
    external_kim: Optional[int] = None
    group_id: Optional[int]
    group_name: Optional[str] = None
    student_id: Optional[uuid.UUID]
    student_username: Optional[str] = None
    assigned_by: uuid.UUID
    start_time: Optional[datetime]
    deadline: Optional[datetime]
    soft_deadline: Optional[datetime] = None
    duration_minutes: Optional[int] = None
    max_attempts: Optional[int]
    show_answers: bool
    show_solution: bool = False
    solution_from_attempt: int = 1
    show_review: bool = True
    allow_resubmit_part2: bool = False
    mode: str
    show_intro: bool = True
    full_simulation: bool = False
    created_at: Optional[datetime] = None
    # Предмет варианта — для цветовой индикации на экране аналитики.
    subject: Optional[str] = None


class AssignmentBulkResponse(BaseModel):
    """Результат массового назначения."""

    count: int
    assignments: List[AssignmentResponse]


async def _serialize_assignments(
    session: AsyncSession, assignments: List[Assignment]
) -> List[AssignmentResponse]:
    """Дополняет назначения названием варианта и целью (группа/ученик)."""
    if not assignments:
        return []

    template_ids = {a.test_template_id for a in assignments}
    group_ids = {a.group_id for a in assignments if a.group_id is not None}
    student_ids = {a.student_id for a in assignments if a.student_id is not None}

    title_map: Dict[int, str] = {}
    subject_map: Dict[int, str] = {}
    kim_map: Dict[int, Optional[int]] = {}
    template_rows = await session.execute(
        select(
            TestTemplate.id,
            TestTemplate.title,
            TestTemplate.subject,
            TestTemplate.external_kim,
        ).where(
            TestTemplate.id.in_(template_ids)
        )
    )
    for tid, title, subject, external_kim in template_rows.all():
        title_map[tid] = title
        subject_map[tid] = subject
        kim_map[tid] = external_kim

    group_map: Dict[int, str] = {}
    if group_ids:
        group_rows = await session.execute(
            select(Group.id, Group.name).where(Group.id.in_(group_ids))
        )
        for gid, name in group_rows.all():
            group_map[gid] = name

    user_map: Dict[uuid.UUID, str] = {}
    if student_ids:
        user_rows = await session.execute(
            select(User.id, User.username).where(User.id.in_(student_ids))
        )
        for uid, username in user_rows.all():
            user_map[uid] = username

    return [
        AssignmentResponse(
            id=a.id,
            created_at=a.created_at,
            test_template_id=a.test_template_id,
            variant_title=title_map.get(a.test_template_id),
            external_kim=kim_map.get(a.test_template_id),
            group_id=a.group_id,
            group_name=group_map.get(a.group_id) if a.group_id is not None else None,
            student_id=a.student_id,
            student_username=user_map.get(a.student_id) if a.student_id is not None else None,
            assigned_by=a.assigned_by,
            start_time=a.start_time,
            soft_deadline=a.soft_deadline,
            deadline=a.deadline,
            duration_minutes=a.duration_minutes,
            max_attempts=a.max_attempts,
            show_answers=a.show_answers,
            show_solution=a.show_solution,
            solution_from_attempt=a.solution_from_attempt,
            show_review=a.show_review,
            allow_resubmit_part2=a.allow_resubmit_part2,
            mode=a.mode,
            show_intro=a.show_intro,
            full_simulation=a.full_simulation,
            subject=subject_map.get(a.test_template_id),
        )
        for a in assignments
    ]


# --- Эндпоинты ---

@router.post("/", response_model=AssignmentResponse, status_code=status.HTTP_201_CREATED)
async def create_assignment(
    assignment_in: AssignmentCreate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher"))  # Назначать могут учителя и админы
):
    """Назначение варианта (теста) учебной группе или конкретному ученику."""

    # 1. Проверяем, существует ли шаблон теста (вариант)
    template_stmt = select(TestTemplate).where(TestTemplate.id == assignment_in.test_template_id)
    template_res = await session.execute(template_stmt)
    template = template_res.scalar_one_or_none()
    if not template:
        raise HTTPException(status_code=404, detail="Вариант (TestTemplate) не найден")

    user_roles = [role.name for role in current_user.roles]
    is_admin = "admin" in user_roles

    # Личный вариант другого учителя назначать нельзя (администратор может всё).
    if not is_admin and not template.is_public and template.author_id != current_user.id:
        raise HTTPException(
            status_code=403,
            detail="Вариант недоступен: он личный и принадлежит другому учителю",
        )

    # Предметная изоляция: назначать вариант можно только по предмету, к которому
    # у учителя есть доступ (администратору — всегда). (ТЗ, раздел 4.4)
    if not await has_subject(session, current_user, template.subject):
        codes = await teacher_subject_codes(session, current_user)
        if not codes:
            raise HTTPException(
                status_code=403,
                detail="Нет доступных предметов. Обратитесь к администратору",
            )
        raise HTTPException(
            status_code=403,
            detail="Нет доступа к предмету варианта",
        )

    await _ensure_variant_published(session, template)

    # 2. Проверяем цель назначения: группа или ученик
    if assignment_in.group_id is not None:
        group = (
            await session.execute(select(Group).where(Group.id == assignment_in.group_id))
        ).scalar_one_or_none()
        if not group:
            raise HTTPException(status_code=404, detail="Группа не найдена")
        if not is_admin and group.teacher_id != current_user.id:
            raise HTTPException(status_code=403, detail="Вы не можете назначать тесты на чужие группы")
    else:
        student = (
            await session.execute(select(User).where(User.id == assignment_in.student_id))
        ).scalar_one_or_none()
        if not student:
            raise HTTPException(status_code=404, detail="Ученик не найден")
        if not is_admin:
            # Учитель может назначать только ученикам из своих групп
            is_my_student = (
                await session.execute(
                    select(group_students.c.group_id)
                    .join(Group, Group.id == group_students.c.group_id)
                    .where(
                        group_students.c.student_id == student.id,
                        Group.teacher_id == current_user.id,
                    )
                )
            ).first() is not None
            if not is_my_student:
                raise HTTPException(
                    status_code=403, detail="Этот ученик не состоит в ваших группах"
                )

    # 3. Создаём назначение
    new_assignment = Assignment(
        test_template_id=assignment_in.test_template_id,
        group_id=assignment_in.group_id,
        student_id=assignment_in.student_id,
        assigned_by=current_user.id,
        start_time=assignment_in.start_time,
        soft_deadline=assignment_in.soft_deadline,
        deadline=assignment_in.deadline,
        duration_minutes=assignment_in.duration_minutes,
        max_attempts=assignment_in.max_attempts,
        show_answers=assignment_in.show_answers,
        show_solution=assignment_in.show_solution,
        solution_from_attempt=assignment_in.solution_from_attempt,
        show_review=assignment_in.show_review,
        allow_resubmit_part2=assignment_in.allow_resubmit_part2,
        mode=assignment_in.mode,
        show_intro=assignment_in.show_intro,
        full_simulation=assignment_in.full_simulation,
    )

    session.add(new_assignment)
    await session.commit()
    await session.refresh(new_assignment)

    return (await _serialize_assignments(session, [new_assignment]))[0]


async def _ensure_variant_published(
    session: AsyncSession, template: TestTemplate
) -> None:
    """Запрещает назначать черновик: вариант и все его задания должны быть опубликованы."""
    if not template.is_published:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Вариант не опубликован (черновик). Заполните ответы на задания "
                "и опубликуйте вариант перед назначением ученикам."
            ),
        )

    tasks = (
        (
            await session.execute(
                select(Task)
                .join(TestTemplateTask, TestTemplateTask.task_id == Task.id)
                .where(TestTemplateTask.test_template_id == template.id)
            )
        )
        .scalars()
        .all()
    )
    drafts = [task for task in tasks if not task_is_ready(task.answer_type, task.key)]
    if drafts:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"В варианте есть задания без ответа (черновики): {len(drafts)}. "
                "Заполните правильные ответы и опубликуйте вариант."
            ),
        )


async def _load_assignable_template(
    session: AsyncSession, current_user: User, template_id: int
) -> TestTemplate:
    """Вариант для назначения с проверкой личного доступа и предмета."""
    template = (
        await session.execute(select(TestTemplate).where(TestTemplate.id == template_id))
    ).scalar_one_or_none()
    if not template:
        raise HTTPException(status_code=404, detail="Вариант (TestTemplate) не найден")

    user_roles = [role.name for role in current_user.roles]
    is_admin_user = "admin" in user_roles
    if not is_admin_user and not template.is_public and template.author_id != current_user.id:
        raise HTTPException(
            status_code=403,
            detail="Вариант недоступен: он личный и принадлежит другому учителю",
        )
    if not await has_subject(session, current_user, template.subject):
        codes = await teacher_subject_codes(session, current_user)
        if not codes:
            raise HTTPException(
                status_code=403,
                detail="Нет доступных предметов. Обратитесь к администратору",
            )
        raise HTTPException(status_code=403, detail="Нет доступа к предмету варианта")
    await _ensure_variant_published(session, template)
    return template


async def _validate_assignment_targets(
    session: AsyncSession,
    current_user: User,
    *,
    group_ids: List[int],
    student_ids: List[uuid.UUID],
) -> None:
    """Проверяет, что все цели существуют и доступны текущему учителю."""
    is_admin_user = "admin" in [role.name for role in current_user.roles]

    if group_ids:
        groups = (
            await session.execute(select(Group).where(Group.id.in_(group_ids)))
        ).scalars().all()
        found = {group.id: group for group in groups}
        missing = [gid for gid in group_ids if gid not in found]
        if missing:
            raise HTTPException(
                status_code=404,
                detail=f"Группы не найдены: {', '.join(str(gid) for gid in missing)}",
            )
        if not is_admin_user:
            foreign = [gid for gid in group_ids if found[gid].teacher_id != current_user.id]
            if foreign:
                raise HTTPException(
                    status_code=403, detail="Вы не можете назначать тесты на чужие группы"
                )

    if student_ids:
        students = (
            await session.execute(select(User).where(User.id.in_(student_ids)))
        ).scalars().all()
        found_students = {student.id: student for student in students}
        missing_students = [sid for sid in student_ids if sid not in found_students]
        if missing_students:
            raise HTTPException(
                status_code=404,
                detail=f"Ученики не найдены: {', '.join(str(sid) for sid in missing_students)}",
            )
        if not is_admin_user:
            allowed = set(
                (
                    await session.execute(
                        select(group_students.c.student_id)
                        .join(Group, Group.id == group_students.c.group_id)
                        .where(
                            group_students.c.student_id.in_(student_ids),
                            Group.teacher_id == current_user.id,
                        )
                    )
                ).scalars().all()
            )
            foreign_students = [sid for sid in student_ids if sid not in allowed]
            if foreign_students:
                raise HTTPException(
                    status_code=403,
                    detail="Некоторые ученики не состоят в ваших группах",
                )


@router.post(
    "/bulk",
    response_model=AssignmentBulkResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_assignments_bulk(
    assignment_in: AssignmentBulkCreate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Назначает один вариант нескольким группам и/или ученикам сразу."""
    await _load_assignable_template(session, current_user, assignment_in.test_template_id)
    await _validate_assignment_targets(
        session,
        current_user,
        group_ids=assignment_in.group_ids,
        student_ids=assignment_in.student_ids,
    )

    created: List[Assignment] = []
    for group_id in assignment_in.group_ids:
        created.append(
            Assignment(
                test_template_id=assignment_in.test_template_id,
                group_id=group_id,
                student_id=None,
                assigned_by=current_user.id,
                start_time=assignment_in.start_time,
                soft_deadline=assignment_in.soft_deadline,
                deadline=assignment_in.deadline,
                duration_minutes=assignment_in.duration_minutes,
                max_attempts=assignment_in.max_attempts,
                show_answers=assignment_in.show_answers,
                show_solution=assignment_in.show_solution,
                solution_from_attempt=assignment_in.solution_from_attempt,
                show_review=assignment_in.show_review,
                allow_resubmit_part2=assignment_in.allow_resubmit_part2,
                mode=assignment_in.mode,
                show_intro=assignment_in.show_intro,
                full_simulation=assignment_in.full_simulation,
            )
        )
    for student_id in assignment_in.student_ids:
        created.append(
            Assignment(
                test_template_id=assignment_in.test_template_id,
                group_id=None,
                student_id=student_id,
                assigned_by=current_user.id,
                start_time=assignment_in.start_time,
                soft_deadline=assignment_in.soft_deadline,
                deadline=assignment_in.deadline,
                duration_minutes=assignment_in.duration_minutes,
                max_attempts=assignment_in.max_attempts,
                show_answers=assignment_in.show_answers,
                show_solution=assignment_in.show_solution,
                solution_from_attempt=assignment_in.solution_from_attempt,
                show_review=assignment_in.show_review,
                allow_resubmit_part2=assignment_in.allow_resubmit_part2,
                mode=assignment_in.mode,
                show_intro=assignment_in.show_intro,
                full_simulation=assignment_in.full_simulation,
            )
        )

    session.add_all(created)
    await session.commit()
    for assignment in created:
        await session.refresh(assignment)

    serialized = await _serialize_assignments(session, created)
    return AssignmentBulkResponse(count=len(serialized), assignments=serialized)


@router.get("/", response_model=List[AssignmentResponse])
async def get_assignments(
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    subject: Optional[str] = Query(None, description="Показать только назначения по выбранному предмету"),
):
    """
    Получение списка назначений:
    - Учитель видит все назначения, которые он создал.
    - Ученик видит тесты, назначенные на его группы и лично ему.
    - `?subject=` фильтрует по предмету варианта (ТЗ, раздел 4).
    """
    user_roles = [role.name for role in current_user.roles]

    if "teacher" in user_roles or "admin" in user_roles:
        # Учитель видит созданные им назначения
        stmt = select(Assignment).where(Assignment.assigned_by == current_user.id)
    else:
        # Ученик видит назначения для своих групп и персональные
        # Находим ID групп текущего ученика через таблицу group_students
        subq = select(group_students.c.group_id).where(group_students.c.student_id == current_user.id)
        stmt = select(Assignment).where(
            or_(Assignment.group_id.in_(subq), Assignment.student_id == current_user.id)
        )

    if subject:
        stmt = stmt.join(TestTemplate, TestTemplate.id == Assignment.test_template_id).where(
            TestTemplate.subject == subject
        )

    result = await session.execute(stmt)
    assignments = result.scalars().all()
    return await _serialize_assignments(session, list(assignments))


@router.get("/{assignment_id}", response_model=AssignmentResponse)
async def get_assignment(
    assignment_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Карточка одного назначения.

    Доступ: учитель, создавший назначение (или админ), либо ученик из целевой группы.
    """
    assignment = (
        await session.execute(select(Assignment).where(Assignment.id == assignment_id))
    ).scalar_one_or_none()
    if not assignment:
        raise HTTPException(status_code=404, detail="Назначение не найдено")

    user_roles = [role.name for role in current_user.roles]

    if "teacher" in user_roles or "admin" in user_roles:
        if "admin" not in user_roles and assignment.assigned_by != current_user.id:
            raise HTTPException(status_code=403, detail="Нет доступа к этому назначению")
    else:
        # Ученик: назначение должно быть на его группу (или адресовано лично ему)
        member_of_group = False
        if assignment.group_id is not None:
            member_of_group = (
                await session.execute(
                    select(group_students.c.group_id).where(
                        group_students.c.group_id == assignment.group_id,
                        group_students.c.student_id == current_user.id,
                    )
                )
            ).first() is not None
        is_target_student = assignment.student_id == current_user.id
        if not (member_of_group or is_target_student):
            raise HTTPException(status_code=403, detail="Нет доступа к этому назначению")

    return (await _serialize_assignments(session, [assignment]))[0]


def _assert_can_manage(assignment: Assignment, current_user: User) -> None:
    user_roles = [role.name for role in current_user.roles]
    if "admin" not in user_roles and assignment.assigned_by != current_user.id:
        raise HTTPException(status_code=403, detail="Вы не можете управлять чужим назначением")


@router.patch("/{assignment_id}", response_model=AssignmentResponse)
async def update_assignment(
    assignment_id: int,
    data: AssignmentUpdate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Изменение настроек назначения (доступен с, время окончания, попытки, показ ответов)."""
    assignment = (
        await session.execute(select(Assignment).where(Assignment.id == assignment_id))
    ).scalar_one_or_none()
    if not assignment:
        raise HTTPException(status_code=404, detail="Назначение не найдено")

    _assert_can_manage(assignment, current_user)

    fields = data.model_fields_set
    if "start_time" in fields:
        assignment.start_time = data.start_time
    if "soft_deadline" in fields:
        assignment.soft_deadline = data.soft_deadline
    if "deadline" in data.model_fields_set:
        assignment.deadline = data.deadline
    if "duration_minutes" in data.model_fields_set:
        assignment.duration_minutes = data.duration_minutes
    if "max_attempts" in data.model_fields_set:
        assignment.max_attempts = data.max_attempts
    if "show_answers" in data.model_fields_set and data.show_answers is not None:
        assignment.show_answers = data.show_answers
    if "show_solution" in data.model_fields_set and data.show_solution is not None:
        assignment.show_solution = data.show_solution
    if (
        "solution_from_attempt" in data.model_fields_set
        and data.solution_from_attempt is not None
    ):
        assignment.solution_from_attempt = data.solution_from_attempt
    if "show_review" in data.model_fields_set and data.show_review is not None:
        assignment.show_review = data.show_review
    if "allow_resubmit_part2" in data.model_fields_set and data.allow_resubmit_part2 is not None:
        assignment.allow_resubmit_part2 = data.allow_resubmit_part2
    if "full_simulation" in fields and data.full_simulation is not None:
        target_mode = data.mode if data.mode is not None else assignment.mode
        if data.full_simulation and target_mode != "simulation":
            raise HTTPException(status_code=422, detail="full_simulation допустим только для режима simulation")
        assignment.full_simulation = data.full_simulation
    if "mode" in fields and data.mode is not None:
        assignment.mode = data.mode
        if data.mode != "simulation":
            assignment.full_simulation = False
    if "show_intro" in fields and data.show_intro is not None:
        assignment.show_intro = data.show_intro

    if assignment.start_time and assignment.deadline and assignment.start_time >= assignment.deadline:
        raise HTTPException(
            status_code=400,
            detail="Время начала доступа должно быть раньше времени окончания",
        )
    if assignment.start_time and assignment.soft_deadline and assignment.start_time >= assignment.soft_deadline:
        raise HTTPException(status_code=400, detail="Мягкий срок должен быть позже начала доступа")
    if assignment.soft_deadline and assignment.deadline and assignment.soft_deadline >= assignment.deadline:
        raise HTTPException(status_code=400, detail="Мягкий срок должен быть раньше крайнего срока")

    await session.commit()
    await session.refresh(assignment)
    return (await _serialize_assignments(session, [assignment]))[0]


@router.delete("/{assignment_id}")
async def delete_assignment(
    assignment_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """
    Отмена (удаление) назначения.

    История попыток сохраняется: у связанных попыток `assignment_id` обнуляется,
    но сами попытки и ответы остаются.
    """
    assignment = (
        await session.execute(select(Assignment).where(Assignment.id == assignment_id))
    ).scalar_one_or_none()
    if not assignment:
        raise HTTPException(status_code=404, detail="Назначение не найдено")

    _assert_can_manage(assignment, current_user)

    await session.execute(delete(Assignment).where(Assignment.id == assignment_id))
    await session.commit()
    return {"message": "Назначение отменено", "deleted": True, "assignment_id": assignment_id}
