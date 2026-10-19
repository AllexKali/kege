"""Юнит-тесты стратегий проверки Части 1 (app.core.grading).

Контрольные примеры — из ТЗ, п. 6.3.
"""
import pytest

from app.core.grading import (
    STRATEGY_EXACT,
    STRATEGY_PER_VALUE,
    STRATEGY_POSITIONAL,
    STRATEGY_SET,
    grade_answer,
    grade_scored,
    normalize_digits,
    normalize_short_text,
    strategy_names,
    task_max_points,
)


def test_registry_contains_stage_one_strategies():
    assert set(strategy_names()) == {"exact", "positional", "set", "per_value"}


def test_normalize_digits_strips_separators():
    assert normalize_digits("4 3,1;5") == "4315"
    assert normalize_digits(" 1.2-3 ") == "123"


def test_normalize_short_text_is_case_and_yo_insensitive():
    assert normalize_short_text("СОРОК ЧЕТВЁРТОМ") == normalize_short_text("сорок четвертом")


def test_normalize_short_text_ignores_spaces_for_monarchs():
    """ТЗ 6.2: для имён монархов пробелы игнорируются."""
    assert normalize_short_text("Николай Второй", ignore_spaces=True) == "николайвторой"
    assert normalize_short_text("николайВторой", ignore_spaces=True) == "николайвторой"
    assert normalize_short_text("Николай Второй", ignore_spaces=True) == normalize_short_text(
        "николайВторой", ignore_spaces=True
    )


# ---------------------------------------------------------------- 6.3 контрольные примеры

def test_positional_history_task_1():
    """ист. 1 (2 б.): 4315 / 4316 / 4326 → 2 / 1 / 0."""
    config = {"errors_to_score": {"0": 2, "1": 1}}
    assert grade_scored("positional", "4315", "4315", max_score=2, config=config) == ("correct", 2.0)
    assert grade_scored("positional", "4315", "4316", max_score=2, config=config) == ("partial", 1.0)
    assert grade_scored("positional", "4315", "4326", max_score=2, config=config) == ("incorrect", 0.0)


def test_positional_history_task_4():
    """ист. 4 (3 б.): 873264 / 873265 / 873245 / 123456 → 3 / 2 / 1 / 0."""
    config = {"errors_to_score": {"0": 3, "1": 2, "2": 1, "3": 1}}
    assert grade_scored("positional", "873264", "873264", max_score=3, config=config) == ("correct", 3.0)
    assert grade_scored("positional", "873264", "873265", max_score=3, config=config) == ("partial", 2.0)
    assert grade_scored("positional", "873264", "873245", max_score=3, config=config) == ("partial", 1.0)
    assert grade_scored("positional", "873264", "123456", max_score=3, config=config) == ("incorrect", 0.0)


def test_set_history_task_6():
    """ист. 6 (2 б.): 31 / 135 / 1 / 245 → 2 / 1 / 1 / 0."""
    assert grade_scored("set", "13", "31", max_score=2) == ("correct", 2.0)
    assert grade_scored("set", "13", "135", max_score=2) == ("partial", 1.0)
    assert grade_scored("set", "13", "1", max_score=2) == ("partial", 1.0)
    assert grade_scored("set", "13", "245", max_score=2) == ("incorrect", 0.0)


def test_set_substitution_flag():
    """«Один верный заменён на неверный» управляется флагом."""
    # 1 верный + 1 неверный = одна пропущенная и одна лишняя позиция.
    assert grade_scored("set", "13", "14", max_score=2) == ("incorrect", 0.0)
    assert grade_scored("set", "13", "14", max_score=2, config={"substitution_partial": True}) == (
        "partial",
        1.0,
    )


def test_positional_social_studies_task_3():
    """общ. 3: 11222 / 12222 — по max_score, повторы допустимы."""
    config = {"errors_to_score": {"0": 2, "1": 1}}
    assert grade_scored("positional", "11222", "11222", max_score=2, config=config) == ("correct", 2.0)
    assert grade_scored("positional", "11222", "12222", max_score=2, config=config) == ("partial", 1.0)


def test_short_text_history_task_11():
    """ист. 11: ключ «Немана; Неман» — регистр не важен, варианты через «;»."""
    config = {"mode": "lenient"}
    assert grade_scored("exact", "Немана; Неман", "неман", max_score=1, config=config) == ("correct", 1.0)
    assert grade_scored("exact", "Немана; Неман", "НЕМАНА", max_score=1, config=config) == ("correct", 1.0)
    assert grade_scored("exact", "Немана; Неман", "Неман", max_score=1, config=config) == ("correct", 1.0)
    assert grade_scored("exact", "Немана; Неман", "волга", max_score=1, config=config) == ("incorrect", 0.0)


def test_exact_monarch_name_ignores_spaces():
    """ТЗ 6.2: «НиколайВторой» = «Николай Второй» (пробелы игнорируются)."""
    config = {"mode": "lenient", "ignore_spaces": True}
    assert grade_scored("exact", "Николай Второй", "НиколайВторой", max_score=1, config=config) == (
        "correct",
        1.0,
    )
    assert grade_scored("exact", "Николай Второй", "николай второй", max_score=1, config=config) == (
        "correct",
        1.0,
    )
    assert grade_scored("exact", "Николай Второй", "Пётр Первый", max_score=1, config=config) == (
        "incorrect",
        0.0,
    )


def test_positional_length_mismatch_scores_zero():
    assert grade_scored("positional", "4315", "431", max_score=2, config={"errors_to_score": {"0": 2, "1": 1}}) == (
        "incorrect",
        0.0,
    )


def test_per_value_matches_legacy_behavior():
    """Стратегия per_value повторяет прежнее поведение заданий 26/27."""
    key = "7040 52204"
    for answer in ("7040 52204", "7040", "52204", "1 2", "7040 52204 999"):
        assert grade_scored(STRATEGY_PER_VALUE, key, answer, max_score=2) == grade_answer(26, key, answer)


def test_exact_matches_legacy_single_answer():
    for answer in (" 42 ", "42", "43"):
        assert grade_scored(STRATEGY_EXACT, "42", answer, max_score=1) == grade_answer(1, "42", answer)


def test_unknown_strategy_raises():
    with pytest.raises(ValueError):
        grade_scored("nope", "1", "1")


def test_legacy_helpers_unchanged():
    """Существующие функции проверки/максимума остаются прежними."""
    assert grade_answer(26, "7040 52204", "7040") == ("partial", 1.0)
    assert task_max_points(26, "a b") == 2
    assert task_max_points(17, "622 174933") == 1
