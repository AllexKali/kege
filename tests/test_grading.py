"""Юнит-тесты проверки ответов (app.core.grading)."""
from app.core.grading import grade_answer, is_two_point_task, task_max_points


def test_single_answer_exact_match():
    assert grade_answer(1, "42", " 42 ") == ("correct", 1.0)
    assert grade_answer(1, "ABC", "abc") == ("correct", 1.0)
    assert grade_answer(1, "42", "43") == ("incorrect", 0.0)
    # Пустой ключ не считается совпадением
    assert grade_answer(1, "", "") == ("incorrect", 0.0)


def test_two_point_task_full_partial_incorrect():
    key = "7040 52204"
    assert grade_answer(26, key, "7040 52204") == ("correct", 2.0)
    assert grade_answer(26, key, "7040") == ("partial", 1.0)
    assert grade_answer(26, key, "52204") == ("partial", 1.0)
    assert grade_answer(26, key, "1 2") == ("incorrect", 0.0)
    # Порядок значений не важен
    assert grade_answer(27, "539936 100704", "100704 539936") == ("correct", 2.0)
    # Лишние значения не мешают, если оба верных присутствуют
    assert grade_answer(26, key, "7040 52204 999") == ("correct", 2.0)


def test_partial_only_for_two_point_task_numbers():
    # Задание 17 не является двухбалльным, даже если ключ из двух значений
    assert grade_answer(17, "622 174933", "622") == ("incorrect", 0.0)
    assert task_max_points(17, "622 174933") == 1
    assert task_max_points(26, "a b") == 2
    assert task_max_points(27, "a b") == 2
    # Задание 26 с одним значением в ключе — обычное
    assert task_max_points(26, "42") == 1
    assert is_two_point_task(26, "a b") is True
    assert is_two_point_task(25, "a b") is False


def test_table_answer_normalizes_separators():
    """Задание 25: ключ-таблица записан буквенными \\n, ответ приходит строками."""
    key = "1103299319 1693\\n1103309477 1693\\n1103322107 16187"
    as_rows = "1103299319 1693\n1103309477 1693\n1103322107 16187"
    as_spaces = "1103299319 1693 1103309477 1693 1103322107 16187"
    assert grade_answer(25, key, as_rows) == ("correct", 1.0)
    assert grade_answer(25, key, as_spaces) == ("correct", 1.0)
    # Лишние/недостающие значения — неверно (задание весит 1 балл).
    assert grade_answer(25, key, "1103299319 1693") == ("incorrect", 0.0)
    assert grade_answer(25, key, as_spaces + " 999") == ("incorrect", 0.0)
