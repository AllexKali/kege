"""Профиль предмета «Информатика».

Информатика — первый профиль платформы: 27 заданий с кратким ответом,
задания 26 и 27 оцениваются в два первичных балла. Исторический источник
вариантов — kompege.ru. Поведение полностью совпадает с прежним.
"""
from app.subjects.base import SubjectProfile, TaskSpec

# Задания 26 и 27 по спецификации ФИПИ весят два первичных балла.
_TWO_POINT_NUMBERS = frozenset({26, 27})

_TASK_SPECS = {
    number: TaskSpec(
        exam_number=number,
        part=1,
        max_score=2 if number in _TWO_POINT_NUMBERS else 1,
        # Информатика использует обычный ввод и таблицу (задания 25–27).
        answer_types=("text", "table"),
    )
    for number in range(1, 28)
}

PROFILE = SubjectProfile(
    code="informatics",
    name="Информатика",
    part1_max=27,  # 25 заданий по 1 баллу + 2 задания по 2 балла
    part2_max=0,
    default_source="kompege",
    manual_review=False,
    task_specs=_TASK_SPECS,
)
