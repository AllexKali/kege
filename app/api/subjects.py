"""Справочник предметов, доступных текущему пользователю.

* администратор видит все активные предметы;
* учитель — только назначенные ему (`user_subjects`);
* ученик — предметы вариантов, которые ему назначены.

Структура экзамена по каждому предмету живёт в коде (`app.subjects`), а не в
БД; этот эндпоинт отдаёт лишь справочник кодов и названий для интерфейса.
"""
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.api.access import has_subject, is_admin
from app.api.deps import get_current_user
from app.core.grading import strategy_names
from app.models.models import (
    Assignment,
    Subject,
    TestTemplate,
    User,
    UserSubject,
    group_students,
)
from app.schemas.answer_spec import ANSWER_SPEC_SCHEMAS
from app.schemas.user import SubjectResponse
from app.subjects import get_profile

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
