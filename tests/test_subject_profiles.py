"""Юнит-тесты реестра профилей предметов (app.subjects)."""
import pytest

from app.subjects import all_profiles, get_profile, profile_codes


def test_stage_one_profiles_registered():
    assert set(profile_codes()) == {"informatics", "history", "social_studies"}
    assert {p.code for p in all_profiles()} == {"informatics", "history", "social_studies"}


def test_informatics_matches_current_behavior():
    profile = get_profile("informatics")
    assert profile is not None
    assert profile.exam_task_count == 27
    assert profile.max_primary_score == 29
    assert profile.manual_review is False
    # 26 и 27 весят 2 балла, остальные — 1.
    assert profile.task_spec(26).max_score == 2
    assert profile.task_spec(27).max_score == 2
    assert profile.task_spec(1).max_score == 1
    # информатика поддерживает обычный ввод и таблицу
    assert profile.task_spec(25).answer_types == ("text", "table")


def test_history_structure_from_tz():
    profile = get_profile("history")
    assert profile.exam_task_count == 22
    assert profile.manual_review is True
    assert profile.part2_max == 23
    # Итог задан по частям: максимумы известны не для всех номеров.
    assert profile.max_primary_score == 43
    assert profile.task_spec(1).answer_types == ("matching",)
    assert profile.task_spec(1).max_score == 2
    assert profile.task_spec(4).answer_types == ("matching", "gap_table")
    assert profile.task_spec(4).max_score == 3
    assert profile.task_spec(6).answer_types == ("multi_select",)
    assert profile.task_spec(2).answer_types == ("sequence_order",)
    assert profile.task_spec(11).part == 1
    assert profile.task_spec(13).part == 2
    assert profile.task_spec(13).answer_types == ("extended",)


def test_social_studies_structure_from_tz():
    profile = get_profile("social_studies")
    assert profile.exam_task_count == 25
    assert profile.max_primary_score == 58
    assert profile.manual_review is True
    assert profile.task_spec(3).answer_types == ("matching",)
    assert profile.task_spec(1).answer_types == ("multi_select",)
    assert profile.task_spec(16).part == 1
    assert profile.task_spec(17).part == 2


# ------------------------------------------------------ группы номеров (блоки)

def test_informatics_group_of_triple():
    """19–21 — блок с общим условием: одинаковая метка, шаблон — №19."""
    profile = get_profile("informatics")
    assert [profile.task_spec(n).group for n in (19, 20, 21)] == ["19–21"] * 3
    assert profile.task_spec(18).group is None
    assert profile.task_spec(22).group is None
    # Шаблон группы — первый (наименьший) номер блока.
    assert profile.group_numbers(19) == [19, 20, 21]
    assert profile.group_numbers(21) == [19, 20, 21]
    assert profile.group_numbers(18) == []


def test_history_groups_from_tz():
    """История: блоки 9–12 ( источник ) и 16–17."""
    profile = get_profile("history")
    assert profile.group_numbers(9) == [9, 10, 11, 12]
    assert profile.group_numbers(12) == [9, 10, 11, 12]
    assert profile.group_numbers(16) == [16, 17]
    assert profile.group_numbers(8) == []
    assert profile.group_numbers(13) == []
    # Типы ответа внутри блока не меняются от группировки.
    assert profile.task_spec(12).answer_types == ("multi_select",)
    assert profile.task_spec(16).answer_types == ("extended",)


def test_task_spec_is_grouped_flag():
    profile = get_profile("informatics")
    assert profile.task_spec(19).is_grouped is True
    assert profile.task_spec(1).is_grouped is False


# ---------------------------------------------------------------- валидация задания

def test_validate_task_accepts_valid_spec():
    profile = get_profile("history")
    assert profile.validate_task(exam_number=4, part=1, max_score=3, answer_type="gap_table") == []


def test_validate_task_reports_mismatches():
    profile = get_profile("history")
    errors = profile.validate_task(exam_number=4, part=2, max_score=5, answer_type="text")
    assert len(errors) == 3


def test_validate_task_rejects_unknown_number_for_exam_variant():
    profile = get_profile("history")
    errors = profile.validate_task(exam_number=99, kind="exam")
    assert errors


def test_validate_task_allows_any_number_for_topic_variant():
    profile = get_profile("history")
    assert profile.validate_task(exam_number=99, kind="topic") == []


def test_validate_task_rejects_non_positive_number():
    profile = get_profile("history")
    assert profile.validate_task(exam_number=0) != []


def test_unknown_profile_returns_none():
    assert get_profile("astronomy") is None


def test_profiles_are_isolated_by_code():
    """Одинаковый номер задания в разных предметах — разные спецификации."""
    history = get_profile("history")
    social = get_profile("social_studies")
    assert history.task_spec(1).answer_types != social.task_spec(1).answer_types
