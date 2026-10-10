import uuid
from datetime import datetime
from pydantic import BaseModel, EmailStr, Field


class RoleResponse(BaseModel):
    id: int
    name: str

    class Config:
        from_attributes = True


# Схема для регистрации пользователя
class UserCreate(BaseModel):
    username: str = Field(..., min_length=3, max_length=100, description="Логин или email пользователя")
    password: str = Field(..., min_length=6, max_length=100, description="Пароль (минимум 6 символов)")
    role: str = Field(default="student", description="Начальная роль: 'student' или 'teacher'")


# Схема для логина (форма отправки данных)
class UserLogin(BaseModel):
    username: str
    password: str


# Схема для ответа с информацией о пользователе (без пароля!)
class UserResponse(BaseModel):
    id: uuid.UUID
    username: str
    is_active: bool
    created_at: datetime
    roles: list[RoleResponse] = []

    class Config:
        from_attributes = True


# Схема для JWT токена аутентификации
class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class TokenData(BaseModel):
    username: str | None = None