"""Схемы кабинета репетитора (MVP).

Набор статических справочников ниже используется и моделями, и API: значения пишутся
в БД строками (без отдельных enum-типов PostgreSQL), а Pydantic проверяет
входящие значения до обращения к базе.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

EXPIRED_POLICIES = ("warning_only", "block_deduction", "ignore_in_balance")
BALANCE_TYPES = ("individual", "group")
VALIDITY_TYPES = ("unlimited", "days", "months")
LESSON_TYPES = ("репетиторское", "нерепетиторское")
LESSON_STATUSES = (
    "запланировано",
    "проведено",
    "отменено",
    "неявка_поздняя_отмена",
)
ATTENDANCE_STATUSES = (
    "не отмечен",
    "был",
    "не был",
    "предупредил_уважительная_причина",
    "болеет",
)
HOMEWORK_STATUSES = ("задано", "сдано", "проверено")
DEFAULT_DEDUCTING_STATUSES = ["проведено", "неявка_поздняя_отмена"]

ExpiredPolicy = Literal["warning_only", "block_deduction", "ignore_in_balance"]
BalanceType = Literal["individual", "group"]
ValidityType = Literal["unlimited", "days", "months"]
LessonType = Literal["репетиторское", "нерепетиторское"]
LessonStatus = Literal["запланировано", "проведено", "отменено", "неявка_поздняя_отмена"]
AttendanceStatus = Literal[
    "не отмечен", "был", "не был", "предупредил_уважительная_причина", "болеет"
]
HomeworkStatus = Literal["задано", "сдано", "проверено"]


def validate_validity(validity_type: str, validity_value: Optional[int]) -> None:
    """Проверяет согласованность срока действия пакета."""
    if validity_type == "unlimited" and validity_value is not None:
        raise ValueError("для бессрочного пакета срок не задаётся")
    if validity_type in ("days", "months") and (
        validity_value is None or validity_value <= 0
    ):
        raise ValueError("для срока в днях/месяцах укажите положительное значение")


# ---------------------------------------------------------------------------
# Настройки и баланс
# ---------------------------------------------------------------------------

class TutorSettingsResponse(BaseModel):
    """Личные правила преподавателя (значения по умолчанию, если записи нет)."""

    model_config = ConfigDict(from_attributes=True)

    expired_payment_policy: ExpiredPolicy = "warning_only"
    deducting_statuses: list[LessonStatus] = Field(
        default_factory=lambda: list(DEFAULT_DEDUCTING_STATUSES)
    )


class TutorSettingsUpdate(BaseModel):
    """Частичное обновление правил преподавателя."""

    model_config = ConfigDict(extra="forbid")

    expired_payment_policy: Optional[ExpiredPolicy] = None
    deducting_statuses: Optional[list[LessonStatus]] = None

    @field_validator("deducting_statuses")
    @classmethod
    def _dedup_statuses(cls, statuses: Optional[list[LessonStatus]]) -> Optional[list[LessonStatus]]:
        if statuses is None:
            return None
        return list(dict.fromkeys(statuses))


class TutorBalance(BaseModel):
    """Динамический остаток: ``effective_paid - deducted``."""

    paid: int = 0
    effective_paid: int = 0
    deducted: int = 0
    remaining: int = 0
    debt: int = 0
    # Сколько занятий из оплаты уже недоступно по сроку (для предупреждения UI).
    expired_paid: int = 0


class TutorBalanceResponse(TutorBalance):
    """Ответ эндпоинтов баланса (плоская структура для карточек)."""


# ---------------------------------------------------------------------------
# Пакеты
# ---------------------------------------------------------------------------

class TutorPackageCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=150)
    balance_type: BalanceType
    lessons_count: int = Field(..., ge=1)
    package_price: Optional[float] = Field(None, ge=0)
    participant_price: Optional[float] = Field(None, ge=0)
    duration_minutes: Optional[int] = Field(None, ge=1)
    validity_type: ValidityType = "unlimited"
    validity_value: Optional[int] = None
    is_active: bool = True

    @model_validator(mode="after")
    def _check_validity(self):
        validate_validity(self.validity_type, self.validity_value)
        return self


class TutorPackageUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = Field(None, min_length=1, max_length=150)
    balance_type: Optional[BalanceType] = None
    lessons_count: Optional[int] = Field(None, ge=1)
    package_price: Optional[float] = Field(None, ge=0)
    participant_price: Optional[float] = Field(None, ge=0)
    duration_minutes: Optional[int] = Field(None, ge=1)
    validity_type: Optional[ValidityType] = None
    validity_value: Optional[int] = None
    is_active: Optional[bool] = None


class TutorPackageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    teacher_id: uuid.UUID
    name: str
    balance_type: str
    lessons_count: int
    package_price: Optional[float] = None
    participant_price: Optional[float] = None
    duration_minutes: Optional[int] = None
    validity_type: str
    validity_value: Optional[int] = None
    is_active: bool
    created_at: datetime
    updated_at: datetime


# ---------------------------------------------------------------------------
# Оплаты
# ---------------------------------------------------------------------------

class TutorPaymentCreate(BaseModel):
    """Оплата: ровно одна цель. Пакет подставляет число занятий/цену/срок."""

    model_config = ConfigDict(extra="forbid")

    student_id: Optional[uuid.UUID] = None
    group_id: Optional[int] = None
    package_id: Optional[uuid.UUID] = None
    paid_at: datetime = Field(default_factory=datetime.utcnow)
    lessons_count: Optional[int] = Field(None, ge=1)
    amount: Optional[float] = Field(None, ge=0)
    valid_until: Optional[datetime] = None
    comment: Optional[str] = None

    @model_validator(mode="after")
    def _check_target(self):
        if (self.student_id is None) == (self.group_id is None):
            raise ValueError("укажите ровно одну цель: ученика или группу")
        if self.package_id is None and self.lessons_count is None:
            raise ValueError("без пакета укажите количество оплаченных занятий")
        return self


class TutorPaymentUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    student_id: Optional[uuid.UUID] = None
    group_id: Optional[int] = None
    package_id: Optional[uuid.UUID] = None
    paid_at: Optional[datetime] = None
    lessons_count: Optional[int] = Field(None, ge=1)
    amount: Optional[float] = Field(None, ge=0)
    valid_until: Optional[datetime] = None
    comment: Optional[str] = None

    @model_validator(mode="after")
    def _check_target(self):
        if self.student_id is not None and self.group_id is not None:
            raise ValueError("оплата может иметь только одну цель")
        return self


class TutorPaymentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    teacher_id: uuid.UUID
    student_id: Optional[uuid.UUID] = None
    student_name: Optional[str] = None
    group_id: Optional[int] = None
    group_name: Optional[str] = None
    balance_type: Optional[str] = None
    package_id: Optional[uuid.UUID] = None
    package_name: Optional[str] = None
    paid_at: datetime
    lessons_count: int
    amount: Optional[float] = None
    valid_until: Optional[datetime] = None
    is_expired: bool = False
    comment: Optional[str] = None
    # Остаток цели на момент запроса, чтобы список/opTables не считали его сам.
    balance_remaining: Optional[int] = None
    created_at: datetime
    updated_at: datetime


# ---------------------------------------------------------------------------
# Занятия и посещаемость
# ---------------------------------------------------------------------------

class TutorLessonCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    student_id: Optional[uuid.UUID] = None
    group_id: Optional[int] = None
    starts_at: datetime
    duration_minutes: int = Field(60, ge=1)
    lesson_type: LessonType = "репетиторское"
    status: LessonStatus = "запланировано"
    topic: Optional[str] = Field(None, max_length=255)
    comment: Optional[str] = None

    @model_validator(mode="after")
    def _check_target(self):
        if (self.student_id is None) == (self.group_id is None):
            raise ValueError("укажите ровно одну цель: ученика или группу")
        return self


class TutorLessonUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    student_id: Optional[uuid.UUID] = None
    group_id: Optional[int] = None
    starts_at: Optional[datetime] = None
    duration_minutes: Optional[int] = Field(None, ge=1)
    lesson_type: Optional[LessonType] = None
    status: Optional[LessonStatus] = None
    topic: Optional[str] = Field(None, max_length=255)
    comment: Optional[str] = None

    scope: Optional[Literal["occurrence", "series"]] = None
    occurrence_start: Optional[datetime] = None

    @model_validator(mode="after")
    def _check_target(self):
        if self.student_id is not None and self.group_id is not None:
            raise ValueError("занятие может иметь только одну цель")
        return self


class TutorLessonResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    teacher_id: uuid.UUID
    student_id: Optional[uuid.UUID] = None
    student_name: Optional[str] = None
    group_id: Optional[int] = None
    group_name: Optional[str] = None
    balance_type: Optional[str] = None
    starts_at: datetime
    duration_minutes: int
    lesson_type: str
    status: str
    topic: Optional[str] = None
    comment: Optional[str] = None
    balance_remaining: Optional[int] = None
    created_at: datetime
    updated_at: datetime

    event_id: Optional[int] = None
    occurrence_start: Optional[datetime] = None
    recurrence_unit: Optional[str] = None


class TutorAttendanceItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    student_id: uuid.UUID
    attendance: str
    comment: Optional[str] = None


class TutorAttendanceBulkUpdate(BaseModel):
    """Частичное обновление отметок: не перечисленные записи не меняются."""

    model_config = ConfigDict(extra="forbid")

    items: list[TutorAttendanceItem] = Field(default_factory=list)

    @field_validator("items")
    @classmethod
    def _unique_items(cls, items: list[TutorAttendanceItem]) -> list[TutorAttendanceItem]:
        ids = [item.student_id for item in items]
        if len(set(ids)) != len(ids):
            raise ValueError("ученик может быть указан только один раз")
        return items


class TutorAttendanceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    teacher_id: uuid.UUID
    lesson_id: str
    student_id: Optional[uuid.UUID] = None
    student_username: Optional[str] = None
    attendance: str
    comment: Optional[str] = None
    created_at: datetime
    updated_at: datetime


# ---------------------------------------------------------------------------
# Домашние задания
# ---------------------------------------------------------------------------

class TutorHomeworkAttachmentResponse(BaseModel):
    id: uuid.UUID
    filename: str
    content_type: str
    size: int
    url: str


class TutorHomeworkCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    student_id: Optional[uuid.UUID] = None
    group_id: Optional[int] = None
    lesson_id: Optional[str] = None
    text: str = Field(..., min_length=1)
    assignment_id: Optional[int] = None
    due_at: Optional[datetime] = None
    status: HomeworkStatus = "задано"
    comment: Optional[str] = None
    # Deprecated: устаревшие поля обратной совместимости (клиент-форма), не используются.
    url: Optional[str] = Field(None, max_length=1000, exclude=True)
    variant_id: Optional[int] = Field(None, exclude=True)

    @model_validator(mode="after")
    def _check_target_and_refs(self):
        if self.student_id is not None and self.group_id is not None:
            raise ValueError("Нельзя указать и ученика, и группу")
        if not any((self.student_id, self.group_id, self.lesson_id)):
            raise ValueError("Укажите ученика, группу или занятие")
        return self


class TutorHomeworkUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    student_id: Optional[uuid.UUID] = None
    group_id: Optional[int] = None
    lesson_id: Optional[str] = None
    text: Optional[str] = Field(None, min_length=1)
    assignment_id: Optional[int] = None
    due_at: Optional[datetime] = None
    status: Optional[HomeworkStatus] = None
    comment: Optional[str] = None
    # Deprecated: устаревшие поля обратной совместимости (клиент-форма), не используются.
    url: Optional[str] = Field(None, max_length=1000, exclude=True)
    variant_id: Optional[int] = Field(None, exclude=True)

    @model_validator(mode="after")
    def _check_target_and_refs(self):
        if self.student_id is not None and self.group_id is not None:
            raise ValueError("Нельзя указать и ученика, и группу")
        return self


class TutorHomeworkResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int | str
    teacher_id: uuid.UUID
    student_id: Optional[uuid.UUID] = None
    student_name: Optional[str] = None
    group_id: Optional[int] = None
    group_name: Optional[str] = None
    lesson_id: Optional[str] = None
    lesson_title: Optional[str] = None
    text: str
    assignment_id: Optional[int] = None
    assignment_title: Optional[str] = None
    due_at: Optional[datetime] = None
    status: str
    comment: Optional[str] = None
    attachments: list[TutorHomeworkAttachmentResponse] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime

# ---------------------------------------------------------------------------
# Карточки ученика и группы
# ---------------------------------------------------------------------------

class TutorGroupMember(BaseModel):
    id: uuid.UUID
    username: str


class TutorStudentOverviewResponse(BaseModel):
    student_id: uuid.UUID
    student_username: str
    balance: TutorBalance
    lessons: list[TutorLessonResponse] = Field(default_factory=list)
    payments: list[TutorPaymentResponse] = Field(default_factory=list)
    homework: list[TutorHomeworkResponse] = Field(default_factory=list)
    attendance: list[TutorAttendanceResponse] = Field(default_factory=list)


class TutorGroupOverviewResponse(BaseModel):
    group_id: int
    group_name: str
    members: list[TutorGroupMember] = Field(default_factory=list)
    balance: TutorBalance
    lessons: list[TutorLessonResponse] = Field(default_factory=list)
    payments: list[TutorPaymentResponse] = Field(default_factory=list)
    homework: list[TutorHomeworkResponse] = Field(default_factory=list)
    attendance: list[TutorAttendanceResponse] = Field(default_factory=list)
