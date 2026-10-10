import secrets
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

import uuid # Убедитесь, что uuid импортирован
from app.core.database import get_db
from app.api.deps import get_current_user, require_role
from app.models.models import Group, User
from pydantic import BaseModel, Field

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
    teacher_id: str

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
    student_id: uuid.UUID = Field(..., description="ID ученика, которого нужно добавить в группу")


@router.post("/{group_id}/students")
async def add_student_to_group(
    group_id: int,
    data: AddStudentDirectly,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher"))  # Только преподаватель группы
):
    """Прямое добавление ученика в группу преподавателем"""
    
    # 1. Проверяем, существует ли группа и принадлежит ли она этому учителю
    group_stmt = select(Group).options(selectinload(Group.students)).where(Group.id == group_id)
    group_result = await session.execute(group_stmt)
    group = group_result.scalar_one_or_none()

    if not group:
        raise HTTPException(status_code=404, detail="Группа не найдена")
    
    if group.teacher_id != current_user.id:
        raise HTTPException(status_code=403, detail="Вы не можете управлять чужой группой")

    # 2. Проверяем, существует ли такой пользователь (ученик)
    student_stmt = select(User).where(User.id == data.student_id)
    student_result = await session.execute(student_stmt)
    student = student_result.scalar_one_or_none()

    if not student:
        raise HTTPException(status_code=404, detail="Ученик не найден")

    # 3. Проверяем, не состоит ли он уже в группе
    if student in group.students:
        raise HTTPException(status_code=400, detail="Этот ученик уже состоит в группе")

    # 4. Добавляем ученика
    group.students.append(student)
    await session.commit()

    return {"message": f"Ученик '{student.username}' успешно добавлен в группу '{group.name}'"}


@router.get("/")
async def get_my_groups(
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Получение списка групп (для учителя — созданные им, для ученика — в которых он состоит)"""
    user_roles = [role.name for role in current_user.roles]

    if "teacher" in user_roles or "admin" in user_roles:
        stmt = select(Group).options(selectinload(Group.students)).where(Group.teacher_id == current_user.id)
    else:
        # Для ученика подгружаем группы через связь
        stmt = select(User).options(selectinload(User.groups)).where(User.id == current_user.id)
        result = await session.execute(stmt)
        user = result.scalar_one_or_none()
        return user.groups if user else []

    result = await session.execute(stmt)
    groups = result.scalars().all()
    return groups


