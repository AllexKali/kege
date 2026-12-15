"""Математика отчёта «успешность по номерам заданий».

Метрика не использует сырое ``correct / total`` как итог: у ученика с тремя
успешными решениями номер выглядел бы на 100% лучше, чем у ученика с 25
успешными из 50. Здесь для каждого номера считается базовый уровень предмета
(насколько труден этот номер в среднем), а оценка ученика стягивается к этому
уровню, пока данных мало — эмпирический байесовский подход.

Наблюдение — одна сохранённая строка ``StudentAnswer`` (черновик, проверка
тренажёра или сданная попытка). Значение наблюдения — доля набранных баллов
от максимума задания, поэтому частичный балл учитывается тоже.
"""

from dataclasses import dataclass
from datetime import datetime
from math import sqrt
from typing import Any, Dict, Iterable, List, Optional, Tuple

# Сила априорного знания: сколько «средних» решений номера эквивалентны
# базовому уровню предмета. 10 подобрано так, чтобы 3/3 не давало 100%.
DEFAULT_PRIOR_STRENGTH = 10.0
# Период полураспада веса свежести. Годовая давность => вес 0.25.
DEFAULT_HALF_LIFE_DAYS = 180.0
# Окно для тренда: последние 90 дней против предыдущих 90.
DEFAULT_TREND_DAYS = 90.0


@dataclass(frozen=True)
class Observation:
    """Одно решение задания: доля балла, время и статус проверки."""

    value: float
    answered_at: datetime
    status: str = "incorrect"


def observation_value(status: str, points: float, max_points: float) -> Optional[float]:
    """Доля набранного балла. ``на_проверке`` не является наблюдением."""
    if status == "на_проверке":
        return None
    if max_points <= 0:
        return 0.0
    return min(1.0, max(0.0, float(points) / float(max_points)))


def recency_weight(
    answered_at: datetime,
    now: datetime,
    half_life_days: float = DEFAULT_HALF_LIFE_DAYS,
) -> float:
    """Вес свежести: ``0.5 ** (возраст_дней / период_полураспада)``."""
    age_days = max(0.0, (now - answered_at).total_seconds() / 86400.0)
    half_life = max(1.0, half_life_days)
    return 0.5 ** (age_days / half_life)


@dataclass
class Aggregate:
    """Взвешенная сводка решений одного номера."""

    samples: int = 0
    effective_samples: float = 0.0
    weighted_value: float = 0.0
    value_sum: float = 0.0
    correct: int = 0
    partial: int = 0
    incorrect: int = 0
    pending: int = 0
    last_activity: Optional[datetime] = None

    @property
    def graded_samples(self) -> int:
        return self.samples - self.pending

    def mean(self) -> float:
        """Средняя доля балла с учётом свежести (0..1)."""
        if self.effective_samples <= 0:
            return 0.0
        return self.weighted_value / self.effective_samples


def aggregate(
    observations: Iterable[Observation],
    now: datetime,
    half_life_days: float = DEFAULT_HALF_LIFE_DAYS,
) -> Aggregate:
    """Считает веса и статусы по списку решений одного номера."""
    result = Aggregate()
    for obs in observations:
        result.samples += 1
        if obs.status == "correct":
            result.correct += 1
        elif obs.status == "partial":
            result.partial += 1
        elif obs.status == "на_проверке":
            result.pending += 1
        else:
            result.incorrect += 1
        if result.last_activity is None or obs.answered_at > result.last_activity:
            result.last_activity = obs.answered_at
        if obs.status == "на_проверке":
            continue
        weight = recency_weight(obs.answered_at, now, half_life_days)
        result.effective_samples += weight
        result.weighted_value += weight * obs.value
        result.value_sum += obs.value
    return result


def baseline_value(stats: Optional[Aggregate]) -> float:
    """Сырой базовый уровень (доля 0..1); нет статистики — 0.0.

    Единый helper для overview и task-mastery, чтобы mastery совпадал без
    зависимости от округлённого ``baseline_percent``.
    """
    return stats.mean() if stats is not None else 0.0


def baseline_percent(stats: Aggregate) -> Optional[float]:
    """Базовый уровень номера по предмету в процентах (None — нет данных)."""
    if stats.effective_samples <= 0:
        return None
    return round(stats.mean() * 100, 1)


def mastery_percent(
    stats: Aggregate,
    baseline: float,
    prior_strength: float = DEFAULT_PRIOR_STRENGTH,
) -> float:
    """
    Оценка владения номером: ``(Σ w·v + m·B) / (Σ w + m)``.

    ``baseline`` задаётся в долях (0..1). Если оценяемых решений нет,
    возвращается базовый уровень — номер не выглядит ни слабым, ни сильным.
    """
    strength = max(0.0, prior_strength)
    denominator = stats.effective_samples + strength
    if denominator <= 0:
        return round(baseline * 100, 1)
    value = (stats.weighted_value + strength * baseline) / denominator
    return round(min(1.0, max(0.0, value)) * 100, 1)


def confidence_label(effective_samples: float) -> str:
    """Уровень доверия к оценке по объёму данных."""
    if effective_samples < 3:
        return "low"
    if effective_samples < 10:
        return "medium"
    return "high"


def wilson_interval(correct: int, total: int, z: float = 1.96) -> Tuple[Optional[float], Optional[float]]:
    """95%-доверительный интервал Вильсона для сырой доли успеха, в процентах."""
    if total <= 0:
        return None, None
    proportion = correct / total
    denominator = 1 + z * z / total
    center = (proportion + z * z / (2 * total)) / denominator
    margin = z * sqrt(proportion * (1 - proportion) / total + z * z / (4 * total * total)) / denominator
    return (
        round(max(0.0, center - margin) * 100, 1),
        round(min(1.0, center + margin) * 100, 1),
    )


def success_percent(stats: Aggregate) -> Optional[float]:
    """Сырой процент успеха: correct / (correct + partial + incorrect)."""
    if stats.graded_samples <= 0:
        return None
    return round(stats.correct / stats.graded_samples * 100, 1)


def score_ratio_percent(stats: Aggregate) -> Optional[float]:
    """Сырая доля набранных баллов без весов и априорного знания."""
    if stats.graded_samples <= 0:
        return None
    return round(stats.value_sum / stats.graded_samples * 100, 1)


def trend_percent(
    observations: Iterable[Observation],
    now: datetime,
    window_days: float = DEFAULT_TREND_DAYS,
) -> Optional[float]:
    """Разница среднего балла за последние и предыдущие ``window_days`` дней."""
    window = max(1.0, window_days)
    recent: List[float] = []
    previous: List[float] = []
    for obs in observations:
        if obs.status == "на_проверке":
            continue
        age_days = max(0.0, (now - obs.answered_at).total_seconds() / 86400.0)
        if age_days < window:
            recent.append(obs.value)
        elif age_days < 2 * window:
            previous.append(obs.value)
    if not recent or not previous:
        return None
    return round((sum(recent) / len(recent) - sum(previous) / len(previous)) * 100, 1)


def raw_score_percent(earned_points: float, max_points: float) -> Optional[float]:
    """Сырой процент балла: sum(earned) / sum(max) * 100.

    ``на_проверке`` не попадает ни вчислитель, ни в graded-знаменатель —
    вызывающий код обязан передавать только оценённые наблюдения.
    """
    if max_points <= 0:
        return None
    return round(float(earned_points) / float(max_points) * 100, 1)


def graded_denominator(observations: Iterable[Observation]) -> tuple[int, int]:
    """Число graded-наблюдений и отдельный счётчик ожидающих проверки."""
    observations = list(observations)
    pending = sum(1 for obs in observations if obs.status == "на_проверке")
    return len(observations) - pending, pending


def best_observations_by_key(
    observations: Iterable[tuple[Any, Observation]],
) -> Dict[Any, Observation]:
    """Лучшее наблюдение по каждому ключу (например, ``student_id + task_id``).

    При равном балле предпочтительнее ``correct``, затем более свежая запись.
    ``на_проверке`` участвует только как separate-наблюдение и не выигрывает
    у оценённого ответа.
    """
    status_rank = {"correct": 3, "partial": 2, "incorrect": 1, "на_проверке": 0}
    best: Dict[Any, Observation] = {}
    for key, obs in observations:
        current = best.get(key)
        if current is None:
            best[key] = obs
            continue
        candidate = (
            obs.value,
            status_rank.get(obs.status, 1),
            obs.answered_at,
        )
        existing = (
            current.value,
            status_rank.get(current.status, 1),
            current.answered_at,
        )
        if candidate > existing:
            best[key] = obs
    return best
