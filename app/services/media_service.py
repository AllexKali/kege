"""Собственное хранилище медиа (ТЗ, раздел 7).

Файлы кладутся в каталог ``settings.MEDIA_ROOT`` (в проде — том Docker), в БД
хранится только метаданные и относительный путь. Загрузка ограничена белым
списком типов и лимитом размера; раздача — через ``/api/v1/media/{id}`` с
проверкой доступа к варианту.
"""
from __future__ import annotations

import hashlib
import uuid
from pathlib import Path

from app.core.config import settings
from app.models.models import MediaAsset


class MediaValidationError(Exception):
    """Файл не прошёл проверку типа/размера/расширения."""


def media_root() -> Path:
    """Каталог хранилища (создаётся при необходимости)."""
    root = Path(settings.MEDIA_ROOT).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _extension(filename: str) -> str:
    return Path(filename).suffix.lower()


def validate_upload(filename: str, content_type: str, size: int) -> None:
    """Проверяет файл по белому списку типов, расширений и лимиту размера."""
    if size <= 0:
        raise MediaValidationError("Файл пустой")
    if size > settings.MEDIA_MAX_BYTES:
        limit_mb = settings.MEDIA_MAX_BYTES // (1024 * 1024)
        raise MediaValidationError(f"Файл больше допустимого размера ({limit_mb} МБ)")

    if (content_type or "").lower() not in settings.media_allowed_types:
        allowed = ", ".join(sorted(settings.media_allowed_types))
        raise MediaValidationError(f"Недопустимый тип файла. Разрешены: {allowed}")

    ext = _extension(filename)
    if ext not in settings.media_allowed_extensions:
        allowed = ", ".join(sorted(settings.media_allowed_extensions))
        raise MediaValidationError(f"Недопустимое расширение файла. Разрешены: {allowed}")


def store_media(
    *,
    filename: str,
    content_type: str,
    data: bytes,
    subject: str | None = None,
    author_id: uuid.UUID | None = None,
    variant_id: int | None = None,
    answer_id: uuid.UUID | None = None,
    scope: str = "content",
) -> MediaAsset:
    """Сохраняет файл на диск и возвращает (не добавленную в сессию) запись.

    Имя на диске формируется из UUID — исходное имя сохраняется только в БД,
    чтобы избежать коллизий и обхода каталогов.
    """
    validate_upload(filename, content_type, len(data))
    ext = _extension(filename)
    stored_name = f"{uuid.uuid4().hex}{ext}"
    target = media_root() / stored_name
    target.write_bytes(data)

    return MediaAsset(
        filename=filename[:255],
        content_type=(content_type or "application/octet-stream")[:100],
        size=len(data),
        storage_path=stored_name,
        subject=subject,
        author_id=author_id,
        variant_id=variant_id,
        answer_id=answer_id,
        scope=scope,
        checksum=hashlib.sha256(data).hexdigest(),
        storage_backend="local",
    )


def read_media(asset: MediaAsset) -> bytes:
    """Читает содержимое файла из хранилища."""
    path = media_root() / asset.storage_path
    if not path.is_file():
        raise FileNotFoundError("Файл медиа не найден в хранилище")
    return path.read_bytes()


def delete_media_file(asset: MediaAsset) -> None:
    """Удаляет файл с диска (без записи в БД)."""
    path = media_root() / asset.storage_path
    try:
        path.unlink()
    except FileNotFoundError:
        pass
