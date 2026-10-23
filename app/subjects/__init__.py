"""Реестр профилей предметов.

Ядро платформы выбирает профиль по коду предмета из этого реестра. Чтобы
добавить новый предмет, достаточно создать пакет ``app/subjects/<код>/`` с
объектом ``PROFILE`` и импортировать его здесь — правки ядра не нужны.

Дополнительно реестр поддерживает предметы, созданные администратором через
интерфейс: их структура хранится в БД (``subject_profiles``), а максимумы
отдельных номеров могут переопределяться (``subject_task_settings``). Такие
данные накладываются на встроенные профили при загрузке.
"""
from __future__ import annotations

from dataclasses import replace
from typing import Iterable

from app.subjects.base import SubjectProfile, TaskSpec
from app.subjects import history, informatics, social_studies

_PROFILES: dict[str, SubjectProfile] = {}
# Встроенные профили в исходном виде: нужны для сброса переопределений.
_STATIC_PROFILES: dict[str, SubjectProfile] = {}


def register_profile(profile: SubjectProfile) -> SubjectProfile:
    """Регистрирует профиль предмета (повторная регистрация перезаписывает)."""
    _PROFILES[profile.code] = profile
    return profile


def get_profile(code: str) -> SubjectProfile | None:
    """Профиль по коду предмета (или ``None``, если предмет неизвестен)."""
    return _PROFILES.get(code)


def all_profiles() -> list[SubjectProfile]:
    """Все зарегистрированные профили."""
    return list(_PROFILES.values())


def profile_codes() -> tuple[str, ...]:
    """Коды всех зарегистрированных предметов."""
    return tuple(_PROFILES)


def reset_profiles() -> None:
    """Возвращает реестр к встроенным профилям (без записей из БД)."""
    _PROFILES.clear()
    _PROFILES.update(_STATIC_PROFILES)


def build_profile(
    *,
    code: str,
    name: str,
    part1_max: float = 0,
    part2_max: float = 0,
    default_source: str = "manual",
    manual_review: bool = False,
    task_specs: dict[int, TaskSpec] | None = None,
) -> SubjectProfile:
    """Собирает профиль предмета из структуры, сохранённой в БД."""
    return SubjectProfile(
        code=code,
        name=name,
        part1_max=part1_max,
        part2_max=part2_max,
        default_source=default_source,
        manual_review=manual_review,
        task_specs=dict(task_specs or {}),
    )


def apply_max_score_overrides(
    profile: SubjectProfile, overrides: dict[int, float]
) -> SubjectProfile:
    """Возвращает копию профиля с переопределёнными максимумами номеров."""
    if not overrides:
        return profile
    specs = dict(profile.task_specs)
    for exam_number, max_score in overrides.items():
        spec = specs.get(exam_number)
        if spec is None:
            continue
        specs[exam_number] = replace(spec, max_score=float(max_score))
    return replace(profile, task_specs=specs)


def spec_to_dict(spec: TaskSpec) -> dict:
    """Представление ``TaskSpec`` для JSONB."""
    return {
        "exam_number": spec.exam_number,
        "part": spec.part,
        "max_score": spec.max_score,
        "answer_types": list(spec.answer_types),
        "group": spec.group,
    }


def spec_from_dict(data: dict) -> TaskSpec:
    """Восстанавливает ``TaskSpec`` из JSONB (с разумными значениями по умолчанию)."""
    return TaskSpec(
        exam_number=int(data["exam_number"]),
        part=int(data.get("part", 1)),
        max_score=(
            float(data["max_score"]) if data.get("max_score") is not None else None
        ),
        answer_types=tuple(data.get("answer_types") or ("text",)),
        group=data.get("group"),
    )


def profile_from_record(record) -> SubjectProfile:
    """Профиль из ORM-записи ``SubjectProfileRecord``."""
    specs = {
        spec.exam_number: spec
        for spec in (spec_from_dict(item) for item in (record.task_specs or []))
    }
    return build_profile(
        code=record.code,
        name=record.subject.name if getattr(record, "subject", None) is not None else record.code,
        part1_max=record.part1_max,
        part2_max=record.part2_max,
        default_source=record.default_source,
        manual_review=record.manual_review,
        task_specs=specs,
    )


async def load_profiles_from_db(session) -> None:
    """Перечитывает профили из БД и регистрирует их поверх встроенных.

    Вызывается при старте приложения и после изменений администратора. Ошибки
    чтения не должны ронять приложение: в этом случае остаются встроенные
    профили (поведение платформы до появления настраиваемых предметов).
    """
    from sqlalchemy import select

    from app.models.models import SubjectProfileRecord, SubjectTaskSetting

    reset_profiles()

    records = (
        await session.execute(
            select(SubjectProfileRecord).order_by(SubjectProfileRecord.code)
        )
    ).scalars().all()
    for record in records:
        register_profile(profile_from_record(record))

    settings = (
        await session.execute(select(SubjectTaskSetting))
    ).scalars().all()
    overrides: dict[str, dict[int, float]] = {}
    for setting in settings:
        overrides.setdefault(setting.subject, {})[setting.exam_number] = setting.max_score
    for code, values in overrides.items():
        profile = get_profile(code)
        if profile is not None:
            register_profile(apply_max_score_overrides(profile, values))


def _register_static(profiles: Iterable[SubjectProfile]) -> None:
    for profile in profiles:
        _STATIC_PROFILES[profile.code] = profile
        register_profile(profile)


_register_static(module.PROFILE for module in (informatics, history, social_studies))


__all__ = [
    "SubjectProfile",
    "TaskSpec",
    "register_profile",
    "get_profile",
    "all_profiles",
    "profile_codes",
    "reset_profiles",
    "build_profile",
    "apply_max_score_overrides",
    "spec_to_dict",
    "spec_from_dict",
    "profile_from_record",
    "load_profiles_from_db",
]
