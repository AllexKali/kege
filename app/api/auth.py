from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.core.security import verify_password, create_access_token, get_password_hash
from app.models.models import User
from app.schemas.user import Token, UserResponse, ChangePassword
from app.api.deps import get_current_user

# Импортируем get_current_user (путь может отличаться в зависимости от структуры вашего проекта)
from app.api.deps import get_current_user  # <-- Убедитесь, что путь правильный, либо объявите её ниже

router = APIRouter(prefix="/api/v1/auth", tags=["Auth"])
router = APIRouter(prefix="/api/v1/auth", tags=["Auth"])

@router.post("/login", response_model=Token)
async def login(
    form_data: OAuth2PasswordRequestForm = Depends(),
    session: AsyncSession = Depends(get_db)
):
    """Вход в систему для всех типов пользователей"""
    stmt = select(User).options(selectinload(User.roles)).where(User.username == form_data.username)
    result = await session.execute(stmt)
    user = result.scalar_one_or_none()

    if not user or not verify_password(form_data.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Неверный логин или пароль",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Учетная запись деактивирована")

    access_token = create_access_token(data={"sub": user.username})
    return {"access_token": access_token, "token_type": "bearer"}


@router.get("/me", response_model=UserResponse)
async def get_my_profile(current_user: User = Depends(get_current_user)):
    """Получение информации о текущем залогиненном пользователе"""
    return current_user


@router.post("/change-password")
async def change_password(
    data: ChangePassword,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Смена собственного пароля (нужно знать текущий пароль)."""
    if not verify_password(data.old_password, current_user.password_hash):
        raise HTTPException(status_code=400, detail="Неверный текущий пароль")

    current_user.password_hash = get_password_hash(data.new_password)
    # Ученик сменил пароль сам — изначальный пароль больше не хранится
    current_user.initial_password = None
    await session.commit()
    return {"message": "Пароль успешно изменён"}