"""Профиль предмета «История» (демоверсия ЕГЭ 2027).

Часть 1 (задания 1–12) проверяется автоматически, часть 2 (13–22) — вручную
по критериям. Максимумы по номерам заданы там, где они известны из ТЗ;
для остальных номеров оставлены ``None`` (проверка не навязывает значение).
"""
from app.subjects.base import SubjectProfile, TaskSpec


def _spec(
    number: int,
    part: int,
    answer_types: tuple[str, ...],
    max_score=None,
    group: str | None = None,
) -> TaskSpec:
    return TaskSpec(
        exam_number=number,
        part=part,
        max_score=max_score,
        answer_types=answer_types,
        group=group,
    )


_MATCHING = ("matching",)
_TASK_SPECS = {
    _spec(1, 1, _MATCHING, 2),
    _spec(2, 1, ("sequence_order",)),
    _spec(3, 1, _MATCHING),
    # №4 — таблица с пропусками; реализация совпадает с «соответствием», поэтому
    # основной тип для новых заданий — matching, gap_table оставлен для старых.
    _spec(4, 1, ("matching", "gap_table"), 3),
    _spec(5, 1, _MATCHING),
    _spec(6, 1, ("multi_select",), 2),
    _spec(7, 1, _MATCHING),
    _spec(8, 1, ("short_text",)),
    # Блоки с общим условием по историческому источнику: 9–12 и 16–17
    # (шаблон группы — первый номер блока). Типы ответа не зависят от группы.
    _spec(9, 1, ("short_text",), group="9–12"),
    _spec(10, 1, ("short_text",), group="9–12"),
    _spec(11, 1, ("short_text",), group="9–12"),
    _spec(12, 1, ("multi_select",), group="9–12"),
    *(_spec(n, 2, ("extended",)) for n in range(13, 16)),
    _spec(16, 2, ("extended",), group="16–17"),
    _spec(17, 2, ("extended",), group="16–17"),
    *(_spec(n, 2, ("extended",)) for n in range(18, 23)),
}
_TASK_SPECS = {spec.exam_number: spec for spec in _TASK_SPECS}

PROFILE = SubjectProfile(
    code="history",
    name="История",
    part1_max=20,
    part2_max=23,
    default_source="manual",
    manual_review=True,
    task_specs=_TASK_SPECS,
)
