"""Юнит-тесты математики отчёта по номерам заданий (без БД)."""
from datetime import datetime, timedelta
from types import SimpleNamespace

from app.core.mastery import (
    Aggregate,
    Observation,
    aggregate,
    confidence_label,
    best_observations_by_key,
    graded_denominator,
    mastery_percent,
    observation_value,
    raw_score_percent,
    recency_weight,
    success_percent,
    trend_percent,
    wilson_interval,
)
from app.services.analytics import (
    allowed_attempt_ids_by_rule,
    pick_attempts_by_rule,
    select_attempts_for_row,
)

NOW = datetime(2026, 11, 19, 12, 0, 0)


def _observations(values: list[float], status: str = "correct") -> list[Observation]:
    return [Observation(value=v, answered_at=NOW, status=status) for v in values]


def test_observation_value_uses_points_and_skips_pending():
    assert observation_value("correct", 1, 1) == 1.0
    assert observation_value("partial", 1, 2) == 0.5
    assert observation_value("incorrect", 0, 1) == 0.0
    assert observation_value("на_проверке", 0, 1) is None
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
            *(_observations([0], "на_проверке")),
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



def test_raw_score_percent_denominator():
    """Сырой процент = sum(earned)/sum(max), пустой знаменатель — None."""
    assert raw_score_percent(3, 4) == 75.0
    assert raw_score_percent(1, 3) == 33.3
    assert raw_score_percent(0, 2) == 0.0
    assert raw_score_percent(1, 0) is None


def test_graded_denominator_excludes_pending():
    observations = [
        *(_observations([1, 0.5], "partial")),
        *(_observations([0], "на_проверке")),
    ]
    assert graded_denominator(observations) == (2, 1)
    assert graded_denominator([]) == (0, 0)


def test_best_observations_by_key_partial_and_pending():
    """best-by-task берёт максимум балла, не создавая новую попытку."""
    records = [
        ("s1:t1", Observation(value=0.0, answered_at=NOW, status="incorrect")),
        ("s1:t1", Observation(value=0.5, answered_at=NOW, status="partial")),
        ("s1:t1", Observation(value=0.5, answered_at=NOW, status="correct")),
        ("s1:t1", Observation(value=0.0, answered_at=NOW, status="на_проверке")),
        ("s2:t1", Observation(value=0.25, answered_at=NOW, status="partial")),
    ]
    best = best_observations_by_key(records)
    assert set(best) == {"s1:t1", "s2:t1"}
    assert best["s1:t1"].value == 0.5
    assert best["s1:t1"].status == "correct"
    assert best["s2:t1"].status == "partial"


def test_pick_attempts_by_rule_includes_finished_attempts_without_answers():
    """Попытка без ответов участвует в выборе last/best/first; all — все завершённые."""
    first = SimpleNamespace(
        id="a1", student_id="s1", assignment_id=1, test_template_id=1,
        started_at=NOW - timedelta(hours=3), finished_at=NOW - timedelta(hours=2),
        score=2.0,
    )
    empty_last = SimpleNamespace(
        id="a2", student_id="s1", assignment_id=1, test_template_id=1,
        started_at=NOW - timedelta(hours=1), finished_at=NOW,
        score=None,
    )
    draft = SimpleNamespace(
        id="a3", student_id="s1", assignment_id=1, test_template_id=1,
        started_at=NOW + timedelta(minutes=1), finished_at=None,
        score=None,
    )
    attempts = [first, empty_last, draft]
    assert [a.id for a in pick_attempts_by_rule(attempts, "last_finished")] == ["a2"]
    assert [a.id for a in pick_attempts_by_rule(attempts, "first_finished")] == ["a1"]
    assert [a.id for a in pick_attempts_by_rule(attempts, "best_finished")] == ["a1"]
    assert [a.id for a in pick_attempts_by_rule(attempts, "all")] == ["a1", "a2"]

    assert allowed_attempt_ids_by_rule(attempts, "all") is None
    assert allowed_attempt_ids_by_rule(attempts, "last_finished") == {"a2"}


def test_pick_attempts_by_rule_uses_derived_scores_for_trainer_drafts():
    """best_finished для trainer-черновиков сравнивает производные баллы, не attempt.score."""
    older = SimpleNamespace(
        id="d1", student_id="s1", assignment_id=1, test_template_id=1,
        started_at=NOW - timedelta(hours=2), finished_at=None, score=0.0,
    )
    newer = SimpleNamespace(
        id="d2", student_id="s1", assignment_id=1, test_template_id=1,
        started_at=NOW - timedelta(hours=1), finished_at=None, score=9.0,
    )
    attempts = [older, newer]
    modes = {1: "trainer"}
    scores = {"d1": 2.0, "d2": 0.0}
    assert [
        a.id for a in pick_attempts_by_rule(
            attempts, "best_finished", assignment_modes=modes, scores=scores
        )
    ] == ["d1"]
    assert allowed_attempt_ids_by_rule(
        attempts, "best_finished", assignment_modes=modes, scores=scores
    ) == {"d1"}


def test_select_attempts_for_row_uses_deterministic_id_tie_breaker():
    """Одинаковые таймстемпы/баллы: выбор попытки совпадает с pick_attempts_by_rule."""
    def _attempt(attempt_id: str, score: float = 1.0):
        return SimpleNamespace(
            id=attempt_id,
            student_id="s1",
            assignment_id=1,
            test_template_id=1,
            started_at=NOW - timedelta(hours=1),
            finished_at=NOW,
            score=score,
        )

    attempts = [_attempt("b"), _attempt("c"), _attempt("a")]
    for rule in ("last_finished", "first_finished", "best_finished", "all"):
        picked, display, count, _ = select_attempts_for_row(attempts, attempt_rule=rule)
        expected = pick_attempts_by_rule(attempts, rule)
        assert [a.id for a in picked] == [a.id for a in expected]
        assert display is picked[-1]
        assert count == 3
    assert [a.id for a in select_attempts_for_row(attempts, attempt_rule="first_finished")[0]] == ["a"]
    assert [a.id for a in select_attempts_for_row(attempts, attempt_rule="last_finished")[0]] == ["c"]
    assert [a.id for a in select_attempts_for_row(attempts, attempt_rule="all")[0]] == ["a", "b", "c"]
