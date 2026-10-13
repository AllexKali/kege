"""Загрузка файлов заданий с kompege.ru.

Файлы НЕ хранятся на нашем сервере: каждый запрос скачивает их напрямую
с kompege.ru и сразу отдаёт пользователю (или упаковывает в ZIP-архив).
В БД хранится только имя файла и его относительный URL на kompege.
"""
import io
import uuid
import zipfile
from typing import List, Tuple

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.models import Task, TaskFile, TestTemplateTask

KOMPEGE_BASE_URL = "https://kompege.ru"


class FileFetchError(Exception):
    """Не удалось скачать файл с kompege.ru."""


async def get_task_file(session: AsyncSession, file_id: uuid.UUID) -> TaskFile:
    """Ищет запись о файле в БД или бросает FileNotFoundError."""
    result = await session.execute(select(TaskFile).where(TaskFile.id == file_id))
    task_file = result.scalar_one_or_none()
    if not task_file:
        raise FileNotFoundError(f"Файл с ID {file_id} не найден в базе данных.")
    return task_file


async def fetch_remote_file(relative_url: str) -> bytes:
    """Скачивает файл с kompege.ru по относительному URL (например, /files/a.ods)."""
    url = f"{KOMPEGE_BASE_URL}{relative_url}"
    async with httpx.AsyncClient(timeout=30.0) as client:
        try:
            response = await client.get(url, follow_redirects=True)
        except httpx.RequestError as e:
            raise FileFetchError(f"Ошибка сети при обращении к kompege.ru: {e!r}") from e
        if response.status_code != 200:
            raise FileFetchError(
                f"Не удалось скачать файл с сервера kompege.ru. Статус: {response.status_code}"
            )
        return response.content


async def fetch_task_file_content(task_file: TaskFile) -> bytes:
    """Скачивает содержимое файла задачи с kompege.ru (без сохранения на диск)."""
    return await fetch_remote_file(task_file.relative_url)


def _unique_archive_name(name: str, order: int, used: set) -> str:
    """Подбирает уникальное имя файла внутри архива (разные задания могут иметь одно имя)."""
    base = (name or f"file-{order}").replace("\\", "_").replace("/", "_").strip()
    if not base:
        base = f"file-{order}"
    candidate = base
    if candidate in used:
        candidate = f"{order}_{base}"
    suffix = 1
    while candidate in used:
        suffix += 1
        candidate = f"{order}_{suffix}_{base}"
    used.add(candidate)
    return candidate


async def list_variant_files(session: AsyncSession, template_id: int) -> List[Tuple[int, TaskFile]]:
    """Все файлы варианта в порядке следования заданий: [(порядок_задания, файл)]."""
    rows = (
        await session.execute(
            select(Task, TestTemplateTask.order)
            .options(selectinload(Task.files))
            .join(TestTemplateTask, TestTemplateTask.task_id == Task.id)
            .where(TestTemplateTask.test_template_id == template_id)
            .order_by(TestTemplateTask.order)
        )
    ).all()
    return [(order, task_file) for task, order in rows for task_file in task.files]


async def build_variant_archive(session: AsyncSession, template_id: int) -> Tuple[bytes, int]:
    """
    Скачивает все файлы варианта с kompege.ru и собирает их в ZIP-архив (в памяти).

    Возвращает (байты архива, число файлов). Если файлов нет — архив пустой,
    число файлов равно 0.
    """
    variant_files = await list_variant_files(session, template_id)

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        used_names: set = set()
        for order, task_file in variant_files:
            content = await fetch_remote_file(task_file.relative_url)
            name = _unique_archive_name(task_file.name, order, used_names)
            archive.writestr(name, content)

    return buffer.getvalue(), len(variant_files)
