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
from app.models.models import Assignment, Group, TestTemplate, User, group_students
from pydantic import BaseModel, Field, model_validator

router = APIRouter(prefix="/api/v1/assignments", tags=["Assignments"])


# --- Pydantic схемы ---
class AssignmentCreate(BaseModel):
    """Назначение варианта группе ИЛИ конкретному ученику (ровно одно)."""

    test_template_id: int = Field(..., description="ID варианта (TestTemplate) для назначения")
    group_id: Optional[int] = Field(None, description="ID группы, которой назначается вариант")
    student_id: Optional[uuid.UUID] = Field(None, description="ID ученика, которому назначается вариант")
    start_time: Optional[datetime] = Field(None, description="Когда вариант открывается для учеников")
    deadline: Optional[datetime] = Field(None, description="Срок выполнения (дедлайн)")
    max_attempts: Optional[int] = Field(None, ge=1, description="Сколько попыток разрешено (None — без ограничений)")
    show_answers: bool = Field(True, description="Показывать ли ученику правильные ответы после сдачи")
    show_review: bool = Field(
        True, description="Показывать ли ученику результаты ручной проверки Части 2 (ТЗ, 10.4)"
    )
    allow_resubmit_part2: bool = Field(
        False, description="Разрешить менять ответы Части 2 после сдачи (ТЗ, 11)"
    )
    mode: Literal["trainer", "exam"] = Field(
        "exam",
        description="Режим прохождения: trainer — проверка после каждого задания, exam — сдача ответов в конце",
    )

    @model_validator(mode="after")
    def _exactly_one_target(self):
        if (self.group_id is None) == (self.student_id is None):
            raise ValueError("Укажите ровно одно из полей: group_id или student_id")
        if self.start_time and self.deadline and self.start_time >= self.deadline:
            raise ValueError("Время открытия должно быть раньше дедлайна")
        return self


class AssignmentUpdate(BaseModel):
    """Частичное изменение настроек назначения."""

    start_time: Optional[datetime] = Field(None, description="Когда вариант открывается")
    deadline: Optional[datetime] = Field(None, description="Срок выполнения")
    max_attempts: Optional[int] = Field(None, ge=1, description="Сколько попыток разрешено")
    show_answers: Optional[bool] = Field(None, description="Показывать ли правильные ответы")
    show_review: Optional[bool] = Field(None, description="Показывать ли результаты проверки Части 2")
    allow_resubmit_part2: Optional[bool] = Field(None, description="Разрешить менять ответы Части 2")
    mode: Optional[Literal["trainer", "exam"]] = Field(None, description="Режим прохождения")


class AssignmentResponse(BaseModel):
    id: int
    test_template_id: int
    variant_title: Optional[str] = None
    group_id: Optional[int]
    group_name: Optional[str] = None
    student_id: Optional[uuid.UUID]
    student_username: Optional[str] = None
    assigned_by: uuid.UUID
    start_time: Optional[datetime]
    deadline: Optional[datetime]
    max_attempts: Optional[int]
    show_answers: bool
    show_review: bool = True
    allow_resubmit_part2: bool = False
    mode: str
    created_at: Optional[datetime] = None
    # Предмет варианта — для цветовой индикации на экране аналитики.
    subject: Optional[str] = None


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
    template_rows = await session.execute(
        select(TestTemplate.id, TestTemplate.title, TestTemplate.subject).where(
            TestTemplate.id.in_(template_ids)
        )
    )
    for tid, title, subject in template_rows.all():
        title_map[tid] = title
        subject_map[tid] = subject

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
            test_template_id=a.test_template_id,
            variant_title=title_map.get(a.test_template_id),
            group_id=a.group_id,
            group_name=group_map.get(a.group_id) if a.group_id is not None else None,
            student_id=a.student_id,
            student_username=user_map.get(a.student_id) if a.student_id is not None else None,
            assigned_by=a.assigned_by,
            start_time=a.start_time,
            deadline=a.deadline,
            max_attempts=a.max_attempts,
            show_answers=a.show_answers,
            show_review=a.show_review,
            allow_resubmit_part2=a.allow_resubmit_part2,
            mode=a.mode,
            created_at=getattr(a, "created_at", None),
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
        deadline=assignment_in.deadline,
        max_attempts=assignment_in.max_attempts,
        show_answers=assignment_in.show_answers,
        show_review=assignment_in.show_review,
        allow_resubmit_part2=assignment_in.allow_resubmit_part2,
        mode=assignment_in.mode,
    )

    session.add(new_assignment)
    await session.commit()
    await session.refresh(new_assignment)

    return (await _serialize_assignments(session, [new_assignment]))[0]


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
    """Изменение настроек назначения (открытие, дедлайн, попытки, показ ответов)."""
    assignment = (
        await session.execute(select(Assignment).where(Assignment.id == assignment_id))
    ).scalar_one_or_none()
    if not assignment:
        raise HTTPException(status_code=404, detail="Назначение не найдено")

    _assert_can_manage(assignment, current_user)

    fields = data.model_fields_set
    if "start_time" in fields:
        assignment.start_time = data.start_time
    if "deadline" in data.model_fields_set:
        assignment.deadline = data.deadline
    if "max_attempts" in data.model_fields_set:
        assignment.max_attempts = data.max_attempts
    if "show_answers" in data.model_fields_set and data.show_answers is not None:
        assignment.show_answers = data.show_answers
    if "show_review" in data.model_fields_set and data.show_review is not None:
        assignment.show_review = data.show_review
    if "allow_resubmit_part2" in data.model_fields_set and data.allow_resubmit_part2 is not None:
        assignment.allow_resubmit_part2 = data.allow_resubmit_part2
    if "mode" in fields and data.mode is not None:
        assignment.mode = data.mode

    if assignment.start_time and assignment.deadline and assignment.start_time >= assignment.deadline:
        raise HTTPException(status_code=400, detail="Время открытия должно быть раньше дедлайна")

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