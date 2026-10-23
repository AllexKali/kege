"""Базовая модель профиля предмета.

Профиль предмета описывает структуру экзамена (части, номера заданий,
максимумы баллов и допустимые типы ответов) и настраивается в коде, а не в БД.
В справочнике ``subjects`` хранится только код, название и признак активности.

Ядро платформы не ветвится по коду предмета: все предметные различия вынесены
в профили и реестры (стратегии проверки, виджеты ответов).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass(frozen=True)
class TaskSpec:
    """Описание одного номера экзаменационного задания в профиле предмета."""

    exam_number: int
    part: int
    # Номинальный максимум баллов; None — если в первой версии не задан жёстко.
    max_score: Optional[float] = None
    # Допустимые типы ответа для этого номера.
    answer_types: tuple[str, ...] = ("text",)
    # Метка номерной группы («19–21», «9–12», «16–17»), если номер входит в
    # блок заданий с общим условием. Одинаковая на всех номерах блока; шаблон
    # группы — первый (наименьший) номер с этой меткой. None — сольный номер.
    # Группа описывает структуру экзамена: конкретное общее условие (stimulus)
    # учитель создаёт и назначает сам, привязка не обязательна.
    group: Optional[str] = None

    @property
    def is_grouped(self) -> bool:
        """Номер объявлен групповым (блок с общим условием)."""
        return self.group is not None


@dataclass(frozen=True)
class SubjectProfile:
    """Профиль предмета."""

    code: str
    name: str
    # 1 — краткий ответ, 2 — развёрнутый (ручная проверка).
    part1_max: float = 0
    part2_max: float = 0
    # Источник вариантов по умолчанию: kompege / manual / json_import.
    default_source: str = "manual"
    # Есть ли в предмете задания с ручной проверкой (Часть 2).
    manual_review: bool = False
    task_specs: dict[int, TaskSpec] = field(default_factory=dict)

    @property
    def exam_task_count(self) -> int:
        """Число номеров заданий в полном варианте."""
        return len(self.task_specs)

    @property
    def max_primary_score(self) -> float:
        """Максимум первичного балла за полный вариант.

        У части предметов максимумы известны не для всех номеров
        (``TaskSpec.max_score is None``), поэтому сумма по заданиям может быть
        меньше официального итога. Берём наибольшее из суммы по частям и суммы
        известных максимумов заданий.
        """
        by_parts = float(self.part1_max) + float(self.part2_max)
        by_tasks = sum(float(spec.max_score or 0) for spec in self.task_specs.values())
        return max(by_parts, by_tasks)

    def task_spec(self, exam_number: int) -> Optional[TaskSpec]:
        return self.task_specs.get(exam_number)

    def group_specs(self, group: str) -> list[TaskSpec]:
        """Номера одного блока с общим условием (по метке группы)."""
        return sorted(
            (spec for spec in self.task_specs.values() if spec.group == group),
            key=lambda spec: spec.exam_number,
        )

    def group_numbers(self, exam_number: int) -> list[int]:
        """Номера блока, в который входит ``exam_number`` (пусто — сольное).

        Шаблон группы — первый (наименьший) номер блока.
        """
        spec = self.task_spec(exam_number)
        if spec is None or spec.group is None:
            return []
        return [item.exam_number for item in self.group_specs(spec.group)]

    def validate_task(
        self,
        *,
        exam_number: Optional[int],
        part: Optional[int] = None,
        max_score: Optional[float] = None,
        answer_type: Optional[str] = None,
        kind: str = "exam",
    ) -> list[str]:
        """Проверяет параметры задания по профилю.

        Возвращает список понятных сообщений об ошибках (пустой список — всё в
        порядке). Для тематических подборок (``kind='topic'``) допустимо любое
        подмножество номеров, поэтому наличие номера в профиле не требуется.
        """
        errors: list[str] = []

        if exam_number is None or exam_number < 1:
            errors.append("Номер задания (exam_number) должен быть положительным числом")
            return errors

        spec = self.task_specs.get(exam_number)
        if spec is None:
            if kind == "exam":
                errors.append(
                    f"В полном варианте по предмету «{self.name}» нет задания №{exam_number}"
                )
            return errors

        if part is not None and part != spec.part:
            errors.append(
                f"Задание №{exam_number} относится к части {spec.part}, а не к части {part}"
            )

        if max_score is not None and spec.max_score is not None and float(max_score) != float(spec.max_score):
            errors.append(
                f"Максимум баллов за задание №{exam_number} — {spec.max_score}, "
                f"а передано {max_score}"
            )

        if answer_type is not None and answer_type not in spec.answer_types:
            allowed = ", ".join(spec.answer_types)
            errors.append(
                f"Для задания №{exam_number} допустимые типы ответа: {allowed}, "
                f"а передан «{answer_type}»"
            )

        return errors
