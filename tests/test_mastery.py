"""Юнит-тесты математики отчёта по номерам заданий (без БД)."""
from datetime import datetime, timedelta

from app.core.mastery import (
    Aggregate,
    Observation,
    aggregate,
    confidence_label,
    mastery_percent,
    observation_value,
    recency_weight,
    success_percent,
    trend_percent,
    wilson_interval,
)

NOW = datetime(2026, 11, 19, 12, 0, 0)


def _observations(values: list[float], status: str = "correct") -> list[Observation]:
    return [Observation(value=v, answered_at=NOW, status=status) for v in values]


def test_observation_value_uses_points_and_skips_pending():
    assert observation_value("correct", 1, 1) == 1.0
    assert observation_value("partial", 1, 2) == 0.5
    assert observation_value("incorrect", 0, 1) == 0.0
    assert observation_value("pending_review", 0, 1) is None
    assert observation_value("correct", 2, 2) == 1.0
    assert observation_value("correct", 5, 2) == 1.0  # защита от выхода за максимум


def test_recency_weight_half_life():
    assert recency_weight(NOW, NOW) == 1.0
    assert recency_weight(NOW - timedelta(days=180), NOW) == 0.5
    assert recency_weight(NOW - timedelta(days=360), NOW) == 0.25
    assert recency_weight(NOW + timedelta(days=1), NOW) == 1.0  # будущее время не штрафуем


def test_mastery_shrinks_small_sample_to_baseline():
    # 25/50 при базовом уровне 45% — оценка почти равна сырому результату.
    many = aggregate(
        [*_observations([1] * 25, "correct"), *_observations([0] * 25, "incorrect")], NOW
    )
    many_mastery = mastery_percent(many, 0.45)
    assert success_percent(many) == 50.0
    assert 48 <= many_mastery <= 50

    # 3/3 при лёгком номере (85%) — уже не 100%, а чуть выше базового уровня.
    few = aggregate(_observations([1, 1, 1]), NOW)
    few_mastery = mastery_percent(few, 0.85)
    assert few_mastery < 90
    assert few_mastery > 85
    assert few_mastery < many_mastery + 40  # не выдаём «абсолютного чемпиона»

    # Тот же 3/3 на трудном номере — заметный плюс к базовому уровню.
    hard = mastery_percent(few, 0.3)
    assert hard > 40


def test_pending_answers_are_counted_but_not_scored():
    stats = aggregate(
        [
            *(_observations([1, 1], "correct")),
            *(_observations([0], "pending_review")),
        ],
        NOW,
    )
    assert stats.samples == 3
    assert stats.pending == 1
    assert stats.effective_samples == 2
    assert stats.correct == 2
    assert mastery_percent(stats, 0.5) == mastery_percent(
        aggregate(_observations([1, 1]), NOW), 0.5
    )


def test_confidence_and_wilson_interval():
    assert confidence_label(1) == "low"
    assert confidence_label(5) == "medium"
    assert confidence_label(25) == "high"
    low, high = wilson_interval(3, 3)
    assert low is not None and high is not None
    assert 40 < low < 60
    assert high == 100
    assert wilson_interval(0, 0) == (None, None)


def test_trend_needs_both_windows():
    observations = [
        Observation(value=1.0, answered_at=NOW - timedelta(days=10)),
        Observation(value=0.0, answered_at=NOW - timedelta(days=100)),
        Observation(value=0.0, answered_at=NOW - timedelta(days=200)),
    ]
    assert trend_percent(observations, NOW) == 100.0
    assert trend_percent(observations[:1], NOW) is None
    assert trend_percent([], NOW) is None


def test_aggregate_handles_empty_and_zero_max():
    empty = aggregate([], NOW)
    assert empty.effective_samples == 0
    assert empty.mean() == 0
    assert mastery_percent(empty, 0.7) == 70.0
    assert Aggregate().graded_samples == 0
