"""Схемы кабинета репетитора: источники и профиль ученика."""
import uuid
from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field


StudentCategory = Literal["regular", "private"]
StudentPaymentType = Literal["per_lesson", "subscription", "private_group"]


class StudentSourceCreate(BaseModel):
    """Новый источник ученика (школа, рекомендация, площадка и т.п.)."""

    name: str = Field(..., min_length=1, max_length=150, description="Название источника")
    note: Optional[str] = Field(None, max_length=1000, description="Комментарий к источнику")


class StudentSourceResponse(BaseModel):
    id: int
    name: str
    note: Optional[str] = None
    created_by_id: Optional[uuid.UUID] = None
    created_at: datetime

    class Config:
        from_attributes = True


class StudentProfileUpdate(BaseModel):
    """Полное обновление профиля ученика в кабинете репетитора."""

    source_id: Optional[int] = Field(None, ge=1, description="ID источника, откуда пришёл ученик")
    source_note: Optional[str] = Field(
        None, max_length=255, description="Уточнение об источнике (например, школа и класс)"
    )
    category: StudentCategory = Field(
        "regular", description="regular — «мой студент», private — частный ученик"
    )
    private_basis: Optional[str] = Field(
        None, max_length=500, description="На каком основании занимаемся (для частного ученика)"
    )
    payment_type: Optional[StudentPaymentType] = Field(
        None,
        description="Формат оплаты частного ученика: per_lesson / subscription / private_group",
    )
    payment_note: Optional[str] = Field(
        None, max_length=500, description="Условия оплаты, стоимость, размер абонемента"
    )
    private_group_id: Optional[int] = Field(
        None, ge=1, description="Группа частных учеников (если payment_type=private_group)"
    )


class StudentProfileResponse(BaseModel):
    student_id: uuid.UUID
    username: str
    source_id: Optional[int] = None
    source: Optional[StudentSourceResponse] = None
    source_note: Optional[str] = None
    category: StudentCategory = "regular"
    private_basis: Optional[str] = None
    payment_type: Optional[StudentPaymentType] = None
    payment_note: Optional[str] = None
    private_group_id: Optional[int] = None
    private_group_name: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
