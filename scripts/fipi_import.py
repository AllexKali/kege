"""Импорт подборки заданий ФИПИ в базу знаний (CLI).

Забирает задания из открытого банка ege.fipi.ru по предмету, теме (КЭС) и
лимиту, переиспользует уже импортированные задания (по GUID ФИПИ) и создаёт
вариант-подборку в статусе черновика. Ответы ФИПИ не отдаёт — учитель заполняет
их в интерфейсе, после чего публикует вариант и назначает ученикам.

Запуск (в контейнере backend, из корня проекта)::

    docker compose exec -T web python scripts/fipi_import.py \
        --proj Обществознание --subject social_studies \
        --theme 3.8 --limit 20

    # из ранее сохранённого дампа парсера
    docker compose exec -T web python scripts/fipi_import.py \
        --json soc.json --subject social_studies --limit 20

    # список уже разобранных предметов/типов заданий
    python scripts/fipi_import.py --list-subjects
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import sys
from pathlib import Path
from typing import Any, Optional

from sqlalchemy import select

# При запуске как ``python scripts/fipi_import.py`` в sys.path попадает только
# каталог scripts, поэтому корень проекта добавляем вручную — иначе не
# импортируется пакет ``app``.
REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from fipi_bank_parser import PROJECTS, QKINDS, FipiBank

from app.core.database import AsyncSessionLocal
from app.models.models import User
from app.services.fipi_importer import import_fipi_selection

# Предметы платформы, для которых есть встроенный профиль.
SUBJECT_CODES: dict[str, str] = {
    "Обществознание": "social_studies",
    "История": "history",
    "Информатика и ИКТ": "informatics",
}
SUBJECT_BY_CODE: dict[str, str] = {code: name for name, code in SUBJECT_CODES.items()}


def _proj_name(value: str) -> str:
    """Принимает название предмета или proj-код из парсера."""
    if value in PROJECTS:
        return value
    for name, code in PROJECTS.items():
        if code == value:
            return name
    raise SystemExit(f"Неизвестный предмет: {value}. См. --list-subjects")


def _subject_code(proj_name: str, explicit: Optional[str]) -> str:
    if explicit:
        if explicit not in SUBJECT_BY_CODE:
            raise SystemExit(
                f"Предмет «{explicit}» не поддерживается платформой. "
                f"Доступны: {', '.join(sorted(SUBJECT_BY_CODE))}"
            )
        return explicit
    code = SUBJECT_CODES.get(proj_name)
    if not code:
        raise SystemExit(
            f"Для предмета «{proj_name}» нет профиля платформы. "
            f"Поддерживаются: {', '.join(sorted(SUBJECT_BY_CODE))}"
        )
    return code


def _read_json(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise SystemExit("JSON должен содержать список заданий (--dump парсера)")
    return [item for item in data if isinstance(item, dict) and item.get("kind") == "task"]


def _read_exam_numbers(path: Optional[Path]) -> dict[str, int]:
    if not path:
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit("Файл --exam-numbers должен быть объектом {guid: номер}")
    result: dict[str, int] = {}
    for key, value in data.items():
        try:
            result[str(key).strip().lower()] = int(value)
        except (TypeError, ValueError):
            raise SystemExit(f"Некорректный номер задания для {key}: {value}")
    return result


async def _resolve_author(username: Optional[str]) -> Optional[object]:
    """Автор импортированных заданий: явный username или первый администратор."""
    async with AsyncSessionLocal() as session:
        if username:
            user = (
                await session.execute(select(User).where(User.username == username))
            ).scalar_one_or_none()
            if user is None:
                raise SystemExit(f"Пользователь не найден: {username}")
            return user.id
        user = (
            await session.execute(
                select(User).where(User.roles.any(name="admin")).limit(1)
            )
        ).scalar_one_or_none()
        return user.id if user is not None else None


def _collect_tasks(args: argparse.Namespace) -> list[dict[str, Any]]:
    if args.json:
        return _read_json(args.json)
    bank = FipiBank(args.proj, delay=args.delay, insecure=not args.verify_ssl)
    pages = max(1, math.ceil(args.limit / 100))
    result: list[dict[str, Any]] = []
    for task in bank.tasks(max_pages=pages, theme=args.theme, qkind=args.qkind):
        result.append(task)
        if len(result) >= args.limit:
            break
    return result


async def _run(args: argparse.Namespace) -> int:
    tasks = _collect_tasks(args)[: args.limit]
    if not tasks:
        print("Задания не найдены (проверьте тему/тип задания).")
        return 1
    if args.dry_run:
        print(f"Найдено заданий: {len(tasks)} (dry-run, БД не изменялась)")
        for task in tasks[:5]:
            print(f"  {task.get('number')} | {task.get('answer_type')} | {task.get('guid')}")
        return 0

    subject = _subject_code(_proj_name(args.proj) if args.proj else "", args.subject)
    author_id = await _resolve_author(args.author)
    async with AsyncSessionLocal() as session:
        result = await import_fipi_selection(
            session,
            subject=subject,
            tasks=tasks,
            title=args.title,
            kind=args.kind,
            author_id=author_id,
            exam_numbers=_read_exam_numbers(args.exam_numbers),
            theme=args.theme,
        )
    print(
        "Импорт ФИПИ завершён:\n"
        f"  вариант: #{result.test_template_id} «{result.title}»\n"
        f"  новых заданий: {result.imported}, переиспользовано: {result.reused}, "
        f"уже были в варианте: {result.already_in_variant}, пропущено: {result.skipped}\n"
        f"  всего в варианте: {result.tasks_total}, черновиков: {result.drafts}\n"
        "  статус: "
        + ("опубликован" if result.is_published else "черновик — заполните ответы")
    )
    if result.drafts:
        print(
            "Дальше: откройте вариант в конструкторе, заполните ответы у заданий "
            "и нажмите «Опубликовать вариант». До публикации назначить его нельзя."
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Импорт подборки заданий ФИПИ в базу знаний")
    ap.add_argument("--proj", help="предмет ФИПИ (см. --list-subjects) или proj-код")
    ap.add_argument("--subject", help="код предмета платформы: social_studies / history / informatics")
    ap.add_argument("--theme", default="", help="коды КЭС через запятую, напр. 3.8")
    ap.add_argument("--qkind", default="", help="тип задания ФИПИ, напр. ILI_STD_SHORT")
    ap.add_argument("--limit", type=int, default=20, help="сколько заданий импортировать (по умолчанию 20)")
    ap.add_argument("--title", help="название варианта (по умолчанию «ФИПИ · предмет · тема»)")
    ap.add_argument("--kind", default="topic", choices=["topic", "exam"], help="вид варианта")
    ap.add_argument("--author", help="username автора заданий (по умолчанию первый администратор)")
    ap.add_argument("--exam-numbers", type=Path, help="JSON {guid: номер КИМ} для простановки номеров")
    ap.add_argument("--json", type=Path, help="импортировать из дампа парсера вместо сети")
    ap.add_argument("--dry-run", action="store_true", help="только показать, что будет импортировано")
    ap.add_argument("--delay", type=float, default=0.5, help="пауза между запросами к ФИПИ, сек")
    ap.add_argument("--verify-ssl", action="store_true", help="проверять сертификат ege.fipi.ru")
    ap.add_argument("--list-subjects", action="store_true", help="показать предметы и типы заданий")
    args = ap.parse_args(argv)

    if args.list_subjects:
        for name, proj in PROJECTS.items():
            code = SUBJECT_CODES.get(name)
            print(f"{name:34} {proj}  {('-> ' + code) if code else ''}")
        print("\nТипы заданий (--qkind):")
        for code, label in QKINDS.items():
            print(f"  {code:24} {label}")
        return 0
    if not args.proj and not args.json:
        ap.error("нужен --proj или --json")
    if args.limit < 1:
        ap.error("--limit должен быть больше нуля")

    return asyncio.run(_run(args))


if __name__ == "__main__":
    if sys.platform.startswith("win"):
        # asyncpg на Windows требует SelectorEventLoop.
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    raise SystemExit(main())
