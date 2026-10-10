from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.core.database import get_db
from app.core.security import get_password_hash
from app.models.models import User, Role
from app.schemas.user import UserCreate, UserResponse
from app.api.deps import require_role

router = APIRouter(prefix="/api/v1/users", tags=["Users"])

@router.post("/", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def create_user(
    user_in: UserCreate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher"))  # Создавать могут только учителя или админы
):
    """Создание нового пользователя (ученика или другого учителя) учителем/админом"""
    
    # Проверяем, существует ли уже такой юзернейм
    existing_user = await session.execute(select(User).where(User.username == user_in.username))
    if existing_user.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="Пользователь с таким именем уже существует")

    # Ищем запрашиваемую роль в базе (например, 'student')
    role_result = await session.execute(select(Role).where(Role.name == user_in.role))
    role = role_result.scalar_one_or_none()
    if not role:
        raise HTTPException(status_code=400, detail=f"Роль '{user_in.role}' не найдена в системе")

    # Создаем нового пользователя
    new_user = User(
        username=user_in.username,
        password_hash=get_password_hash(user_in.password),
        is_active=True
    )
    new_user.roles.append(role)

    session.add(new_user)
    await session.commit()
    await session.refresh(new_user)

    return new_user