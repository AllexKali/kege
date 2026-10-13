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
