"""Конфигурация дополнительных каналов сдачи задания.

Ученик может приложить к ответу комментарий, файлы решения и код. Какие
каналы разрешены, задаёт ``tasks.submission_config`` (JSONB). Здесь собраны
нормализация, валидация и вычисление эффективного конфига: в БД можно хранить
только включённые блоки, а код получает полный словарь с умолчаниями.

Конфиг не влияет на разметку основного ответа (``answer_spec``): это отдельный
слой «как сдавать», а не «что за задание».
"""
from __future__ import annotations

import copy
import re
from typing import Any, Optional

from app.core.config import settings

REVIEW_POLICIES = ("auto", "advisory", "manual")
CODE_MODES = ("manual", "auto")

DEFAULT_COMMENT = {
    "enabled": False,
    "required": False,
    "max_length": 2000,
    "prompt": "",
}
DEFAULT_FILES = {
    "enabled": False,
    "required": False,
    "max_count": 5,
    "max_bytes": settings.MEDIA_MAX_BYTES,
    "allowed_types": [],
    "allowed_extensions": [],
}
DEFAULT_CODE = {
    "enabled": False,
    "required": False,
    "language": "python",
    "starter_code": "",
    "max_bytes": 131072,
    "mode": "manual",
}

_LANGUAGE_RE = re.compile(r"^[a-zA-Z0-9_+#.-]{1,32}$")
_EXTENSION_RE = re.compile(r"^\.[a-z0-9]{1,12}$")


class SubmissionConfigError(ValueError):
    """Конфиг не прошёл валидацию (сообщение — для пользователя)."""


def _as_bool(value: Any, field: str) -> bool:
    if isinstance(value, bool):
        return value
    raise SubmissionConfigError(f"{field}: ожидается true/false")


def _as_int(value: Any, field: str, *, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise SubmissionConfigError(f"{field}: ожидается целое число")
    if value < minimum or value > maximum:
        raise SubmissionConfigError(f"{field}: допустимо от {minimum} до {maximum}")
    return value


def _as_str(value: Any, field: str, *, max_length: int) -> str:
    if not isinstance(value, str):
        raise SubmissionConfigError(f"{field}: ожидается строка")
    if len(value) > max_length:
        raise SubmissionConfigError(f"{field}: не длиннее {max_length} символов")
    return value


def _as_str_list(value: Any, field: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise SubmissionConfigError(f"{field}: ожидается список строк")
    return value


def _valid_block(value: Any, field: str) -> dict:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise SubmissionConfigError(f"{field}: ожидается объект")
    unknown = set(value) - set(_block_defaults(field))
    if unknown:
        raise SubmissionConfigError(
            f"{field}: неизвестные поля {', '.join(sorted(unknown))}"
        )
    return value


def _block_defaults(field: str) -> dict:
    if field == "comment":
        return DEFAULT_COMMENT
    if field == "files":
        return DEFAULT_FILES
    if field == "code":
        return DEFAULT_CODE
    return {}


def _normalize_comment(raw: dict) -> dict:
    block = {
        **DEFAULT_COMMENT,
        "enabled": _as_bool(raw.get("enabled", DEFAULT_COMMENT["enabled"]), "comment.enabled"),
        "required": _as_bool(raw.get("required", DEFAULT_COMMENT["required"]), "comment.required"),
        "max_length": _as_int(
            raw.get("max_length", DEFAULT_COMMENT["max_length"]),
            "comment.max_length",
            minimum=1,
            maximum=10000,
        ),
        "prompt": _as_str(
            raw.get("prompt", DEFAULT_COMMENT["prompt"]),
            "comment.prompt",
            max_length=255,
        ),
    }
    if block["required"] and not block["enabled"]:
        raise SubmissionConfigError("comment.required: канал должен быть включён")
    return block


def _normalize_files(raw: dict) -> dict:
    max_bytes = _as_int(
        raw.get("max_bytes", DEFAULT_FILES["max_bytes"]),
        "files.max_bytes",
        minimum=1,
        maximum=settings.MEDIA_MAX_BYTES,
    )
    allowed_types = _as_str_list(raw.get("allowed_types"), "files.allowed_types")
    allowed_extensions = [
        item.lower() for item in _as_str_list(
            raw.get("allowed_extensions"), "files.allowed_extensions"
        )
    ]
    for ext in allowed_extensions:
        if not _EXTENSION_RE.match(ext):
            raise SubmissionConfigError(
                f"files.allowed_extensions: «{ext}» должно выглядеть как .png"
            )
    block = {
        **DEFAULT_FILES,
        "enabled": _as_bool(raw.get("enabled", DEFAULT_FILES["enabled"]), "files.enabled"),
        "required": _as_bool(raw.get("required", DEFAULT_FILES["required"]), "files.required"),
        "max_count": _as_int(
            raw.get("max_count", DEFAULT_FILES["max_count"]),
            "files.max_count",
            minimum=1,
            maximum=20,
        ),
        "max_bytes": max_bytes,
        "allowed_types": allowed_types,
        "allowed_extensions": allowed_extensions,
    }
    if block["required"] and not block["enabled"]:
        raise SubmissionConfigError("files.required: канал должен быть включён")
    return block


def _normalize_code(raw: dict) -> dict:
    language = _as_str(
        raw.get("language", DEFAULT_CODE["language"]),
        "code.language",
        max_length=32,
    )
    if not _LANGUAGE_RE.match(language):
        raise SubmissionConfigError("code.language: недопустимое имя языка")
    mode = _as_str(raw.get("mode", DEFAULT_CODE["mode"]), "code.mode", max_length=16)
    if mode not in CODE_MODES:
        raise SubmissionConfigError("code.mode: допустимо manual или auto")
    block = {
        **DEFAULT_CODE,
        "enabled": _as_bool(raw.get("enabled", DEFAULT_CODE["enabled"]), "code.enabled"),
        "required": _as_bool(raw.get("required", DEFAULT_CODE["required"]), "code.required"),
        "language": language,
        "starter_code": _as_str(
            raw.get("starter_code", DEFAULT_CODE["starter_code"]),
            "code.starter_code",
            max_length=100000,
        ),
        "max_bytes": _as_int(
            raw.get("max_bytes", DEFAULT_CODE["max_bytes"]),
            "code.max_bytes",
            minimum=1,
            maximum=1048576,
        ),
        "mode": mode,
    }
    if block["required"] and not block["enabled"]:
        raise SubmissionConfigError("code.required: канал должен быть включён")
    return block


def normalize_submission_config(value: Any) -> Optional[dict]:
    """Проверяет и дополняет конфиг умолчаниями.

    ``None``/пустой объект означают «как раньше»: дополнительных каналов нет.
    Возвращает полный словарь либо ``None``.
    """
    if value is None:
        return None
    if not isinstance(value, dict):
        raise SubmissionConfigError("submission_config: ожидается объект")
    if not value:
        return None

    unknown = set(value) - {"review_policy", "comment", "files", "code"}
    if unknown:
        raise SubmissionConfigError(
            f"submission_config: неизвестные поля {', '.join(sorted(unknown))}"
        )

    comment = _normalize_comment(_valid_block(value.get("comment"), "comment"))
    files = _normalize_files(_valid_block(value.get("files"), "files"))
    code = _normalize_code(_valid_block(value.get("code"), "code"))

    raw_policy = value.get("review_policy")
    if raw_policy is None:
        # Включённые файлы/код по умолчанию требуют ручной проверки: иначе
        # ученик мог бы приложить решение, которое никто не увидит.
        review_policy = "manual" if (files["enabled"] or code["enabled"]) else "auto"
    else:
        if not isinstance(raw_policy, str) or raw_policy not in REVIEW_POLICIES:
            raise SubmissionConfigError(
                "review_policy: допустимо auto, advisory или manual"
            )
        review_policy = raw_policy

    return {
        "review_policy": review_policy,
        "comment": comment,
        "files": files,
        "code": code,
    }


def clean_submission_config(value: Any) -> Optional[dict]:
    """Проверяет конфиг и возвращает его в исходном (частичном) виде для БД.

    В отличие от ``normalize_submission_config``, не подставляет умолчания:
    храним только явно заданные ключи. Иначе ``files.enabled = false`` из
    умолчаний перекрыл бы включённые файлы, унаследованные от варианта.
    """
    normalize_submission_config(value)  # проверка; результат здесь не нужен
    if not value:
        return None
    return copy.deepcopy(value)


def merge_submission_config(variant: Any, task: Any) -> Optional[dict]:
    """Сливает конфиг варианта и задания до нормализации.

    Задание переопределяет только явно указанные ключи, остальные секции и
    поля наследуются от варианта. ``None`` у задания означает полное
    наследование, ``None`` у варианта — только настройки задания.

    Слияние делается до ``normalize_submission_config``: иначе умолчания
    нормализации (например, ``files.enabled = false``) затёрли бы
    унаследованные значения варианта.
    """
    base = variant if isinstance(variant, dict) else None
    override = task if isinstance(task, dict) else None
    if base is None and override is None:
        return None
    if base is None:
        return dict(override)
    if override is None:
        return dict(base)

    merged: dict = {}
    # Явно заданная политика задания важнее; иначе наследуем политику варианта.
    if override.get("review_policy") is not None:
        merged["review_policy"] = override["review_policy"]
    elif base.get("review_policy") is not None:
        merged["review_policy"] = base["review_policy"]

    for block in ("comment", "files", "code"):
        base_block = base.get(block)
        override_block = override.get(block)
        if isinstance(base_block, dict) and isinstance(override_block, dict):
            merged[block] = {**base_block, **override_block}
        elif isinstance(override_block, dict):
            merged[block] = dict(override_block)
        elif isinstance(base_block, dict):
            merged[block] = dict(base_block)
    return merged


def resolve_submission_config(variant: Any, task: Any) -> dict:
    """Итоговый конфиг задания с учётом варианта и умолчаний."""
    return effective_submission_config(merge_submission_config(variant, task))


def validate_submission_config(value: Any) -> list[str]:
    """Возвращает список ошибок (пустой — конфиг корректен)."""
    try:
        normalize_submission_config(value)
    except SubmissionConfigError as exc:
        return [str(exc)]
    return []


def effective_submission_config(value: Any) -> dict:
    """Полный конфиг с умолчаниями; ``None`` — каналы выключены."""
    try:
        normalized = normalize_submission_config(value)
    except SubmissionConfigError:
        # В БД лежит конфиг, записанный более старой/новой версией кода.
        # Не ломаем прохождение из-за него: работаем с безопасными умолчаниями.
        normalized = None
    if normalized is None:
        return {
            "review_policy": "auto",
            "comment": dict(DEFAULT_COMMENT),
            "files": dict(DEFAULT_FILES),
            "code": dict(DEFAULT_CODE),
        }
    return normalized


def is_manual_review(config: dict) -> bool:
    """Нужна ли ручная проверка по конфигу сдачи."""
    return config.get("review_policy") == "manual"


def extends_manual_review(
    task,
    config: Optional[dict] = None,
    variant_config: Optional[dict] = None,
) -> bool:
    """Уходит ли ответ на ручную проверку.

    Часть 1 экзамена всегда проверяется автоматически: файлы, код и
    комментарий — дополнительные каналы для обратной связи учителя, но они не
    блокируют балл и не переводят ответ в ``на_проверке``. Поэтому
    ``review_policy`` (включая ``manual``) действует только как «показать
    учителю» и не влияет на ожидание проверки.

    Часть 2 (и развёрнутый ответ вне Части 1) всегда проверяется вручную,
    независимо от ``review_policy``. ``config``/``variant_config`` остаются в
    сигнатуре для совместимости с существующими вызовами и снимками попытки.
    """
    if task.part == 1:
        return False
    return task.part == 2 or task.answer_type == "extended"
