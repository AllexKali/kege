import uuid
from datetime import datetime
from typing import Optional
from pydantic import BaseModel, EmailStr, Field


class RoleResponse(BaseModel):
    id: int
    name: str

    class Config:
        from_attributes = True


# Схема для регистрации пользователя
class PasswordPolicy(BaseModel):
    length: int = Field(10, ge=6, le=64, description="Длина пароля")
    digits: bool = Field(True, description="Использовать цифры")
    lowercase: bool = Field(True, description="Использовать строчные буквы")
    uppercase: bool = Field(True, description="Использовать заглавные буквы")
    symbols: bool = Field(False, description="Использовать спецсимволы")


class UserCreate(BaseModel):
    username: str = Field(..., min_length=3, max_length=100, description="Логин или email пользователя")
    password: Optional[str] = Field(None, min_length=6, max_length=100, description="Пароль (минимум 6 символов)")
    role: str = Field(default="student", description="Начальная роль: 'student' или 'teacher'")
    generate_password: bool = Field(False, description="Сгенерировать пароль автоматически")
    password_policy: Optional[PasswordPolicy] = Field(None, description="Критерии генерации пароля")
    subjects: Optional[list[str]] = Field(
        None,
        description=(
            "Коды предметов учителя (только для роли 'teacher'). Если не заданы — "
            "назначается информатика (обратная совместимость). Пустой список — без предметов."
        ),
    )


class SubjectResponse(BaseModel):
    """Предмет в справочнике (код и человекочитаемое название)."""

    code: str
    name: str
    is_active: bool = True


class UserSubjectsUpdate(BaseModel):
    """Полный список предметов учителя (замена, не дополнение)."""

    subjects: list[str] = Field(default_factory=list, description="Коды предметов учителя")


class UserSubjectsResponse(BaseModel):
    user_id: uuid.UUID
    subjects: list[str] = Field(default_factory=list)


class BulkStudent(BaseModel):
    username: str = Field(..., min_length=3, max_length=100, description="Логин ученика")
    password: Optional[str] = Field(None, min_length=6, max_length=100, description="Пароль ученика (иначе генерируется)")


class BulkCreateStudents(BaseModel):
    students: list[BulkStudent] = Field(..., min_length=1, description="Список учеников для создания")
    role: str = Field(default="student", description="Роль создаваемых пользователей")
    generate_password: bool = Field(True, description="Генерировать пароль, если он не задан")
    password_policy: Optional[PasswordPolicy] = Field(None, description="Критерии генерации пароля")


class BulkCreatedItem(BaseModel):
    id: uuid.UUID
    username: str
    role: str
    password: Optional[str] = Field(None, description="Пароль в открытом виде (чтобы передать ученику)")


class BulkCreateResponse(BaseModel):
    created_count: int
    items: list[BulkCreatedItem]


class CreatedUserResponse(BaseModel):
    """Ответ на создание пользователя: содержит пароль, чтобы учитель мог его передать."""

    id: uuid.UUID
    username: str
    is_active: bool
    roles: list["RoleResponse"] = []
    password: Optional[str] = Field(None, description="Пароль в открытом виде — только в ответе на создание/сброс, один раз")

    class Config:
        from_attributes = True


class UserUpdate(BaseModel):
    role: Optional[str] = Field(None, description="Новая роль: student / teacher / admin")
    is_active: Optional[bool] = Field(None, description="Активировать или заблокировать аккаунт")
    password: Optional[str] = Field(None, min_length=6, max_length=100, description="Новый пароль (сброс)")


class ChangePassword(BaseModel):
    old_password: str = Field(..., description="Текущий пароль")
    new_password: str = Field(..., min_length=6, max_length=100, description="Новый пароль")


class StudentCredentials(BaseModel):
    id: uuid.UUID
    username: str
    is_active: bool
    must_change_password: bool = Field(
        False, description="Пароль выдал учитель и ученик ещё не сменил его сам"
    )


class StudentCredentialsList(BaseModel):
    total: int
    items: list[StudentCredentials]


class UserUpdate(BaseModel):
    role: Optional[str] = Field(None, description="Новая роль: student / teacher / admin")
    is_active: Optional[bool] = Field(None, description="Активировать или заблокировать аккаунт")
    password: Optional[str] = Field(None, min_length=6, max_length=100, description="Новый пароль (сброс)")


class ChangePassword(BaseModel):
    old_password: str = Field(..., description="Текущий пароль")
    new_password: str = Field(..., min_length=6, max_length=100, description="Новый пароль")


# Схема для логина (форма отправки данных)
class UserLogin(BaseModel):
    username: str
    password: str


# Схема для ответа с информацией о пользователе (без пароля!)
class UserResponse(BaseModel):
    id: uuid.UUID
    username: str
    is_active: bool
    must_change_password: bool = False
    created_at: datetime
    roles: list[RoleResponse] = []
    subjects: list[str] = Field(default_factory=list, description="Предметы учителя")

    class Config:
        from_attributes = True


# Схема для JWT токена аутентификации
class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserListResponse(BaseModel):
    total: int
    items: list[UserResponse]


class TokenData(BaseModel):
    username: str | None = None