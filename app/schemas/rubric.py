"""Схемы рубрик заданий Части 2 (ТЗ, разделы 9.2, 16).

Рубрика описывает, как преподаватель вручную проверяет развёрнутый ответ:
критерии с элементами эталона и шкалой (``checklist``) либо снятием баллов с
максимума за замечания (``deduction``). Схемы валидируются Pydantic при
сохранении через ``PUT /api/v1/tasks/{id}/rubric``; сообщения об ошибках
показываются преподавателю.

Сумма ``max_points`` критериев должна совпадать с ``max_score`` задания
(ТЗ, раздел 9.2 «сумма = max_score»).
"""
from __future__ import annotations

import uuid
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class RubricElement(BaseModel):
    """Элемент эталона критерия (``checklist``)."""

    model_config = ConfigDict(extra="forbid")

    label: str = Field(..., min_length=1, max_length=500, description="Эталонный элемент")
    accepted: list[str] = Field(
        default_factory=list,
        description="Допустимые формулировки (синонимы), если элемент можно назвать иначе",
    )


class RubricCriterionIn(BaseModel):
    """Один критерий рубрики."""

    model_config = ConfigDict(extra="forbid")

    # ID критерия в БД (нужен экрану проверки Части 2; при сохранении игнорируется).
    id: Optional[uuid.UUID] = None
    code: Optional[str] = Field(None, max_length=16, description="Код критерия из демо (24.1, 25.2)")
    title: str = Field(..., min_length=1, max_length=255, description="Название критерия")
    max_points: float = Field(..., gt=0, description="Максимум баллов по критерию")
    mode: Literal["checklist", "deduction"] = Field(
        "checklist",
        description="checklist — отметки элементов и шкала; deduction — снятие баллов с максимума",
    )
    elements: list[RubricElement] = Field(default_factory=list)
    # Ключи — строки (JSON-объект), значения — баллы за такое число верных элементов.
    scale: dict[str, float] = Field(default_factory=dict)
    cancel_on_wrong: bool = Field(
        False, description="Не засчитывать элемент, если рядом есть неверная позиция"
    )
    penalty: Optional[dict] = Field(
        None, description="Штрафы: {'wrong_extra': -1, 'wrong_extra_max': 0, 'threshold': 2}"
    )
    notes: Optional[str] = Field(None, description="Пояснение для эксперта")

    @field_validator("scale")
    @classmethod
    def _validate_scale_keys(cls, value: dict[str, float]) -> dict[str, float]:
        for key, points in value.items():
            try:
                count = int(key)
            except (TypeError, ValueError):
                raise ValueError(f"ключ шкалы «{key}» должен быть целым числом верных элементов")
            if count < 0:
                raise ValueError("число верных элементов в шкале не может быть отрицательным")
            if points < 0:
                raise ValueError("баллы в шкале не могут быть отрицательными")
        return value


class RubricIn(BaseModel):
    """Рубрика задания целиком (без служебных полей)."""

    model_config = ConfigDict(extra="forbid")

    reference_answer: Optional[str] = Field(None, description="Эталонный ответ (Markdown)")
    guidance: Optional[str] = Field(None, description="Указания по оцениванию")
    typical_reasons: list[str] = Field(
        default_factory=list, description="Типовые причины снятия баллов (заготовки)"
    )
    criteria: list[RubricCriterionIn] = Field(default_factory=list)


class RubricResponse(RubricIn):
    """Рубрика задания для чтения (плюс служебные поля)."""

    task_id: Optional[str] = None
    subject: Optional[str] = None
    max_score: Optional[float] = None
    # False, если рубрика ещё не заведена (критериев нет) — редактор создаёт пустую.
    exists: bool = True


def rubric_total_points(criteria: list[RubricCriterionIn]) -> float:
    """Сумма ``max_points`` критериев."""
    return float(sum(criterion.max_points for criterion in criteria))


def validate_rubric(data: RubricIn, task_max_score: Optional[float]) -> list[str]:
    """Проверяет рубрику целиком. Возвращает список понятных сообщений (пусто — ок)."""
    errors: list[str] = []

    if not data.criteria:
        errors.append("rubric: добавьте хотя бы один критерий")

    for index, criterion in enumerate(data.criteria, start=1):
        label = criterion.code or criterion.title or f"#{index}"
        if criterion.mode == "checklist":
            if not criterion.elements:
                errors.append(f"rubric.{label}: для режима checklist добавьте элементы эталона")
            if not criterion.scale:
                errors.append(f"rubric.{label}: для режима checklist задайте шкалу баллов")
            for key, points in criterion.scale.items():
                if points > criterion.max_points:
                    errors.append(
                        f"rubric.{label}: баллы в шкале ({key} → {points}) "
                        f"превышают максимум критерия {criterion.max_points}"
                    )
        # penalty проверяем мягко: свободная структура, ключи читает фронтенд.

    total = rubric_total_points(data.criteria)
    if data.criteria and total <= 0:
        errors.append("rubric: сумма баллов критериев должна быть больше нуля")
    if task_max_score is not None and data.criteria and abs(total - float(task_max_score)) > 1e-6:
        errors.append(
            f"rubric: сумма баллов критериев ({total:g}) "
            f"должна совпадать с максимумом задания ({task_max_score:g})"
        )

    return errors


def rubric_to_storage(data: RubricIn) -> dict[str, Any]:
    """Преобразует рубрику в простые структуры для сохранения в JSONB/таблицы."""
    return {
        "reference_answer": data.reference_answer,
        "guidance": data.guidance,
        "typical_reasons": data.typical_reasons,
        "criteria": [criterion.model_dump() for criterion in data.criteria],
    }
