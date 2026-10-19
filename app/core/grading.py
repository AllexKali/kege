"""Автоматическая проверка ответов ученика по ключу задания.

Особенность ЕГЭ по информатике: задания 26 и 27 оцениваются в два первичных
балла, а ответ в них состоит из двух значений, записанных через пробел.
Если ученик ввёл верно хотя бы одно из них — это частичный ответ (1 балл),
если оба — полный (2 балла). Остальные задания весят 1 балл.

Модуль не зависит от БД/SQLAlchemy, чтобы его было удобно тестировать.
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Any, Callable

# Номера заданий, которые по спецификации ФИПИ оцениваются в два первичных балла.
TWO_POINT_TASK_NUMBERS = frozenset({26, 27})

# Статусы проверки одного задания.
STATUS_CORRECT = "correct"
STATUS_PARTIAL = "partial"
STATUS_INCORRECT = "incorrect"


_ESCAPED_WHITESPACE_RE = re.compile(r"\\[nrt]")
_WHITESPACE_RE = re.compile(r"\s+")


def normalize(value: str | None) -> str:
    """Приводит ответ к сравнимому виду.

    Убирает регистр и любые разделители (пробелы, переводы строк, табуляции)
    к одиночному пробелу. Ответ задания 25 — это таблица, и в КИМ она часто
    записана буквенными последовательностями ``\\n`` вместо реальных переводов
    строк (``a b\\nc d``); такие записи тоже считаем разделителем, чтобы ответ
    ученика совпадал с ключом независимо от способа ввода.
    """
    text = (value or "").lower()
    text = _ESCAPED_WHITESPACE_RE.sub(" ", text)
    return _WHITESPACE_RE.sub(" ", text).strip()


def _split_parts(value: str | None) -> list[str]:
    return [normalize(part) for part in (value or "").split()]


def is_two_point_task(number: int | None, key: str | None) -> bool:
    """Двухбалльное задание: номер 26/27 и ответ из двух значений."""
    if number not in TWO_POINT_TASK_NUMBERS:
        return False
    return len(_split_parts(key)) == 2


def task_max_points(number: int | None, key: str | None) -> int:
    """Максимум баллов за задание (2 для заданий 26/27, иначе 1)."""
    return 2 if is_two_point_task(number, key) else 1


def grade_answer(
    number: int | None, key: str | None, user_answer: str | None
) -> tuple[str, float]:
    """
    Проверяет ответ ученика.

    Возвращает кортеж ``(status, points)``, где status — один из
    ``correct`` / ``partial`` / ``incorrect``, а points — начисленные баллы.
    """
    if is_two_point_task(number, key):
        correct_parts = Counter(_split_parts(key))
        given_parts = Counter(_split_parts(user_answer))
        matched = sum((correct_parts & given_parts).values())
        if matched >= 2:
            return STATUS_CORRECT, 2.0
        if matched == 1:
            return STATUS_PARTIAL, 1.0
        return STATUS_INCORRECT, 0.0

    expected = normalize(key)
    if expected and normalize(user_answer) == expected:
        return STATUS_CORRECT, 1.0
    return STATUS_INCORRECT, 0.0


# ======================================================================
# Реестр стратегий проверки (Часть 1)
# ======================================================================
#
# Стратегии выбираются по ``scoring_config`` задания (поле JSONB). Каждая
# стратегия получает ключ, ответ ученика, максимум баллов и конфигурацию и
# возвращает ``(status, points)``. Существующие функции ``grade_answer`` /
# ``task_max_points`` выше сохранены как «легаси»-путь для заданий без
# ``scoring_config`` — поведение информатики не меняется.

STRATEGY_EXACT = "exact"
STRATEGY_POSITIONAL = "positional"
STRATEGY_SET = "set"
STRATEGY_PER_VALUE = "per_value"

# Статус развёрнутого ответа, ожидающего ручной проверки.
STATUS_PENDING_REVIEW = "pending_review"

_DIGIT_SEPARATORS_RE = re.compile(r"[\s,;.:\-]+")
_PUNCTUATION_RE = re.compile(r"[.,;:!?\"'«»()\[\]{}]+")

StrategyFn = Callable[..., tuple[str, float]]

_STRATEGIES: dict[str, StrategyFn] = {}


def register_strategy(name: str) -> Callable[[StrategyFn], StrategyFn]:
    """Декоратор регистрации стратегии проверки по имени."""

    def decorator(fn: StrategyFn) -> StrategyFn:
        _STRATEGIES[name] = fn
        return fn

    return decorator


def get_strategy(name: str) -> StrategyFn | None:
    return _STRATEGIES.get(name)


def strategy_names() -> tuple[str, ...]:
    return tuple(_STRATEGIES)


def normalize_digits(value: str | None) -> str:
    """Нормализация цифрового ответа: убирает пробелы, запятые и разделители."""
    return _DIGIT_SEPARATORS_RE.sub("", value or "")


def normalize_short_text(value: str | None, *, ignore_spaces: bool = False) -> str:
    """Нормализация короткого текстового ответа.

    Регистр не учитывается, ``ё = е``, лишние пробелы и знаки препинания
    схлопываются. Экранированные переводы строк (``\\n``) трактуются как
    разделители. При ``ignore_spaces=True`` пробелы убираются полностью — так
    для имён монархов «НиколайВторой» равно «Николай Второй» (ТЗ, раздел 6.2).
    """
    text = (value or "").lower().replace("ё", "е")
    text = _ESCAPED_WHITESPACE_RE.sub(" ", text)
    text = _PUNCTUATION_RE.sub(" ", text)
    text = _WHITESPACE_RE.sub(" ", text).strip()
    if ignore_spaces:
        text = text.replace(" ", "")
    return text


def _status_for_points(points: float, max_score: float) -> str:
    if points <= 0:
        return STATUS_INCORRECT
    if points >= max_score:
        return STATUS_CORRECT
    return STATUS_PARTIAL


@register_strategy(STRATEGY_EXACT)
def _grade_exact(
    key: str | None,
    user_answer: str | None,
    *,
    max_score: float = 1.0,
    config: dict[str, Any] | None = None,
) -> tuple[str, float]:
    """Полное совпадение: верно → ``max_score``, иначе 0.

    Допустимые варианты перечисляются через точку с запятой прямо в ключе
    (``«Немана; Неман»``) и/или в конфиге ``accepted`` (ТЗ, раздел 6.2). При
    ``mode`` в конфиге используется нормализация ``short_text``; флаг
    ``ignore_spaces`` убирает пробелы (имена монархов).
    """
    config = config or {}
    ignore_spaces = bool(config.get("ignore_spaces"))

    # Ключ может содержать несколько вариантов через «;» — делим.
    candidates = [part.strip() for part in (key or "").split(";") if part.strip()]
    accepted = config.get("accepted")
    if accepted:
        candidates.extend(str(item) for item in accepted)

    if candidates:
        if config.get("mode"):
            normalizer = lambda value: normalize_short_text(value, ignore_spaces=ignore_spaces)  # noqa: E731
        else:
            normalizer = normalize
        given = normalizer(user_answer)
        if given and any(given == normalizer(candidate) for candidate in candidates):
            return STATUS_CORRECT, float(max_score)
        return STATUS_INCORRECT, 0.0

    expected = normalize(key)
    if expected and normalize(user_answer) == expected:
        return STATUS_CORRECT, float(max_score)
    return STATUS_INCORRECT, 0.0


@register_strategy(STRATEGY_POSITIONAL)
def _grade_positional(
    key: str | None,
    user_answer: str | None,
    *,
    max_score: float = 1.0,
    config: dict[str, Any] | None = None,
) -> tuple[str, float]:
    """Сравнение позиция в позицию.

    Длина ответа, отличная от длины ключа, даёт 0. Шкала
    ``errors_to_score`` (число ошибок → баллы) настраивается; без неё верно
    только полное совпадение.
    """
    config = config or {}
    expected = normalize_digits(key)
    given = normalize_digits(user_answer)
    if not expected or len(given) != len(expected):
        return STATUS_INCORRECT, 0.0

    errors = sum(1 for want, got in zip(expected, given) if want != got)
    errors_to_score = config.get("errors_to_score")
    if not errors_to_score:
        points = float(max_score) if errors == 0 else 0.0
    else:
        points = float(errors_to_score.get(str(errors), errors_to_score.get(errors, 0.0)))
    return _status_for_points(points, float(max_score)), points


@register_strategy(STRATEGY_SET)
def _grade_set(
    key: str | None,
    user_answer: str | None,
    *,
    max_score: float = 1.0,
    config: dict[str, Any] | None = None,
) -> tuple[str, float]:
    """Сравнение множеств (порядок не важен, дубликаты убираются).

    По умолчанию ровно один лишний или ровно один пропущенный символ даёт
    частичный балл (``partial_score``, по умолчанию половина максимума).
    Случай «один верный заменён на неверный» включается флагом
    ``substitution_partial``.
    """
    config = config or {}
    expected = set(normalize_digits(key))
    given = set(normalize_digits(user_answer))
    if not expected:
        return STATUS_INCORRECT, 0.0
    if expected == given:
        return STATUS_CORRECT, float(max_score)

    missing = expected - given
    extra = given - expected
    partial_score = float(config.get("partial_score", max(float(max_score) / 2, 0.0)))

    if (len(missing) == 1 and not extra) or (len(extra) == 1 and not missing):
        return STATUS_PARTIAL, partial_score
    if len(missing) == 1 and len(extra) == 1 and config.get("substitution_partial"):
        return STATUS_PARTIAL, partial_score
    return STATUS_INCORRECT, 0.0


@register_strategy(STRATEGY_PER_VALUE)
def _grade_per_value(
    key: str | None,
    user_answer: str | None,
    *,
    max_score: float = 2.0,
    config: dict[str, Any] | None = None,
) -> tuple[str, float]:
    """Проверка ответа из нескольких значений (как задания 26/27).

    Порядок значений не важен; лишние значения не мешают. Одно верное
    значение из ``values`` даёт ``partial_score``.
    """
    config = config or {}
    values = int(config.get("values", 2))
    correct_parts = Counter(_split_parts(key))
    given_parts = Counter(_split_parts(user_answer))
    matched = sum((correct_parts & given_parts).values())

    if matched >= values:
        return STATUS_CORRECT, float(max_score)
    if matched >= 1:
        return STATUS_PARTIAL, float(config.get("partial_score", 1.0))
    return STATUS_INCORRECT, 0.0


def grade_scored(
    strategy: str,
    key: str | None,
    user_answer: str | None,
    *,
    max_score: float = 1.0,
    config: dict[str, Any] | None = None,
) -> tuple[str, float]:
    """Проверяет ответ выбранной стратегией из реестра."""
    fn = _STRATEGIES.get(strategy)
    if fn is None:
        raise ValueError(f"Неизвестная стратегия проверки: {strategy!r}")
    return fn(key, user_answer, max_score=float(max_score), config=config or {})


# ======================================================================
# Проверка по данным задания (обёртки для API/аналитики)
# ======================================================================
# Задания несут предметную конфигурацию (``max_score``, ``scoring_config``).
# Обёртки ниже не зависят от SQLAlchemy: они получают «плоские» значения и
# выбирают стратегию по ``scoring_config``. Без конфигурации работает
# легаси-путь информатики, поэтому поведение существующих заданий не меняется.


def task_max_points_for(
    number: int | None, key: str | None, max_score: float | None = None
) -> float:
    """Максимум баллов задания: явный ``max_score`` или легаси-логика."""
    if max_score is not None:
        return float(max_score)
    return float(task_max_points(number, key))


def grade_task_answer(
    number: int | None,
    key: str | None,
    user_answer: str | None,
    *,
    max_score: float | None = None,
    scoring_config: dict[str, Any] | None = None,
) -> tuple[str, float]:
    """Проверяет ответ по конфигурации задания, иначе — легаси-путь.

    ``scoring_config`` — это JSONB задания вида
    ``{"strategy": "positional", "errors_to_score": {"1": 1, "2": 0}}``.
    Имя стратегии извлекается, остальные ключи передаются как параметры.
    """
    config = dict(scoring_config or {})
    strategy = config.pop("strategy", None)
    if not strategy:
        return grade_answer(number, key, user_answer)
    fallback = max_score if max_score is not None else float(task_max_points(number, key))
    return grade_scored(strategy, key, user_answer, max_score=fallback, config=config)
