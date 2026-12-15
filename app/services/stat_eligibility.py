"""Единое правило попадания попыток в статистику по режиму назначения.

Решение пользователя (15.12.2026):
- ``trainer``: сохранённые черновые/незавершённые попытки являются полноценными
  тренировочными наблюдениями во всех статистиках; завершение — административная
  формальность.
- ``exam``/``simulation``: в итоговые/оценочные метрики входят только завершённые
  (включая финализированные по дедлайну) попытки; текущие незавершённые —
  отдельный live/in-progress поток.
- ``на_проверке`` остаётся отдельным pending-статусом и не считается ошибкой.

Физический ``finished_at`` при этом не меняется: правило влияет только на
включение попытки в статистические расчёты.
"""
from datetime import datetime
from typing import Mapping, Optional

from sqlalchemy import and_, not_, or_

TRAINER_MODE = "trainer"
DEFAULT_MODE = "exam"
CONTROL_MODES = ("exam", "simulation")


def normalize_mode(mode: Optional[str]) -> str:
    """Режим назначения; попытки без назначения считаются контрольными."""
    return (mode or DEFAULT_MODE).strip() or DEFAULT_MODE


def is_trainer_mode(mode: Optional[str]) -> bool:
    return normalize_mode(mode) == TRAINER_MODE


def attempt_is_stat_eligible(
    finished_at: Optional[datetime],
    mode: Optional[str],
) -> bool:
    """Попадает ли попытка в статистические/оценочные метрики по режиму."""
    return finished_at is not None or is_trainer_mode(mode)


def attempt_is_live_only(
    finished_at: Optional[datetime],
    mode: Optional[str],
) -> bool:
    """Незавершённая контрольная попытка: только live/in-progress, без метрик."""
    return finished_at is None and not is_trainer_mode(mode)


def attempt_mode(
    attempt,
    assignment_modes: Optional[Mapping[int, Optional[str]]] = None,
) -> str:
    """Режим попытки: из карты назначений либо с самого объекта/по умолчанию."""
    aid = getattr(attempt, "assignment_id", None)
    if assignment_modes is not None and aid in assignment_modes:
        return normalize_mode(assignment_modes.get(aid))
    return normalize_mode(getattr(attempt, "mode", None))


def attempt_stat_eligible(
    attempt,
    *,
    mode: Optional[str] = None,
    assignment_modes: Optional[Mapping[int, Optional[str]]] = None,
) -> bool:
    """Python-проверка stat-eligibility для объекта попытки."""
    resolved = normalize_mode(mode) if mode is not None else attempt_mode(
        attempt, assignment_modes
    )
    return attempt_is_stat_eligible(getattr(attempt, "finished_at", None), resolved)


def attempt_live_only(
    attempt,
    *,
    mode: Optional[str] = None,
    assignment_modes: Optional[Mapping[int, Optional[str]]] = None,
) -> bool:
    resolved = normalize_mode(mode) if mode is not None else attempt_mode(
        attempt, assignment_modes
    )
    return attempt_is_live_only(getattr(attempt, "finished_at", None), resolved)


def stat_eligible_sql(attempt_model, assignment_mode_expr):
    """SQL-условие stat-eligibility: завершённая ИЛИ trainer-режим."""
    return or_(
        attempt_model.finished_at.isnot(None),
        assignment_mode_expr == TRAINER_MODE,
    )


def live_only_sql(attempt_model, assignment_mode_expr):
    """SQL-условие live-only контроля: не завершена И не trainer."""
    return and_(
        attempt_model.finished_at.is_(None),
        not_(assignment_mode_expr == TRAINER_MODE),
    )
