"""Медиахранилище на S3-совместимом объектном хранилище (Beget).

Сеть не используется: boto3-клиент подменяется фейком, который держит объекты
в словаре. Проверяем диспетчеризацию local/s3, ключи с префиксом, чтение,
удаление и совместимость со старыми локальными файлами.
"""
import io

import pytest
from botocore.exceptions import ClientError

from app.core.config import settings
from app.models.models import MediaAsset
from app.services import media_service

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


class FakeS3Client:
    """Минимальный двойник boto3-клиента без сети."""

    def __init__(self):
        self.objects: dict[str, bytes] = {}
        self.content_types: dict[str, str] = {}
        self.bucket: str | None = None

    def put_object(self, *, Bucket, Key, Body, ContentType):  # noqa: N803 — имена boto3
        self.bucket = Bucket
        self.objects[Key] = Body
        self.content_types[Key] = ContentType

    def get_object(self, *, Bucket, Key):  # noqa: N803 — имена boto3
        self.bucket = Bucket
        if Key not in self.objects:
            raise ClientError(
                {"Error": {"Code": "NoSuchKey", "Message": "Not Found"}},
                "GetObject",
            )
        return {"Body": io.BytesIO(self.objects[Key])}

    def delete_object(self, *, Bucket, Key):  # noqa: N803 — имена boto3
        self.bucket = Bucket
        self.objects.pop(Key, None)


@pytest.fixture
def s3_fake(monkeypatch):
    """Включает S3-бэкенд и подменяет boto3-клиент фейком."""
    fake = FakeS3Client()
    monkeypatch.setattr(settings, "MEDIA_STORAGE_BACKEND", "s3")
    monkeypatch.setattr(settings, "S3_BUCKET", "test-bucket")
    monkeypatch.setattr(settings, "S3_PREFIX", "media")
    monkeypatch.setattr(media_service, "_s3_client_or_raise", lambda: fake)
    return fake


def _asset(**overrides) -> MediaAsset:
    defaults = dict(
        filename="scheme.png",
        content_type="image/png",
        size=len(PNG),
        storage_path="media/abc.png",
        storage_backend="s3",
        scope="content",
    )
    defaults.update(overrides)
    return MediaAsset(**defaults)


async def test_store_uploads_to_s3_with_prefix(s3_fake):
    asset = await media_service.store_media(
        filename="scheme.png", content_type="image/png", data=PNG
    )

    assert asset.storage_backend == "s3"
    assert asset.storage_path.startswith("media/")
    assert asset.storage_path.endswith(".png")
    assert s3_fake.bucket == "test-bucket"
    assert s3_fake.objects[asset.storage_path] == PNG
    assert s3_fake.content_types[asset.storage_path] == "image/png"


async def test_store_normalizes_prefix(s3_fake, monkeypatch):
    monkeypatch.setattr(settings, "S3_PREFIX", "/archive/media/")

    asset = await media_service.store_media(
        filename="scheme.png", content_type="image/png", data=PNG
    )

    assert asset.storage_path.startswith("archive/media/")


async def test_read_media_from_s3(s3_fake):
    s3_fake.objects["media/abc.png"] = PNG

    assert await media_service.read_media(_asset()) == PNG


async def test_read_missing_s3_object_raises_file_not_found(s3_fake):
    with pytest.raises(FileNotFoundError):
        await media_service.read_media(_asset(storage_path="media/missing.png"))


async def test_delete_media_from_s3(s3_fake):
    s3_fake.objects["media/abc.png"] = PNG

    await media_service.delete_media_file(_asset())

    assert "media/abc.png" not in s3_fake.objects


async def test_local_asset_still_reads_from_disk(tmp_path, monkeypatch):
    """Файлы, загруженные до переключения на S3, остаются доступными."""
    monkeypatch.setattr(settings, "MEDIA_ROOT", str(tmp_path))
    (tmp_path / "local.png").write_bytes(PNG)

    asset = _asset(storage_path="local.png", storage_backend="local")

    assert await media_service.read_media(asset) == PNG
