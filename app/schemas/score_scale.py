"""Схемы шкалы перевода баллов (ТЗ, разделы 4.2, 13, 18.5).

Шкала перевода задаёт для предмета и года соответствие «первичный балл →
тестовый балл». Настраивается целиком через ``PUT /api/v1/score-scales``:
переданный набор строк полностью заменяет прежний для пары (``subject``,
``year``). Максимум первичного балла задаётся здесь же (``max_primary_score``):
если поле не передано, используется значение из профиля предмета. Валидация —
Pydantic: баллы в диапазонах, первичные баллы уникальны, тестовый балл не
убывает с ростом первичного.
"""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ScoreScaleRow(BaseModel):
    """Одна пара «первичный балл → тестовый балл»."""

    model_config = ConfigDict(extra="forbid")

    primary_score: int = Field(..., ge=0, le=1000, description="Первичный балл")
    test_score: int = Field(..., ge=0, le=100, description="Тестовый балл (0..100)")


class ScoreScaleIn(BaseModel):
    """Шкала перевода предмета и года целиком (полная замена)."""

    model_config = ConfigDict(extra="forbid")

    subject: str = Field(..., min_length=1, max_length=50, description="Код предмета")
    year: int = Field(..., ge=2000, le=2100, description="Год экзамена")
    max_primary_score: Optional[int] = Field(
        None,
        ge=0,
        le=1000,
        description=(
            "Максимум первичного балла для этой шкалы. None — использовать "
            "максимум из профиля предмета"
        ),
    )
    rows: list[ScoreScaleRow] = Field(
        default_factory=list, description="Пары «первичный → тестовый» (пусто — очистить шкалу)"
    )

    @field_validator("rows")
    @classmethod
    def _validate_rows(cls, rows: list[ScoreScaleRow]) -> list[ScoreScaleRow]:
        primaries = [row.primary_score for row in rows]
        if len(set(primaries)) != len(primaries):
            raise ValueError("первичные баллы в шкале не должны повторяться")
        ordered = sorted(rows, key=lambda row: row.primary_score)
        previous: Optional[int] = None
        for row in ordered:
            if previous is not None and row.test_score < previous:
                raise ValueError(
                    "тестовый балл не должен уменьшаться с ростом первичного балла"
                )
            previous = row.test_score
        return ordered


class ScoreScaleOut(BaseModel):
    """Шкала перевода предмета и года."""

    subject: str
    year: int
    # Максимум первичного балла из настроек шкалы или профиля предмета.
    max_primary_score: Optional[int] = None
    rows: list[ScoreScaleRow] = Field(default_factory=list)


class ScoreScaleConvertOut(BaseModel):
    """Результат перевода одного первичного балла в тестовый."""

    subject: str
    year: int
    primary_score: int
    # Тестовый балл или None, если шкала не задана.
    test_score: Optional[int] = None