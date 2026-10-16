"""Реестр профилей предметов.

Ядро платформы выбирает профиль по коду предмета из этого реестра. Чтобы
добавить новый предмет, достаточно создать пакет ``app/subjects/<код>/`` с
объектом ``PROFILE`` и импортировать его здесь — правки ядра не нужны.
"""
from __future__ import annotations

from app.subjects.base import SubjectProfile, TaskSpec
from app.subjects import history, informatics, social_studies

_PROFILES: dict[str, SubjectProfile] = {}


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


for _module in (informatics, history, social_studies):
    register_profile(_module.PROFILE)


__all__ = [
    "SubjectProfile",
    "TaskSpec",
    "register_profile",
    "get_profile",
    "all_profiles",
    "profile_codes",
]
