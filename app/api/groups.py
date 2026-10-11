import secrets
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

import uuid  # Убедитесь, что uuid импортирован
from app.core.database import get_db
from app.api.deps import get_current_user, require_role
from app.models.models import Group, User
from pydantic import BaseModel, Field, model_validator

router = APIRouter(prefix="/api/v1/groups", tags=["Groups"])

# --- Pydantic схемы для групп ---
class GroupCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=150, description="Название группы (например, 11 класс Информатика)")

class GroupJoin(BaseModel):
    invite_code: str = Field(..., min_length=4, max_length=20, description="Инвайт-код для вступления")

class GroupResponse(BaseModel):
    id: int
    name: str
    invite_code: str
    teacher_id: uuid.UUID

    class Config:
        from_attributes = True


class GroupStudent(BaseModel):
    """Ученик в составе группы (без sensitive-полей)."""
    id: uuid.UUID
    username: str

    class Config:
        from_attributes = True


class GroupDetailResponse(BaseModel):
    """Группа с полным списком учеников."""
    id: int
    name: str
    invite_code: str
    teacher_id: uuid.UUID
    students: List[GroupStudent] = []

    class Config:
        from_attributes = True


# --- Эндпоинты ---

@router.post("/", response_model=GroupResponse, status_code=status.HTTP_201_CREATED)
async def create_group(
    group_in: GroupCreate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher"))  # Создавать могут только учителя
):
    """Создание новой учебной группы преподавателем"""
    # Генерируем уникальный короткий инвайт-код (например: 8 символов)
    invite_code = secrets.token_urlsafe(6)

    new_group = Group(
        name=group_in.name,
        teacher_id=current_user.id,
        invite_code=invite_code
    )

    session.add(new_group)
    await session.commit()
    await session.refresh(new_group)

    return new_group


@router.post("/join")
async def join_group(
    join_data: GroupJoin,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)  # Любой авторизованный пользователь (ученик)
):
    """Присоединение к группе по инвайт-коду"""
    # Ищем группу по коду
    stmt = select(Group).options(selectinload(Group.students)).where(Group.invite_code == join_data.invite_code)
    result = await session.execute(stmt)
    group = result.scalar_one_or_none()

    if not group:
        raise HTTPException(status_code=404, detail="Группа с таким инвайт-кодом не найдена")

    # Проверяем, не состоит ли ученик уже в этой группе
    if current_user in group.students:
        raise HTTPException(status_code=400, detail="Вы уже состоите в этой группе")

    # Добавляем студента в группу
    group.students.append(current_user)
    await session.commit()

    return {"message": f"Вы успешно присоединились к группе '{group.name}'"}

class AddStudentDirectly(BaseModel):
    username: Optional[str] = Field(None, min_length=1, description="Логин ученика (приоритетный способ)")
    student_id: Optional[uuid.UUID] = Field(None, description="ID ученика (альтернатива username)")

    @model_validator(mode="after")
    def check_identifier(self):
        if not self.username and not self.student_id:
            raise ValueError("Укажите username или student_id")
        return self


@router.get("/{group_id}", response_model=GroupDetailResponse)
async def get_group_details(
    group_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Детали группы вместе со списком учеников.

    Доступ: владелец-учитель, админ или ученик — участник этой группы.
    """
    stmt = select(Group).options(selectinload(Group.students)).where(Group.id == group_id)
    group = (await session.execute(stmt)).scalar_one_or_none()
    if not group:
        raise HTTPException(status_code=404, detail="Группа не найдена")

    user_roles = [role.name for role in current_user.roles]
    is_owner = group.teacher_id == current_user.id
    is_admin = "admin" in user_roles

    # Состав группы доступен только преподавателю-владельцу и администратору.
    # Ученики видят лишь названия своих групп (GET /groups/), без списка участников.
    if not (is_owner or is_admin):
        raise HTTPException(status_code=403, detail="Состав группы доступен только преподавателю группы")

    return group


@router.post("/{group_id}/students")
async def add_student_to_group(
    group_id: int,
    data: AddStudentDirectly,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher"))  # Только преподаватель группы
):
    """
    Прямое добавление ученика в группу преподавателем.

    Ученика можно указать по `username` (удобно для учителя) или по `student_id`.
    """
    
    # 1. Проверяем, существует ли группа и принадлежит ли она этому учителю
    group_stmt = select(Group).options(selectinload(Group.students)).where(Group.id == group_id)
    group_result = await session.execute(group_stmt)
    group = group_result.scalar_one_or_none()

    if not group:
        raise HTTPException(status_code=404, detail="Группа не найдена")

    if group.teacher_id != current_user.id and "admin" not in [r.name for r in current_user.roles]:
        raise HTTPException(status_code=403, detail="Вы не можете управлять чужой группой")

    # 2. Ищем ученика — по username (приоритет) либо по id
    if data.username:
        student_stmt = select(User).where(User.username == data.username)
    else:
        student_stmt = select(User).where(User.id == data.student_id)
    student = (await session.execute(student_stmt)).scalar_one_or_none()

    if not student:
        raise HTTPException(status_code=404, detail="Ученик не найден")

    # 3. Проверяем, не состоит ли он уже в группе
    if student in group.students:
        raise HTTPException(status_code=400, detail="Этот ученик уже состоит в группе")

    # 4. Добавляем ученика
    group.students.append(student)
    await session.commit()

    return {"message": f"Ученик '{student.username}' успешно добавлен в группу '{group.name}'"}


@router.delete("/{group_id}/students/{student_id}")
async def remove_student_from_group(
    group_id: int,
    student_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Исключение ученика из группы (владелец группы или супер-администратор)."""
    group_stmt = select(Group).options(selectinload(Group.students)).where(Group.id == group_id)
    group = (await session.execute(group_stmt)).scalar_one_or_none()
    if not group:
        raise HTTPException(status_code=404, detail="Группа не найдена")

    if group.teacher_id != current_user.id and "admin" not in [r.name for r in current_user.roles]:
        raise HTTPException(status_code=403, detail="Вы не можете управлять чужой группой")

    student = next((s for s in group.students if s.id == student_id), None)
    if not student:
        raise HTTPException(status_code=404, detail="Этот ученик не состоит в группе")

    group.students.remove(student)
    await session.commit()

    return {"message": f"Ученик '{student.username}' исключён из группы '{group.name}'"}


class GroupUpdate(BaseModel):
    name: str = Field(..., min_length=1, max_length=150, description="Новое название группы")


@router.patch("/{group_id}", response_model=GroupResponse)
async def update_group(
    group_id: int,
    data: GroupUpdate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Переименование группы (владелец или супер-администратор)."""
    group = (await session.execute(select(Group).where(Group.id == group_id))).scalar_one_or_none()
    if not group:
        raise HTTPException(status_code=404, detail="Группа не найдена")

    if group.teacher_id != current_user.id and "admin" not in [r.name for r in current_user.roles]:
        raise HTTPException(status_code=403, detail="Вы не можете управлять чужой группой")

    group.name = data.name
    await session.commit()
    await session.refresh(group)
    return group


@router.delete("/{group_id}")
async def delete_group(
    group_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """
    Удаление группы (владелец или супер-администратор).

    Каскадно удаляются членство учеников и назначения этой группы;
    история попыток сохраняется (у попыток обнуляется `assignment_id`).
    """
    group = (await session.execute(select(Group).where(Group.id == group_id))).scalar_one_or_none()
    if not group:
        raise HTTPException(status_code=404, detail="Группа не найдена")

    if group.teacher_id != current_user.id and "admin" not in [r.name for r in current_user.roles]:
        raise HTTPException(status_code=403, detail="Вы не можете управлять чужой группой")

    name = group.name
    await session.execute(delete(Group).where(Group.id == group_id))
    await session.commit()
    return {"message": f"Группа '{name}' удалена", "deleted": True, "group_id": group_id}


@router.get("/", response_model=List[GroupResponse])
async def get_my_groups(
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Получение списка групп (для учителя — созданные им, для ученика — в которых он состоит)"""
    user_roles = [role.name for role in current_user.roles]

    if "teacher" in user_roles or "admin" in user_roles:
        stmt = select(Group).options(selectinload(Group.students)).where(Group.teacher_id == current_user.id)
        result = await session.execute(stmt)
        return result.scalars().all()
    else:
        # Для ученика подгружаем группы через связь
        stmt = select(User).options(selectinload(User.groups)).where(User.id == current_user.id)
        result = await session.execute(stmt)
        user = result.scalar_one_or_none()
        return user.groups if user else []


