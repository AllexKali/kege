"""Схемы ручной проверки Части 2 (ТЗ, разделы 10, 14).

Экран проверки присылает баллы по критериям и журнал замечаний; схема
``ReviewSaveIn`` описывает полное состояние черновика, а ``ReviewOut`` —
ответ для преподавателя и (после завершения) для ученика.

Позиции фрагмента замечания — полуинтервал ``[start, end)`` в тексте подполя
ответа, ``quote`` — сохранённая цитата (чтобы замечание не «съезжало» при
правке ответа).
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.rubric import RubricResponse
from app.schemas.submission import AttachmentOut


class CriterionScoreIn(BaseModel):
    """Баллы по одному критерию рубрики."""

    model_config = ConfigDict(extra="forbid")

    criterion_id: Optional[uuid.UUID] = Field(None, description="ID критерия рубрики")
    criterion_code: Optional[str] = Field(None, max_length=16)
    criterion_title: Optional[str] = Field(None, max_length=255)
    max_points: float = Field(0.0, ge=0, description="Максимум критерия на момент проверки")
    points: float = Field(0.0, ge=0, description="Выставлено баллов")
    # Отмеченные элементы эталона (checklist): индексы в `elements` критерия.
    # Баллы при этом считает фронтенд по шкале, а здесь храним, что именно отмечено.
    checked_elements: list[int] = Field(
        default_factory=list, description="Индексы отмеченных элементов эталона (checklist)"
    )


class AnnotationIn(BaseModel):
    """Комментарий к фрагменту и/или снятие баллов."""

    model_config = ConfigDict(extra="forbid")

    id: Optional[uuid.UUID] = Field(None, description="ID существующего замечания при обновлении")
    version: Optional[int] = Field(None, ge=1, description="Версия проверки")
    criterion_id: Optional[uuid.UUID] = Field(None, description="Критерий снятия баллов")
    criterion_title: Optional[str] = Field(None, max_length=255)
    element_index: Optional[int] = Field(None, ge=0, description="Индекс элемента эталона")
    element_label: Optional[str] = Field(None, max_length=500)
    points_delta: float = Field(0.0, ge=0, description="Сколько баллов снято")
    reason: Optional[str] = Field(None, description="Причина снятия баллов")
    comment: Optional[str] = Field(None, description="Комментарий учителя к фрагменту")
    field: Optional[str] = Field(None, max_length=255, description="Подпись подполя ответа")
    start: Optional[int] = Field(None, ge=0, description="Начало фрагмента в тексте подполя")
    end: Optional[int] = Field(None, ge=0, description="Конец фрагмента (не включительно)")
    quote: Optional[str] = Field(None, description="Сохранённая цитата фрагмента")
    # Клиент может прислать этот флаг для цитаты, которая устарела после
    # редактирования ответа.  Сервер также принимает такие цитаты по
    # нормализованному сравнению текста.
    quote_stale: bool = False
    # Привязка к изображению-вложению ответа (рамка в нормализованных координатах).
    attachment_id: Optional[uuid.UUID] = Field(None, description="ID вложения-изображения ответа")
    image_x: Optional[float] = Field(None, ge=0, le=1, description="Левый край рамки (0..1)")
    image_y: Optional[float] = Field(None, ge=0, le=1, description="Верхний край рамки (0..1)")
    image_width: Optional[float] = Field(None, gt=0, le=1, description="Ширина рамки (0..1)")
    image_height: Optional[float] = Field(None, gt=0, le=1, description="Высота рамки (0..1)")


class ReviewSaveIn(BaseModel):
    """Черновик проверки целиком: комментарий, баллы по критериям, замечания."""

    model_config = ConfigDict(extra="forbid")

    comment: Optional[str] = Field(None, description="Общий комментарий преподавателя")
    criterion_scores: list[CriterionScoreIn] = Field(default_factory=list)
    # Отсутствие поля означает «не менять журнал». Пустой список — явная очистка.
    annotations: Optional[list[AnnotationIn]] = None
    # Для короткого ответа без рубрики преподаватель может изменить
    # автоматический результат после просмотра комментария/файла/кода.
    answer_status: Optional[Literal["correct", "partial", "incorrect"]] = None
    answer_points: Optional[float] = Field(None, ge=0)
    allow_mismatch: bool = False
    version: Optional[int] = Field(None, ge=1, description="Версия состояния проверки")


class ReviewCompleteIn(BaseModel):
    """Завершение проверки: сохранить черновик и зафиксировать итог."""

    model_config = ConfigDict(extra="forbid")

    comment: Optional[str] = None
    criterion_scores: list[CriterionScoreIn] = Field(default_factory=list)
    annotations: Optional[list[AnnotationIn]] = None
    allow_mismatch: bool = False


class CriterionScoreOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    criterion_id: Optional[uuid.UUID] = None
    criterion_code: Optional[str] = None
    criterion_title: Optional[str] = None
    max_points: float = 0.0
    points: float = 0.0
    checked_elements: list[int] = Field(default_factory=list)
    deducted: float = 0.0
    reconciled: bool = True


class AnnotationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    criterion_id: Optional[uuid.UUID] = None
    criterion_title: Optional[str] = None
    element_index: Optional[int] = None
    element_label: Optional[str] = None
    points_delta: float = 0.0
    reason: Optional[str] = None
    comment: Optional[str] = None
    field: Optional[str] = None
    start: Optional[int] = None
    end: Optional[int] = None
    quote: Optional[str] = None
    quote_stale: bool = False
    attachment_id: Optional[uuid.UUID] = None
    image_x: Optional[float] = None
    image_y: Optional[float] = None
    image_width: Optional[float] = None
    image_height: Optional[float] = None
    # Актуальная версия родительской проверки после CRUD операции.
    version: Optional[int] = None
    review_version: Optional[int] = None


class ReviewOut(BaseModel):
    """Проверка ответа: состояние, баллы по критериям и журнал замечаний."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    status: str = "draft"
    total_score: Optional[float] = None
    comment: Optional[str] = None
    reviewer_id: Optional[uuid.UUID] = None
    completed_at: Optional[datetime] = None
    reopen_count: int = 0
    version: int = 1
    criterion_scores: list[CriterionScoreOut] = Field(default_factory=list)
    annotations: list[AnnotationOut] = Field(default_factory=list)
    events: list["ReviewEventOut"] = Field(default_factory=list)


class ReviewQueueItem(BaseModel):
    """Строка очереди проверки (ТЗ, раздел 10.1)."""

    answer_id: uuid.UUID
    attempt_id: uuid.UUID
    assignment_id: Optional[int] = None
    test_template_id: int
    variant_title: Optional[str] = None
    student_id: uuid.UUID
    student_username: Optional[str] = None
    group_id: Optional[int] = None
    group_name: Optional[str] = None
    task_id: uuid.UUID
    task_number: int
    order: int
    part: int = 2
    subject: Optional[str] = None
    max_score: float = 0
    answered_at: Optional[datetime] = None
    submitted_at: Optional[datetime] = None
    # none — ещё не проверялся, draft — есть черновик, done — проверен.
    review_status: str = "none"
    # Дополнительные каналы сдачи (docs/student-submissions.md, §6.4).
    has_attachments: bool = False
    has_code: bool = False
    has_comment: bool = False
    waiting_hours: int = 0


class ReviewQueueResponse(BaseModel):
    total: int
    pending: int
    reviewed: int
    pending_part2: int = 0
    reviewed_part2: int = 0
    part1_comments: int = 0
    items: list[ReviewQueueItem] = Field(default_factory=list)


class ReviewTaskInfo(BaseModel):
    """Условие, ключ и авторское решение для экрана проверки."""

    task_id: uuid.UUID
    order: int
    number: int
    part: int
    exam_number: Optional[int] = None
    answer_type: str = "extended"
    answer_spec: Optional[dict] = None
    text: str = ""
    key: Optional[str] = None
    solve_text: Optional[str] = None
    stimulus: Optional[dict] = None
    files: list[dict] = Field(default_factory=list)
    max_score: float = 0


class ReviewAnswerInfo(BaseModel):
    """Ответ ученика для экрана проверки."""

    payload: Optional[dict] = None
    user_answer: Optional[str] = None
    answered_at: Optional[datetime] = None
    # Дополнительные каналы сдачи (docs/student-submissions.md, §6.5).
    comment: Optional[str] = None
    code: Optional[str] = None
    code_language: Optional[str] = None
    attachments: list[AttachmentOut] = Field(default_factory=list)
    status: str = "incorrect"
    points: float = 0.0
    max_points: float = 0.0


class ReviewDetailResponse(BaseModel):
    """Полное состояние экрана проверки (ТЗ, раздел 10.2)."""

    answer_id: uuid.UUID
    attempt_id: uuid.UUID
    assignment_id: Optional[int] = None
    test_template_id: int
    variant_title: Optional[str] = None
    student_id: uuid.UUID
    student_username: Optional[str] = None
    show_review: bool = True
    task: ReviewTaskInfo
    answer: ReviewAnswerInfo
    rubric: RubricResponse
    review: Optional[ReviewOut] = None


class ReviewEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    event_type: str
    actor_id: Optional[uuid.UUID] = None
    actor_username: Optional[str] = None
    annotation_id: Optional[uuid.UUID] = None
    payload: Optional[dict] = None
    details: Optional[dict] = None
    created_at: datetime


class ReviewHistoryResponse(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[ReviewEventOut] = Field(default_factory=list)


class ReviewVersionIn(BaseModel):
    version: Optional[int] = Field(None, ge=1)


class ReviewQueueFilters(BaseModel):
    """Фильтры очереди проверки (только для документации)."""

    group_id: Optional[int] = None
    assignment_id: Optional[int] = None
    test_template_id: Optional[int] = None
    student_id: Optional[uuid.UUID] = None
    task_number: Optional[int] = None
    subject: Optional[str] = None
    only_pending: bool = True
    review_state: Optional[Literal["active", "done", "all"]] = None
