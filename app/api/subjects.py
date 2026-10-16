"""Справочник предметов, доступных текущему пользователю.

* администратор видит все активные предметы;
* учитель — только назначенные ему (`user_subjects`);
* ученик — предметы вариантов, которые ему назначены.

Структура экзамена по каждому предмету живёт в коде (`app.subjects`), а не в
БД; этот эндпоинт отдаёт лишь справочник кодов и названий для интерфейса.
"""
from typing import List

from fastapi import APIRouter, Depends
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.api.access import is_admin
from app.api.deps import get_current_user
from app.models.models import (
    Assignment,
    Subject,
    TestTemplate,
    User,
    UserSubject,
    group_students,
)
from app.schemas.user import SubjectResponse

router = APIRouter(prefix="/api/v1/subjects", tags=["Subjects"])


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
