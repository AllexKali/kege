"""Доступ к открытому банку ФИПИ из HTTP-API.

Браузер не может сам скачать задания с ``ege.fipi.ru``: сайт отдаёт
windows-1251, требует серверную cookie-сессию для фильтров и использует
сертификат российского УЦ. Поэтому парсер ``scripts/fipi_bank_parser.py``
(стандартная библиотека, без зависимостей) загружается здесь и запускается в
отдельном потоке: FastAPI не должен блокировать event loop сетевыми запросами.

Сервис не пишет в БД — только возвращает задания в формате импортёра
(:mod:`app.services.fipi_importer`).
"""
from __future__ import annotations

import importlib.util
from dataclasses import dataclass
from functools import lru_cache
from itertools import islice
from pathlib import Path
from typing import Any, Optional

from app.subjects import get_profile

# Предметы ФИПИ, для которых в платформе есть встроенный профиль.
# Остальные предметы банка импортировать нельзя: некуда сопоставить
# номера КИМ, части и типы ответов.
FIPI_SUBJECTS: dict[str, str] = {
    "Обществознание": "social_studies",
    "История": "history",
    "Информатика и ИКТ": "informatics",
}
SUBJECT_TO_FIPI: dict[str, str] = {
    subject: name for name, subject in FIPI_SUBJECTS.items()
}

PARSER_PATH = Path(__file__).resolve().parents[2] / "scripts" / "fipi_bank_parser.py"


@dataclass
class FipiFetchResult:
    """Задания, забранные из банка, и общее число заданий по фильтру."""

    tasks: list[dict[str, Any]]
    total_in_bank: Optional[int]


@lru_cache(maxsize=1)
def _parser_module():
    """Загружает парсер из ``scripts/`` (он не является Python-пакетом)."""
    if not PARSER_PATH.exists():
        raise RuntimeError(f"Парсер ФИПИ не найден: {PARSER_PATH}")
    spec = importlib.util.spec_from_file_location("_kege_fipi_bank_parser", PARSER_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError("Не удалось загрузить парсер ФИПИ")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fipi_subject_name(subject: str) -> Optional[str]:
    """Название предмета в ФИПИ по коду предмета платформы."""
    return SUBJECT_TO_FIPI.get(subject)


def supported_subjects() -> list[dict[str, str]]:
    """Предметы, доступные для импорта, с названиями профилей платформы."""
    result: list[dict[str, str]] = []
    for fipi_name, subject in FIPI_SUBJECTS.items():
        profile = get_profile(subject)
        result.append(
            {
                "subject": subject,
                "fipi": fipi_name,
                "label": profile.name if profile is not None else fipi_name,
            }
        )
    return result


def qkind_options() -> list[dict[str, str]]:
    """Типы заданий ФИПИ для фильтра ``qkind``."""
    qkinds: dict[str, str] = _parser_module().QKINDS
    return [{"value": code, "label": label} for code, label in qkinds.items()]


def qkind_codes() -> set[str]:
    return set(_parser_module().QKINDS)


def fetch_tasks(
    *,
    subject: str,
    theme: str = "",
    qkind: str = "",
    qid: str = "",
    limit: int = 20,
    delay: float = 0.2,
    timeout: float = 20.0,
) -> FipiFetchResult:
    """Скачивает до ``limit`` заданий из банка ФИПИ (синхронно).

    ``qid`` — номер задания в банке (например, ``4F4A4E``): если он задан,
    банк ищет ровно это задание. ``theme``/``qkind`` в этом случае обычно не
    нужны — вызывающая сторона очищает их, чтобы фильтры не противоречили ID.

    Вызывать через ``asyncio.to_thread``: внутри сетевые запросы ``urllib`` и
    паузы между страницами. ``limit`` ограничен вызывающей стороной.
    """
    fipi_name = fipi_subject_name(subject)
    if fipi_name is None:
        raise ValueError(f"Предмет «{subject}» не поддерживается импортом ФИПИ")

    bank_module = _parser_module()
    bank = bank_module.FipiBank(
        fipi_name,
        pagesize=100,
        delay=delay,
        timeout=timeout,
    )
    pages = max(1, -(-limit // bank.pagesize))
    tasks = list(
        islice(
            bank.tasks(
                max_pages=pages,
                theme=(theme or "").strip(),
                qkind=(qkind or "").strip(),
                qid=(qid or "").strip(),
            ),
            limit,
        )
    )
    return FipiFetchResult(tasks=tasks, total_in_bank=bank.total)
