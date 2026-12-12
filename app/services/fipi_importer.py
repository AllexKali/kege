"""Импорт заданий открытого банка ФИПИ (ege.fipi.ru/bank) в базу знаний.

Модуль принимает задания в формате парсера ``scripts/fipi_bank_parser.py``
(словари с ``guid``, ``statement_html``, ``items``, ``options`` и т.д.) и:

* переиспользует уже импортированные задания по ``external_guid`` (GUID ФИПИ) —
  повторный импорт не создаёт дублей, а берёт задание из базы знаний;
* переиспользует общие условия (``stimuli``) по хэшу содержимого;
* находит или создаёт тематический вариант ФИПИ (``source='fipi'``) и
  добавляет в него только недостающие задания;
* создаёт задания-черновики: без ответа автоматически проверяемое задание
  остаётся ``is_published=False``, пока учитель не заполнит ключ.

Ответы на ФИПИ не публикуются, поэтому импорт всегда создаёт черновики для
заданий с автопроверкой (``KEY_REQUIRED_TYPES``). Учитель заполняет ключи и
публикует вариант (``POST /api/v1/tasks/variants/{id}/publish``).
"""
from __future__ import annotations

import hashlib
import logging
import re
import uuid
import urllib.parse
from dataclasses import dataclass
from typing import Any, Iterable, Optional

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import Stimulus, Task, TaskFile, TestTemplate, TestTemplateTask
from app.schemas.answer_spec import KEY_REQUIRED_TYPES
from app.services.media_service import store_media
from app.services.numbering import next_stimulus_kb_number, next_task_kb_number
from app.subjects import get_profile

logger = logging.getLogger(__name__)

FIPI_SOURCE = "fipi"
FIPI_ROOT = "https://ege.fipi.ru/"
FIPI_BANK = "https://ege.fipi.ru/bank/"

# Вид ответа из парсера (``answer_kind``) -> тип ответа платформы.
# «Выбор ответа» и «выбор ответов» оба показываются виджетом multi_select:
# отдельного single-choice виджета в реестре платформы нет.
ANSWER_TYPE_MAP: dict[str, str] = {
    "single": "multi_select",
    "multiple": "multi_select",
    "text": "short_text",
    "extended": "extended",
    "matching": "matching",
    "sequence": "sequence_order",
    "distribution": "gap_table",
    "term_placement": "gap_table",
}

_LETTER_RE = re.compile(r"^[А-ЯЁA-Z]$")
_SCRIPT_RE = re.compile(r"(?is)<script[^>]*>([\s\S]*?)</script>")
_PICTURE_RE = re.compile(
    r"(ShowPicture[A-Za-z0-9]*)\s*\(\s*'([^']*)'\s*(?:,\s*'([^']*)')?"
)
_IMG_RE = re.compile(r"(?i)<img[^>]+src=['\"]([^'\"]+)['\"]")
_TAG_RE = re.compile(r"<[^>]+>")
_SPACES_RE = re.compile(r"[ \t]+")


@dataclass
class FipiImportResult:
    """Итог импорта выбранных заданий в вариант."""

    test_template_id: int
    title: str
    subject: str
    kind: str
    imported: int = 0
    reused: int = 0
    already_in_variant: int = 0
    skipped: int = 0
    tasks_total: int = 0
    drafts: int = 0
    is_published: bool = False


@dataclass
class FipiKnowledgeImportResult:
    """Итог импорта заданий ФИПИ в базу знаний (без варианта)."""

    subject: str
    imported: int = 0
    reused: int = 0
    skipped: int = 0
    drafts: int = 0


def task_is_ready(answer_type: str, key: Optional[str]) -> bool:
    """Готово ли задание к публикации (для автопроверки нужен непустой ключ)."""
    return answer_type not in KEY_REQUIRED_TYPES or bool((key or "").strip())


def _plain(fragment: str) -> str:
    text = _TAG_RE.sub(" ", fragment or "")
    text = (
        text.replace("&nbsp;", " ")
        .replace("&laquo;", "«")
        .replace("&raquo;", "»")
        .replace("&mdash;", "—")
        .replace("&ndash;", "–")
        .replace("&quot;", '"')
        .replace("&amp;", "&")
    )
    return _SPACES_RE.sub(" ", text).strip()


def _abs(base: str, path: str) -> str:
    return urllib.parse.urljoin(base, (path or "").replace(". ", ".").strip())


def _picture_to_img(func: str, first: str, second: Optional[str], files_location: str) -> str:
    """Превращает вызов ShowPicture* в обычный <img> с абсолютным URL."""
    stimulus_base = urllib.parse.urljoin(FIPI_BANK, files_location) if files_location else FIPI_BANK
    if func.startswith("ShowPictureQ"):
        base, src = FIPI_ROOT, first
    else:
        base, src = stimulus_base, first
    if not re.search(r"\.(jpe?g|png|gif|svg|bmp|webp)$", src or "", re.I):
        return ""
    url = _abs(base, src)
    return f'<img src="{url}" alt="" loading="lazy">'


def render_pictures(fragment: str, files_location: str = "") -> str:
    """Заменяет ``document.write(ShowPicture...)`` на теги ``<img>``.

    На ФИПИ содержательные рисунки вставляются скриптом, поэтому в платформе
    их нужно превратить в обычные картинки. Ссылки остаются абсолютными на
    ege.fipi.ru — при необходимости учитель может заменить их вложениями.
    """
    if not fragment:
        return ""

    def _replace_script(match: re.Match[str]) -> str:
        inner = match.group(1) or ""
        images = [
            _picture_to_img(m.group(1), m.group(2), m.group(3), files_location)
            for m in _PICTURE_RE.finditer(inner)
        ]
        return "".join(image for image in images if image)

    fragment = _SCRIPT_RE.sub(_replace_script, fragment)
    # На случай вызовов вне <script>.
    fragment = _PICTURE_RE.sub(
        lambda m: _picture_to_img(m.group(1), m.group(2), m.group(3), files_location),
        fragment,
    )
    return fragment


def _clean_html(fragment: str, files_location: str = "") -> str:
    fragment = render_pictures(fragment or "", files_location)
    fragment = re.sub(r"<span>\s*</span>", "", fragment)
    fragment = re.sub(r"<a\s+name=\"[^\"]*\"></a>", "", fragment)
    fragment = re.sub(r"\s*\n\s*", "\n", fragment)
    return fragment.strip()


def _items(task: dict[str, Any]) -> list[dict[str, str]]:
    result: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in task.get("items") or []:
        label = str(item.get("label") or "").strip()
        text = str(item.get("text") or "").strip()
        if not label or not text or label in seen:
            continue
        seen.add(label)
        result.append({"label": label, "text": text})
    return result


def _options(task: dict[str, Any]) -> list[str]:
    result: list[str] = []
    for option in task.get("options") or []:
        text = str(option.get("text") or "").strip()
        if text:
            result.append(text)
    if not result:
        result = [item["text"] for item in _items(task) if item["label"].isdigit()]
    return result


def _answer_spec(task: dict[str, Any], answer_type: str) -> Optional[dict[str, Any]]:
    """Строит ``answer_spec`` под виджет платформы из разметки ФИПИ."""
    items = _items(task)
    options = _options(task)

    if answer_type == "multi_select":
        return {"options": options} if options else None

    if answer_type == "matching":
        rows = [item["label"] for item in items if _LETTER_RE.match(item["label"])]
        numbers = [item["text"] for item in items if item["label"].isdigit()]
        choices = numbers or options
        return {"rows": rows, "options": choices} if rows and choices else None

    if answer_type == "sequence_order":
        texts = [item["text"] for item in items]
        return {"items": texts} if texts else None

    if answer_type == "gap_table":
        cells = [str(gap) for gap in task.get("gaps") or []]
        if not cells:
            cells = [item["label"] for item in items if _LETTER_RE.match(item["label"])]
        choices = [item["text"] for item in items if item["label"].isdigit()] or options
        return {"cells": cells, "options": choices} if cells and choices else None

    if answer_type == "extended":
        return {"fields": [{"label": "Ответ", "type": "text"}]}

    return None


def _fallback_text(task: dict[str, Any], answer_type: str) -> str:
    """Если виджет не собрался, переносим варианты в текст задания."""
    if answer_type != "short_text":
        return ""
    items = _items(task)
    options = _options(task)
    if options:
        listed = "".join(f"<li>{text}</li>" for text in options)
        return f"<ul>{listed}</ul>"
    if items:
        listed = "".join(f"<li>{item['label']}) {item['text']}</li>" for item in items)
        return f"<ul>{listed}</ul>"
    return ""


def _task_payload(task: dict[str, Any]) -> tuple[str, Optional[dict[str, Any]], str]:
    """Возвращает (answer_type, answer_spec, текст) для задания ФИПИ."""
    kind = str(task.get("answer_kind") or "")
    answer_type = ANSWER_TYPE_MAP.get(kind, "short_text")
    spec = _answer_spec(task, answer_type)
    if answer_type in {"multi_select", "matching", "sequence_order", "gap_table"} and not spec:
        # Разметки не хватило для виджета — показываем как короткий ответ,
        # а варианты/позиции дописываем в текст, чтобы условие не потерялось.
        answer_type = "short_text"
        spec = None

    stimulus = task.get("stimulus") or {}
    files_location = str(stimulus.get("files_location") or "")
    statement = task.get("statement_html") or task.get("statement_text") or ""
    text = _clean_html(str(statement), files_location)
    if not text:
        text = _plain(str(task.get("hint") or "")) or "Задание ФИПИ"
    return answer_type, spec, text + _fallback_text(task, answer_type)


def _stimulus_guid(stimulus: dict[str, Any]) -> str:
    source = "|".join(
        [
            str(stimulus.get("files_location") or ""),
            str(stimulus.get("html") or stimulus.get("text") or ""),
            str(stimulus.get("hint") or ""),
        ]
    )
    return hashlib.sha1(source.encode("utf-8")).hexdigest()


def _task_comment(task: dict[str, Any]) -> str:
    kes = "; ".join(str(item) for item in (task.get("kes") or []) if item)
    guid = str(task.get("guid") or "")
    comment = f"ФИПИ · {kes}" if kes else "ФИПИ"
    if guid:
        comment = f"{comment} · {guid}"
    return comment[:255]


def _subject_name(subject: str) -> str:
    profile = get_profile(subject)
    return profile.name if profile is not None else subject


async def _find_or_create_stimulus(
    session: AsyncSession,
    *,
    subject: str,
    stimulus: dict[str, Any],
    author_id: Optional[uuid.UUID],
    cache: dict[str, Stimulus],
) -> Optional[Stimulus]:
    if not stimulus:
        return None
    guid = _stimulus_guid(stimulus)
    if guid in cache:
        return cache[guid]
    existing = (
        await session.execute(
            select(Stimulus).where(
                Stimulus.subject == subject, Stimulus.external_guid == guid
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        cache[guid] = existing
        return existing

    files_location = str(stimulus.get("files_location") or "")
    content = _clean_html(
        str(stimulus.get("html") or stimulus.get("text") or ""), files_location
    )
    hint = _plain(str(stimulus.get("hint") or ""))
    entity = Stimulus(
        subject=subject,
        kind="text",
        title=(hint[:255] or "Общее условие ФИПИ"),
        content=content,
        external_guid=guid,
        author_id=author_id,
        is_public=False,
        kb_number=await next_stimulus_kb_number(session, subject),
    )
    session.add(entity)
    await session.flush()
    cache[guid] = entity
    return entity


async def _import_tasks(
    session: AsyncSession,
    *,
    subject: str,
    tasks: Iterable[dict[str, Any]],
    author_id: Optional[uuid.UUID],
    exam_numbers: dict[str, int],
) -> tuple[list[Task], int, int, int]:
    """Создаёт или переиспользует задания ФИПИ в базе знаний.

    Возвращает список заданий (новых и уже существующих), а также счётчики
    созданных, переиспользованных и пропущенных (без GUID) заданий. Коммит
    остаётся на вызывающей стороне: импорт в вариант должен быть атомарным
    вместе с созданием/дополнением варианта.
    """
    next_kb_number = await next_task_kb_number(session, subject)
    stimulus_cache: dict[str, Stimulus] = {}
    result_tasks: list[Task] = []
    imported = reused = skipped = 0

    for item in tasks:
        guid = str(item.get("guid") or "").strip().lower()
        if not guid:
            skipped += 1
            continue

        task = (
            await session.execute(
                select(Task).where(Task.subject == subject, Task.external_guid == guid)
            )
        ).scalar_one_or_none()

        if task is None:
            answer_type, answer_spec, text = _task_payload(item)
            kim_position = item.get("kim_position")
            try:
                kim_position = int(kim_position) if kim_position is not None else None
            except (TypeError, ValueError):
                kim_position = None
            exam_number = exam_numbers.get(guid) or kim_position
            stimulus = await _find_or_create_stimulus(
                session,
                subject=subject,
                stimulus=item.get("stimulus") or {},
                author_id=author_id,
                cache=stimulus_cache,
            )
            task = Task(
                external_guid=guid,
                external_task_id=None,
                number=exam_number or 0,
                exam_number=exam_number,
                kb_number=next_kb_number,
                text=text,
                key="",
                comment=_task_comment(item),
                solve_text=None,
                subject=subject,
                part=2 if answer_type == "extended" else 1,
                max_score=1.0,
                answer_type=answer_type,
                answer_spec=answer_spec,
                scoring_config=None,
                stimulus_id=stimulus.id if stimulus else None,
                author_id=author_id,
                is_published=task_is_ready(answer_type, ""),
            )
            next_kb_number += 1
            session.add(task)
            await session.flush()
            imported += 1
        else:
            reused += 1

        # Attach files if present in parsed item
        for f in (item.get("files") or item.get("attachments") or []):
            f_url = (f.get("url") or "").strip()
            f_name = (f.get("name") or "file").strip() or "file"
            if not f_url:
                continue
            try:
                existing_tf = (
                    await session.execute(
                        select(TaskFile).where(TaskFile.task_id == task.id, TaskFile.name == f_name)
                    )
                ).scalar_one_or_none()
                if existing_tf is not None and existing_tf.media_asset_id is not None:
                    continue
                url = f_url
                if url.startswith("/"):
                    url = urllib.parse.urljoin(FIPI_BANK, url)
                async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
                    r = await client.get(url)
                    r.raise_for_status()
                    data = r.content
                    ctype = (r.headers.get("content-type") or "application/octet-stream").split(";")[0].strip()
                asset = await store_media(filename=f_name, content_type=ctype, data=data, subject=subject)
                session.add(asset)
                await session.flush()
                if existing_tf is not None:
                    existing_tf.relative_url = f"/api/v1/media/{asset.id}"
                    existing_tf.media_asset_id = asset.id
                    existing_tf.name = f_name
                else:
                    session.add(TaskFile(task_id=task.id, name=f_name, relative_url=f"/api/v1/media/{asset.id}", media_asset_id=asset.id))
            except Exception as e:
                logger.warning(f"Failed to attach FIPI file to task {task.id}: {e!r}")

        result_tasks.append(task)

    return result_tasks, imported, reused, skipped


async def import_fipi_tasks(
    session: AsyncSession,
    *,
    subject: str,
    tasks: Iterable[dict[str, Any]],
    author_id: Optional[uuid.UUID] = None,
    exam_numbers: Optional[dict[str, int]] = None,
) -> FipiKnowledgeImportResult:
    """Импортирует подборку ФИПИ в базу знаний, не создавая вариант.

    Учитель сам решает, какие задания добавить в вариант: импорт только
    пополняет общий пул заданий предмета. Дубликаты определяются по
    ``external_guid`` (GUID задания ФИПИ) и переиспользуются без перезаписи.
    """
    if get_profile(subject) is None:
        raise ValueError(f"Неизвестный предмет: «{subject}»")

    imported_tasks, imported, reused, skipped = await _import_tasks(
        session,
        subject=subject,
        tasks=tasks,
        author_id=author_id,
        exam_numbers=exam_numbers or {},
    )
    drafts = sum(
        1 for task in imported_tasks if not task_is_ready(task.answer_type, task.key)
    )
    await session.commit()
    return FipiKnowledgeImportResult(
        subject=subject,
        imported=imported,
        reused=reused,
        skipped=skipped,
        drafts=drafts,
    )


async def import_fipi_selection(
    session: AsyncSession,
    *,
    subject: str,
    tasks: Iterable[dict[str, Any]],
    title: Optional[str] = None,
    kind: str = "topic",
    author_id: Optional[uuid.UUID] = None,
    exam_numbers: Optional[dict[str, int]] = None,
    theme: str = "",
) -> FipiImportResult:
    """Импортирует выбранные задания ФИПИ в вариант-подборку.

    Дубликаты определяются по ``external_guid`` (GUID задания ФИПИ): уже
    существующее задание переиспользуется, его текст/ключ/публикация не
    перезаписываются. Повторный импорт того же набора добавляет в вариант
    только новые задания.

    ``exam_numbers`` позволяет задать номер задания КИМ по GUID (ФИПИ не
    отдаёт номер задания в надёжном виде). Без соответствия задание получает
    ``number=0`` и ``exam_number=None``.
    """
    profile = get_profile(subject)
    if profile is None:
        raise ValueError(f"Неизвестный предмет: «{subject}»")
    if kind not in {"exam", "topic"}:
        raise ValueError("kind: ожидается exam или topic")

    exam_numbers = exam_numbers or {}
    resolved_title = (title or "").strip() or (
        f"ФИПИ · {_subject_name(subject)} · {theme or 'все темы'}"
    )

    template = (
        await session.execute(
            select(TestTemplate).where(
                TestTemplate.subject == subject,
                TestTemplate.title == resolved_title,
                TestTemplate.source == FIPI_SOURCE,
                # Подборка принадлежит автору импорта: чужой черновик нельзя
                # будет ни дополнить, ни опубликовать.
                (
                    TestTemplate.author_id.is_(None)
                    if author_id is None
                    else TestTemplate.author_id == author_id
                ),
            )
        )
    ).scalar_one_or_none()
    if template is None:
        template = TestTemplate(
            title=resolved_title,
            author_id=author_id,
            is_public=False,
            is_published=False,
            subject=subject,
            kind=kind,
            source=FIPI_SOURCE,
        )
        session.add(template)
        await session.flush()

    result = FipiImportResult(
        test_template_id=template.id,
        title=template.title,
        subject=subject,
        kind=template.kind,
        is_published=template.is_published,
    )

    existing_links = set(
        (
            await session.execute(
                select(TestTemplateTask.task_id).where(
                    TestTemplateTask.test_template_id == template.id
                )
            )
        )
        .scalars()
        .all()
    )
    max_order = int(
        (
            await session.execute(
                select(func.coalesce(func.max(TestTemplateTask.order), 0)).where(
                    TestTemplateTask.test_template_id == template.id
                )
            )
        ).scalar_one()
    )
    imported_tasks, imported, reused, skipped = await _import_tasks(
        session,
        subject=subject,
        tasks=tasks,
        author_id=author_id,
        exam_numbers=exam_numbers,
    )
    result.imported = imported
    result.reused = reused
    result.skipped = skipped

    for task in imported_tasks:
        if task.id in existing_links:
            result.already_in_variant += 1
            continue

        max_order += 1
        session.add(
            TestTemplateTask(
                test_template_id=template.id,
                task_id=task.id,
                order=max_order,
                subject=subject,
            )
        )
        existing_links.add(task.id)

    result.tasks_total = len(existing_links)
    drafts = (
        await session.execute(
            select(func.count())
            .select_from(TestTemplateTask)
            .join(Task, Task.id == TestTemplateTask.task_id)
            .where(
                TestTemplateTask.test_template_id == template.id,
                Task.is_published.is_(False),
            )
        )
    ).scalar_one()
    result.drafts = int(drafts)
    # Добавление черновиков снова переводит вариант в черновик.
    if result.drafts > 0:
        template.is_published = False
    result.is_published = template.is_published

    await session.commit()
    await session.refresh(template)
    return result
