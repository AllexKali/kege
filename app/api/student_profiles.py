"""Кабинет репетитора: источники учеников и профиль ученика.

Профиль хранится отдельно от ``users`` и доступен только преподавателю,
создавшему ученика, либо администратору. Это позволяет не смешивать
учётные данные с педагогической информацией (откуда пришёл ученик,
на каких условиях занимаемся).
"""
import uuid
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from app.api.deps import require_role
from app.core.business_log import log_event
from app.core.database import get_db
from app.models.models import Group, StudentProfile, StudentSource, User
from app.schemas.student_profile import (
    StudentProfileResponse,
    StudentProfileUpdate,
    StudentSourceCreate,
    StudentSourceResponse,
)

router = APIRouter(prefix="/api/v1", tags=["Student profiles"])


def _is_admin(user: User) -> bool:
    return any(role.name == "admin" for role in user.roles)


def _is_student(user: User) -> bool:
    return any(role.name == "student" for role in user.roles)


def _clean(value: Optional[str]) -> Optional[str]:
    """Обрезает пробелы и превращает пустую строку в NULL."""
    if value is None:
        return None
    value = value.strip()
    return value or None


def _source_is_visible(source: StudentSource, current_user: User) -> bool:
    """Общие источники видны всем, личные — только создавшему их учителю."""
    return (
        _is_admin(current_user)
        or source.created_by_id is None
        or source.created_by_id == current_user.id
    )


async def _load_student_for_teacher(
    session: AsyncSession, user_id: uuid.UUID, current_user: User
) -> User:
    """Находит ученика и проверяет, что преподаватель вправе его редактировать."""
    target = (
        await session.execute(
            select(User).options(selectinload(User.roles)).where(User.id == user_id)
        )
    ).scalar_one_or_none()
    if not target:
        raise HTTPException(status_code=404, detail="Ученик не найден")
    if not _is_student(target):
        raise HTTPException(status_code=400, detail="Профиль доступен только ученикам")
    if not _is_admin(current_user) and target.created_by_id != current_user.id:
        raise HTTPException(
            status_code=403,
            detail="Учитель может редактировать профиль только созданных им учеников",
        )
    return target


async def _load_profile(
    session: AsyncSession, student_id: uuid.UUID
) -> Optional[StudentProfile]:
    return (
        await session.execute(
            select(StudentProfile)
            .options(
                selectinload(StudentProfile.source),
                selectinload(StudentProfile.private_group),
            )
            .where(StudentProfile.student_id == student_id)
        )
    ).scalar_one_or_none()


def _profile_response(student: User, profile: Optional[StudentProfile]) -> StudentProfileResponse:
    source = None
    if profile and profile.source:
        source = StudentSourceResponse.model_validate(profile.source)
    return StudentProfileResponse(
        student_id=student.id,
        username=student.username,
        source_id=profile.source_id if profile else None,
        source=source,
        source_note=profile.source_note if profile else None,
        category=profile.category if profile else "regular",
        private_basis=profile.private_basis if profile else None,
        payment_type=profile.payment_type if profile else None,
        payment_note=profile.payment_note if profile else None,
        private_group_id=profile.private_group_id if profile else None,
        private_group_name=(
            profile.private_group.name
            if profile and profile.private_group
            else None
        ),
        created_at=profile.created_at if profile else None,
        updated_at=profile.updated_at if profile else None,
    )


@router.get("/student-sources", response_model=list[StudentSourceResponse])
async def list_student_sources(
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Источники учеников: общие и созданные текущим преподавателем."""
    stmt = select(StudentSource)
    if not _is_admin(current_user):
        stmt = stmt.where(
            or_(
                StudentSource.created_by_id.is_(None),
                StudentSource.created_by_id == current_user.id,
            )
        )
    sources = (
        await session.execute(stmt.order_by(StudentSource.name))
    ).scalars().all()
    return list(sources)


@router.post(
    "/student-sources",
    response_model=StudentSourceResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_student_source(
    data: StudentSourceCreate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Создаёт источник ученика.

    Учитель создаёт личный источник, администратор — общий (видимый всем).
    Повторяющееся название в пределах видимого списка отклоняется.
    """
    name = data.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Название источника не может быть пустым")

    visibility = [StudentSource.created_by_id.is_(None)]
    if not _is_admin(current_user):
        visibility.append(StudentSource.created_by_id == current_user.id)
    existing = (
        await session.execute(
            select(StudentSource).where(
                StudentSource.name.ilike(name),
                or_(*visibility),
            )
        )
    ).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=400, detail="Источник с таким названием уже существует")

    source = StudentSource(
        name=name,
        note=_clean(data.note),
        # Источники администратора — общие, учителя — личные.
        created_by_id=None if _is_admin(current_user) else current_user.id,
    )
    session.add(source)
    await session.commit()
    await session.refresh(source)
    return source


@router.get("/users/{user_id}/profile", response_model=StudentProfileResponse)
async def get_student_profile(
    user_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Профиль ученика в кабинете репетитора.

    Если профиль ещё не заполнен, возвращаются значения по умолчанию
    (``category=regular``) — отдельная запись создаётся только при сохранении.
    """
    target = await _load_student_for_teacher(session, user_id, current_user)
    profile = await _load_profile(session, target.id)
    return _profile_response(target, profile)


@router.put("/users/{user_id}/profile", response_model=StudentProfileResponse)
async def update_student_profile(
    user_id: uuid.UUID,
    data: StudentProfileUpdate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Сохраняет профиль ученика (создаёт или обновляет запись)."""
    target = await _load_student_for_teacher(session, user_id, current_user)

    if data.source_id is not None:
        source = (
            await session.execute(
                select(StudentSource).where(StudentSource.id == data.source_id)
            )
        ).scalar_one_or_none()
        if not source:
            raise HTTPException(status_code=400, detail="Источник не найден")
        if not _source_is_visible(source, current_user):
            raise HTTPException(status_code=403, detail="Источник недоступен")

    private_group: Optional[Group] = None
    if data.category == "private":
        if data.payment_type is None:
            raise HTTPException(
                status_code=400, detail="Укажите формат оплаты частного ученика"
            )
        if data.payment_type == "private_group":
            if data.private_group_id is None:
                raise HTTPException(
                    status_code=400, detail="Выберите группу частных учеников"
                )
            private_group = (
                await session.execute(
                    select(Group).where(Group.id == data.private_group_id)
                )
            ).scalar_one_or_none()
            if not private_group:
                raise HTTPException(status_code=400, detail="Группа не найдена")
            if not _is_admin(current_user) and private_group.teacher_id != current_user.id:
                raise HTTPException(
                    status_code=403, detail="Вы не можете использовать чужую группу"
                )

    profile = await _load_profile(session, target.id)
    if profile is None:
        profile = StudentProfile(student_id=target.id)
        session.add(profile)

    profile.source_id = data.source_id
    profile.source_note = _clean(data.source_note)
    profile.category = data.category
    if data.category == "private":
        profile.private_basis = _clean(data.private_basis)
        profile.payment_type = data.payment_type
        profile.payment_note = _clean(data.payment_note)
        profile.private_group_id = (
            data.private_group_id if data.payment_type == "private_group" else None
        )
    else:
        # Для «моего студента» приватные условия не актуальны.
        profile.private_basis = None
        profile.payment_type = None
        profile.payment_note = None
        profile.private_group_id = None

    profile.updated_at = datetime.utcnow()
    await session.commit()

    profile = await _load_profile(session, target.id)
    log_event(
        "student_profile_updated",
        "обновлён профиль ученика",
        username=current_user.username,
        student_username=target.username,
        category=profile.category if profile else data.category,
        payment_type=profile.payment_type if profile else None,
    )
    return _profile_response(target, profile)
