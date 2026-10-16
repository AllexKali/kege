"""Схемы ответа (``answer_spec``) и конфигурации проверки (``scoring_config``).

Типы ответов — общие для всех предметов и выбираются по имени (ядро не
ветвится по коду предмета, ТЗ раздел 4.1). Схемы используются при сохранении
задания в конструкторе: сообщения об ошибках показываются преподавателю
(ТЗ раздел 16).

``answer_spec`` описывает входные данные виджета (метки, варианты, ключ), а
``scoring_config`` — стратегию автоматической проверки из реестра
``app.core.grading`` плюс её параметры.
"""
from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.core.grading import strategy_names


class MatchingSpec(BaseModel):
    """Таблица «буква → выпадающий список цифр» (ист. 1, 3, 5, 7; общ. 3, 6, 13, 15)."""

    model_config = ConfigDict(extra="forbid")

    rows: list[str] = Field(..., min_length=1, description="Метки строк (А, Б, В…)")
    options: list[str] = Field(..., min_length=1, description="Пронумерованный список вариантов")
    key: str = Field(..., min_length=1, description="Строка цифр — правильная позиционная комбинация")
    allow_repeats: bool = Field(False, description="Разрешены ли повторы цифр (в обществознании — да)")


class GapTableSpec(BaseModel):
    """Таблица условия с выпадающими списками из общего перечня (ист. 4)."""

    model_config = ConfigDict(extra="forbid")

    cells: list[str] = Field(..., min_length=1, description="Метки пропусков")
    options: list[str] = Field(..., min_length=1, description="Общий перечень вариантов")
    key: str = Field(..., min_length=1, description="Строка цифр — правильная комбинация")


class SequenceOrderSpec(BaseModel):
    """Установление последовательности (ист. 2): перетаскивание или ввод цифр."""

    model_config = ConfigDict(extra="forbid")

    items: list[str] = Field(..., min_length=1, description="Элементы для упорядочивания")
    key: str = Field(..., min_length=1, description="Правильный порядок (цифры)")


class MultiSelectSpec(BaseModel):
    """Выбор нескольких верных вариантов из списка (ист. 6, 12; общ. 1, 2, 4…)."""

    model_config = ConfigDict(extra="forbid")

    options: list[str] = Field(..., min_length=1, description="Список вариантов")
    key: str = Field(..., min_length=1, description="Правильные варианты (строка цифр)")
    reveal_count: bool = Field(
        False, description="Показывать ученику число верных ответов (по умолчанию нет)"
    )


class ShortTextSpec(BaseModel):
    """Короткий текстовый ответ со списком допустимых вариантов (ист. 8–11)."""

    model_config = ConfigDict(extra="forbid")

    accepted: list[str] = Field(default_factory=list, description="Допустимые ответы")
    mode: Literal["strict", "lenient"] = Field(
        "lenient", description="strict — числа словами, lenient — допускается цифрами"
    )


class PlainSpec(BaseModel):
    """Ответ без дополнительной разметки: обычный ввод или таблица (информатика)."""

    model_config = ConfigDict(extra="forbid")


class ExtendedField(BaseModel):
    """Одно подполе развёрнутого ответа (Часть 2)."""

    model_config = ConfigDict(extra="forbid")

    label: str = Field(..., min_length=1, description="Подпись подполя")
    type: Literal["text", "list", "tree"] = Field("text", description="Тип подполя")
    max_length: Optional[int] = Field(None, ge=1, description="Ограничение длины, если задано")


class ExtendedSpec(BaseModel):
    """Развёрнутый ответ (Часть 2): упорядоченные подполя."""

    model_config = ConfigDict(extra="forbid")

    fields: list[ExtendedField] = Field(default_factory=list)


# Реестр схем по имени типа ответа (виджеты выбираются по имени, ТЗ раздел 5).
ANSWER_SPEC_SCHEMAS: dict[str, type[BaseModel]] = {
    "text": PlainSpec,
    "table": PlainSpec,
    "matching": MatchingSpec,
    "gap_table": GapTableSpec,
    "sequence_order": SequenceOrderSpec,
    "multi_select": MultiSelectSpec,
    "short_text": ShortTextSpec,
    "extended": ExtendedSpec,
}

# Типы ответа, для которых ключ обязателен в самом задании (Task.key непустой).
KEY_REQUIRED_TYPES = frozenset(
    {"text", "table", "matching", "gap_table", "sequence_order", "multi_select"}
)


def _format_errors(exc: ValidationError, prefix: str) -> list[str]:
    return [
        f"{prefix}: {'.'.join(str(part) for part in err['loc'])} — {err['msg']}"
        for err in exc.errors()
    ]


def validate_answer_spec(answer_type: str, spec: Any) -> list[str]:
    """Проверяет ``answer_spec`` по схеме выбранного типа ответа.

    Возвращает список понятных сообщений (пустой — всё в порядке). ``None``
    допустим: разметка задаётся по мере заполнения конструктора.
    """
    schema = ANSWER_SPEC_SCHEMAS.get(answer_type)
    if schema is None:
        return [f"Неизвестный тип ответа: «{answer_type}»"]

    if spec is None:
        # У extended-заданий подполя описывают ввод Части 2 — без них проверка
        # ответа невозможна, поэтому для этого типа разметка обязательна.
        if answer_type == "extended":
            return ["answer_spec: для развёрнутого ответа опишите подполя (fields)"]
        return []

    if not isinstance(spec, dict):
        return ["answer_spec: ожидается объект (JSON)"]

    try:
        schema(**spec)
    except ValidationError as exc:
        return _format_errors(exc, "answer_spec")
    return []


def validate_scoring_config(config: Any) -> list[str]:
    """Проверяет ``scoring_config``: стратегия задана и есть в реестре.

    Параметры стратегии (``errors_to_score``, ``partial_score`` и т.п.)
    свободны — их читает конкретная стратегия.
    """
    if config is None:
        return []
    if not isinstance(config, dict):
        return ["scoring_config: ожидается объект (JSON)"]

    strategy = config.get("strategy")
    if not strategy:
        return ["scoring_config.strategy: укажите стратегию проверки"]

    available = strategy_names()
    if strategy not in available:
        return [
            f"scoring_config.strategy: неизвестная стратегия «{strategy}». "
            f"Доступны: {', '.join(available)}"
        ]
    return []


def validate_task_config(
    *,
    answer_type: str,
    answer_spec: Any = None,
    scoring_config: Any = None,
    key: Optional[str] = None,
) -> list[str]:
    """Совокупная проверка разметки ответа и правил проверки задания."""
    errors = validate_answer_spec(answer_type, answer_spec)
    errors += validate_scoring_config(scoring_config)

    if answer_type in KEY_REQUIRED_TYPES and not (key or "").strip():
        errors.append("key: для автоматической проверки задайте правильный ответ")
    return errors
