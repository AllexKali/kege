"""Собственное хранилище медиа (ТЗ, раздел 7).

Поддерживаются два бэкенда (``settings.MEDIA_STORAGE_BACKEND``):

- ``local`` — файлы в каталоге ``settings.MEDIA_ROOT`` (том Docker);
- ``s3`` — S3-совместимое объектное хранилище (Beget и аналоги).

В БД хранятся только метаданные и путь: имя файла для ``local`` либо полный
ключ объекта для ``s3``; бэкенд записывается в ``MediaAsset.storage_backend``,
поэтому старые локальные файлы продолжают читаться после переключения на S3.
Загрузка ограничена белым списком типов и лимитом размера; раздача — через
``/api/v1/media/{id}`` с проверкой доступа к варианту.

Сетевые вызовы S3 выполняются в рабочем потоке (``anyio.to_thread``), чтобы не
блокировать event loop и не растягивать время ответа остальным запросам.
"""
from __future__ import annotations

import hashlib
import uuid
from pathlib import Path
from typing import Any

import anyio

from app.core.config import settings
from app.models.models import MediaAsset

# Коды S3, которыми хранилище сообщает об отсутствующем объекте.
_MISSING_OBJECT_CODES = {"NoSuchKey", "NotFound", "404"}


class MediaValidationError(Exception):
    """Файл не прошёл проверку типа/размера/расширения."""


# boto3-клиент создаётся один раз на процесс: установка TLS-соединения и
# подписывание запросов дороже самого запроса, а настройки меняются только
# перезапуском контейнера. Ключ кэша нужен, чтобы тесты с monkeypatch получали
# свежий клиент.
_s3_client: Any | None = None
_s3_client_key: tuple[str, ...] | None = None


def media_root() -> Path:
    """Каталог локального хранилища (создаётся при необходимости)."""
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


def _asset_backend(asset: MediaAsset) -> str:
    """Бэкенд конкретного файла: по нему, а не по текущим настройкам.

    Так файлы, загруженные до переключения на S3, остаются читаемыми с диска.
    """
    backend = (asset.storage_backend or "local").strip().lower()
    return "s3" if backend == "s3" else "local"


def _s3_object_key(stored_name: str) -> str:
    prefix = (settings.S3_PREFIX or "").strip("/")
    return f"{prefix}/{stored_name}" if prefix else stored_name


def _s3_client_or_raise() -> Any:
    """Возвращает кэшированный boto3-клиент для S3-совместимого хранилища."""
    global _s3_client, _s3_client_key

    endpoint = (settings.S3_ENDPOINT_URL or "").strip()
    bucket = (settings.S3_BUCKET or "").strip()
    access_key = (settings.S3_ACCESS_KEY or "").strip()
    secret_key = (settings.S3_SECRET_KEY or "").strip()
    if not endpoint or not bucket:
        raise RuntimeError(
            "S3-хранилище не настроено: задайте S3_ENDPOINT_URL и S3_BUCKET"
        )
    if not access_key or not secret_key:
        raise RuntimeError(
            "S3-хранилище не настроено: задайте S3_ACCESS_KEY и S3_SECRET_KEY"
        )

    style = (settings.S3_ADDRESSING_STYLE or "path").strip().lower()
    if style not in {"path", "virtual", "auto"}:
        style = "path"

    cache_key = (
        endpoint,
        bucket,
        settings.S3_REGION,
        access_key,
        secret_key,
        style,
    )
    if _s3_client is not None and _s3_client_key == cache_key:
        return _s3_client

    try:
        import boto3
        from botocore.config import Config
    except ImportError as exc:  # pragma: no cover — зависимость есть в requirements
        raise RuntimeError(
            "Для MEDIA_STORAGE_BACKEND=s3 установите пакет boto3"
        ) from exc

    client = boto3.client(
        "s3",
        endpoint_url=endpoint,
        region_name=(settings.S3_REGION or None),
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": style},
            connect_timeout=5,
            read_timeout=60,
            retries={"max_attempts": 3, "mode": "standard"},
            # Не добавляем контрольные суммы, если хранилище их не требует:
            # старые реализации Ceph (основа Beget) могут отклонять
            # x-amz-checksum-* в PutObject.
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
        ),
    )
    _s3_client = client
    _s3_client_key = cache_key
    return client


def _s3_put_object(key: str, data: bytes, content_type: str) -> None:
    """Загружает объект в бакет (синхронный вызов, запускается в потоке)."""
    client = _s3_client_or_raise()
    client.put_object(
        Bucket=(settings.S3_BUCKET or "").strip(),
        Key=key,
        Body=data,
        ContentType=content_type or "application/octet-stream",
    )


def _s3_get_object(key: str) -> bytes:
    """Скачивает объект из бакета (синхронный вызов, запускается в потоке)."""
    from botocore.exceptions import ClientError

    client = _s3_client_or_raise()
    try:
        response = client.get_object(Bucket=(settings.S3_BUCKET or "").strip(), Key=key)
    except ClientError as exc:
        code = str(exc.response.get("Error", {}).get("Code", ""))
        if code in _MISSING_OBJECT_CODES:
            raise FileNotFoundError("Файл медиа не найден в хранилище") from exc
        raise

    body = response["Body"]
    try:
        return body.read()
    finally:
        body.close()


def _s3_delete_object(key: str) -> None:
    """Удаляет объект из бакета (синхронный вызов, запускается в потоке)."""
    from botocore.exceptions import ClientError

    client = _s3_client_or_raise()
    try:
        client.delete_object(Bucket=(settings.S3_BUCKET or "").strip(), Key=key)
    except ClientError as exc:
        code = str(exc.response.get("Error", {}).get("Code", ""))
        # Повторное удаление уже отсутствующего объекта не считается ошибкой.
        if code in _MISSING_OBJECT_CODES:
            return
        raise


async def store_media(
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
    """Сохраняет файл в выбранном бэкенде и возвращает (не добавленную в сессию) запись.

    Имя объекта формируется из UUID — исходное имя сохраняется только в БД,
    чтобы избежать коллизий и обхода каталогов.
    """
    validate_upload(filename, content_type, len(data))
    ext = _extension(filename)
    stored_name = f"{uuid.uuid4().hex}{ext}"
    backend = settings.media_storage_backend
    normalized_type = (content_type or "application/octet-stream")[:100]

    if backend == "s3":
        storage_path = _s3_object_key(stored_name)
        await anyio.to_thread.run_sync(_s3_put_object, storage_path, data, normalized_type)
    elif backend == "local":
        target = media_root() / stored_name
        target.write_bytes(data)
        storage_path = stored_name
    else:
        raise RuntimeError(
            f"Неизвестный MEDIA_STORAGE_BACKEND: {settings.MEDIA_STORAGE_BACKEND!r}"
        )

    return MediaAsset(
        filename=filename[:255],
        content_type=normalized_type,
        size=len(data),
        storage_path=storage_path,
        subject=subject,
        author_id=author_id,
        variant_id=variant_id,
        answer_id=answer_id,
        scope=scope,
        checksum=hashlib.sha256(data).hexdigest(),
        storage_backend=backend,
    )


async def read_media(asset: MediaAsset) -> bytes:
    """Читает содержимое файла из хранилища, где он был сохранён."""
    if _asset_backend(asset) == "s3":
        return await anyio.to_thread.run_sync(_s3_get_object, asset.storage_path)

    path = media_root() / asset.storage_path
    if not path.is_file():
        raise FileNotFoundError("Файл медиа не найден в хранилище")
    return path.read_bytes()


async def delete_media_file(asset: MediaAsset) -> None:
    """Удаляет объект из хранилища (без записи в БД)."""
    if _asset_backend(asset) == "s3":
        await anyio.to_thread.run_sync(_s3_delete_object, asset.storage_path)
        return

    path = media_root() / asset.storage_path
    try:
        path.unlink()
    except FileNotFoundError:
        pass
