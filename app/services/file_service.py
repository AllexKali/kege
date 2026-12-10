"""Загрузка файлов заданий с kompege.ru.

В БД хранится только имя файла и его относительный URL на kompege.ru, но
содержимое теперь кэшируется на диске (том kege_media). Раньше каждый показ
задания заново скачивал файл с внешнего сайта: это добавляло секунды к загрузке
и делало платформу зависимой от доступности kompege.ru.
"""
import asyncio
import hashlib
import io
import os
import tempfile
import time
import uuid
import zipfile
from pathlib import Path
from typing import List, Tuple

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.models.models import Task, TaskFile, TestTemplateTask
from app.services.media_service import read_media

KOMPEGE_BASE_URL = "https://kompege.ru"

# Сколько файлов архива качать параллельно. Компеге — внешний сайт, поэтому
# не стоит открывать десятки соединений сразу.
ARCHIVE_DOWNLOAD_CONCURRENCY = 4

# Один общий клиент на процесс: переиспользует TCP/TLS-соединения вместо
# нового рукопожатия на каждый файл.
_client: httpx.AsyncClient | None = None


class FileFetchError(Exception):
    """Не удалось скачать файл с kompege.ru."""


def _http_client() -> httpx.AsyncClient:
    """Лениво создаёт общий HTTP-клиент (на процесс uvicorn)."""
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(
            timeout=30.0,
            follow_redirects=True,
            limits=httpx.Limits(
                max_connections=32,
                max_keepalive_connections=16,
            ),
        )
    return _client


async def close_remote_client() -> None:
    """Закрывает общий HTTP-клиент при остановке приложения."""
    global _client
    client, _client = _client, None
    if client is not None and not client.is_closed:
        await client.aclose()


def _cache_root() -> Path:
    return Path(settings.MEDIA_ROOT) / "remote-cache"


def _cache_path(relative_url: str) -> Path:
    digest = hashlib.sha256(relative_url.encode("utf-8")).hexdigest()
    return _cache_root() / digest[:2] / digest


def _read_cache(path: Path) -> bytes | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    if time.time() - stat.st_mtime > settings.REMOTE_FILE_CACHE_TTL_SECONDS:
        return None
    try:
        return path.read_bytes()
    except OSError:
        return None


def _write_cache(path: Path, content: bytes) -> None:
    """Атомарно кладёт файл в кэш. Ошибки записи не должны ломать запрос."""
    tmp_name: str | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
        with os.fdopen(fd, "wb") as tmp_file:
            tmp_file.write(content)
        os.replace(tmp_name, path)
    except OSError:
        if tmp_name:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass


def prune_remote_cache() -> int:
    """Удаляет устаревшие файлы кэша. Вызывается при старте приложения."""
    root = _cache_root()
    if not root.exists():
        return 0
    cutoff = time.time() - settings.REMOTE_FILE_CACHE_TTL_SECONDS
    removed = 0
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink()
                removed += 1
        except OSError:
            continue
    return removed


async def get_task_file(session: AsyncSession, file_id: uuid.UUID) -> TaskFile:
    """Ищет запись о файле в БД или бросает FileNotFoundError."""
    result = await session.execute(select(TaskFile).where(TaskFile.id == file_id))
    task_file = result.scalar_one_or_none()
    if not task_file:
        raise FileNotFoundError(f"Файл с ID {file_id} не найден в базе данных.")
    return task_file


async def fetch_remote_file(relative_url: str) -> bytes:
    """Скачивает файл с kompege.ru по относительному URL (например, /files/a.ods).

    Если включён кэш, повторный запрос того же URL не ходит во внешнюю сеть.
    """
    cache_path = _cache_path(relative_url) if settings.REMOTE_FILE_CACHE_ENABLED else None
    if cache_path is not None:
        cached = _read_cache(cache_path)
        if cached is not None:
            return cached

    url = f"{KOMPEGE_BASE_URL}{relative_url}"
    try:
        response = await _http_client().get(url)
    except httpx.RequestError as e:
        raise FileFetchError(f"Ошибка сети при обращении к kompege.ru: {e!r}") from e

    if response.status_code != 200:
        raise FileFetchError(
            f"Не удалось скачать файл с сервера kompege.ru. Статус: {response.status_code}"
        )

    content = response.content
    if cache_path is not None:
        _write_cache(cache_path, content)
    return content


async def fetch_task_file_content(task_file: TaskFile) -> bytes:
    """Возвращает содержимое файла задания.

    Файлы, загруженные в наше хранилище, читаются с локального тома; внешние
    файлы kompege по-прежнему скачиваются по ``relative_url`` с дисковым кэшем.
    """
    if task_file.media_asset is not None:
        try:
            return await read_media(task_file.media_asset)
        except FileNotFoundError as exc:
            raise FileFetchError("Файл задания отсутствует в хранилище") from exc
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

    Файлы качаются параллельно (не более ARCHIVE_DOWNLOAD_CONCURRENCY), но
    упаковываются в исходном порядке заданий. Возвращает (байты архива, число
    файлов). Если файлов нет — архив пустой, число файлов равно 0.
    """
    variant_files = await list_variant_files(session, template_id)
    semaphore = asyncio.Semaphore(ARCHIVE_DOWNLOAD_CONCURRENCY)

    async def download(task_file: TaskFile) -> bytes:
        async with semaphore:
            return await fetch_task_file_content(task_file)

    contents = await asyncio.gather(
        *(download(task_file) for _, task_file in variant_files)
    )

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        used_names: set = set()
        for (order, task_file), content in zip(variant_files, contents):
            name = _unique_archive_name(task_file.name, order, used_names)
            archive.writestr(name, content)

    return buffer.getvalue(), len(variant_files)
