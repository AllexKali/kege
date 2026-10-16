"""Профиль предмета «Обществознание» (демоверсия ЕГЭ 2027).

Часть 1 (задания 1–16) проверяется автоматически, часть 2 (17–25) — вручную
по критериям. Максимумы по номерам заданы там, где они известны из ТЗ.
"""
from app.subjects.base import SubjectProfile, TaskSpec


def _spec(number: int, part: int, answer_types: tuple[str, ...], max_score=None) -> TaskSpec:
    return TaskSpec(
        exam_number=number,
        part=part,
        max_score=max_score,
        answer_types=answer_types,
    )


_MULTI_SELECT = ("multi_select",)
_MATCHING = ("matching",)
_TASK_SPECS = {
    *(_spec(n, 1, _MULTI_SELECT) for n in (1, 2, 4, 5, 7, 8, 9, 10, 11, 12, 14, 16)),
    *(_spec(n, 1, _MATCHING) for n in (3, 6, 13, 15)),
    *(_spec(n, 2, ("extended",)) for n in range(17, 26)),
}
_TASK_SPECS = {spec.exam_number: spec for spec in _TASK_SPECS}

PROFILE = SubjectProfile(
    code="social_studies",
    name="Обществознание",
    part1_max=28,
    part2_max=30,
    default_source="manual",
    manual_review=True,
    task_specs=_TASK_SPECS,
)
