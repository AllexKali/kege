"""Этап 2: собственное хранилище медиа (ТЗ, раздел 7).

Проверяем загрузку с белым списком типов и лимитом размера, раздачу с проверкой
доступа к варианту (автор/админ/ученик с попыткой) и удаление.
"""
import pytest

from app.core.config import settings
from tests.conftest import create_assignment, create_group, get_user_id

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


@pytest.fixture
def media_root(tmp_path, monkeypatch):
    """Изолирует хранилище медиа во временном каталоге."""
    monkeypatch.setattr(settings, "MEDIA_ROOT", str(tmp_path))
    return tmp_path


async def _variant(client, headers, subject="history", title="Медиа-вариант") -> int:
    resp = await client.post(
        "/api/v1/tasks/variants",
        json={"subject": subject, "title": title},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def test_upload_and_download(client, admin_headers, media_root):
    variant_id = await _variant(client, admin_headers)
    up = await client.post(
        "/api/v1/media",
        files={"file": ("scheme.png", PNG, "image/png")},
        data={"variant_id": str(variant_id)},
        headers=admin_headers,
    )
    assert up.status_code == 201, up.text
    body = up.json()
    assert body["content_type"] == "image/png"
    assert body["subject"] == "history"
    assert body["variant_id"] == variant_id
    assert body["size"] == len(PNG)

    dl = await client.get(f"/api/v1/media/{body['id']}", headers=admin_headers)
    assert dl.status_code == 200, dl.text
    assert dl.content == PNG
    # Файл действительно сохранён на диск.
    assert len(list(media_root.iterdir())) == 1


async def test_upload_rejects_bad_type(client, admin_headers, media_root):
    resp = await client.post(
        "/api/v1/media",
        files={"file": ("installer.exe", b"MZ", "application/x-msdownload")},
        headers=admin_headers,
    )
    assert resp.status_code == 400
    assert "тип" in resp.json()["detail"].lower()


async def test_upload_rejects_bad_extension(client, admin_headers, media_root):
    resp = await client.post(
        "/api/v1/media",
        files={"file": ("payload.exe", PNG, "image/png")},
        headers=admin_headers,
    )
    assert resp.status_code == 400
    assert "расшир" in resp.json()["detail"].lower()


async def test_upload_rejects_oversize(client, admin_headers, media_root, monkeypatch):
    monkeypatch.setattr(settings, "MEDIA_MAX_BYTES", 4)
    resp = await client.post(
        "/api/v1/media",
        files={"file": ("big.png", PNG, "image/png")},
        headers=admin_headers,
    )
    assert resp.status_code == 400
    assert "размер" in resp.json()["detail"].lower()


async def test_upload_forbidden_for_student(client, student_headers, media_root):
    resp = await client.post(
        "/api/v1/media",
        files={"file": ("a.png", PNG, "image/png")},
        headers=student_headers,
    )
    assert resp.status_code == 403


async def test_upload_requires_variant_access(client, admin_headers, teacher_headers, media_root):
    variant_id = await _variant(client, admin_headers, subject="history", title="Чужой вариант")
    resp = await client.post(
        "/api/v1/media",
        files={"file": ("a.png", PNG, "image/png")},
        data={"variant_id": str(variant_id)},
        headers=teacher_headers,
    )
    assert resp.status_code == 403


async def test_upload_without_variant_stores_subject(client, admin_headers, media_root):
    resp = await client.post(
        "/api/v1/media",
        files={"file": ("a.png", PNG, "image/png")},
        data={"subject": "history"},
        headers=admin_headers,
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["subject"] == "history"
    assert resp.json()["variant_id"] is None


async def test_download_denied_for_stranger(client, admin_headers, teacher2_headers, media_root):
    variant_id = await _variant(client, admin_headers, subject="history", title="Приватный")
    up = await client.post(
        "/api/v1/media",
        files={"file": ("a.png", PNG, "image/png")},
        data={"variant_id": str(variant_id)},
        headers=admin_headers,
    )
    media_id = up.json()["id"]

    denied = await client.get(f"/api/v1/media/{media_id}", headers=teacher2_headers)
    assert denied.status_code == 404


async def test_download_requires_auth(client, admin_headers, media_root):
    up = await client.post(
        "/api/v1/media",
        files={"file": ("a.png", PNG, "image/png")},
        headers=admin_headers,
    )
    resp = await client.get(f"/api/v1/media/{up.json()['id']}")
    assert resp.status_code == 401


async def test_student_sees_media_of_own_attempt(
    client, admin_headers, teacher_headers, student_headers, media_root
):
    teacher_id = await get_user_id("teacher")
    await client.put(
        f"/api/v1/users/{teacher_id}/subjects",
        json={"subjects": ["history"]},
        headers=admin_headers,
    )
    variant_id = await _variant(client, teacher_headers, subject="history", title="Для ученика")
    await client.post(
        f"/api/v1/tasks/variants/{variant_id}/tasks",
        json={"exam_number": 1, "answer_type": "matching", "key": "23", "text": "t"},
        headers=teacher_headers,
    )
    up = await client.post(
        "/api/v1/media",
        files={"file": ("scheme.png", PNG, "image/png")},
        data={"variant_id": str(variant_id)},
        headers=teacher_headers,
    )
    assert up.status_code == 201, up.text
    media_id = up.json()["id"]

    # Без попытки медиа недоступно.
    before = await client.get(f"/api/v1/media/{media_id}", headers=student_headers)
    assert before.status_code == 404

    group_id = await create_group(client, teacher_headers, name="Группа-медиа")
    assignment_id = await create_assignment(client, teacher_headers, variant_id, group_id)
    lst = await client.get("/api/v1/groups/", headers=teacher_headers)
    code = next(g["invite_code"] for g in lst.json() if g["id"] == group_id)
    await client.post("/api/v1/groups/join", json={"invite_code": code}, headers=student_headers)
    started = await client.post(
        "/api/v1/attempts/start", json={"assignment_id": assignment_id}, headers=student_headers
    )
    assert started.status_code == 201, started.text

    after = await client.get(f"/api/v1/media/{media_id}", headers=student_headers)
    assert after.status_code == 200, after.text
    assert after.content == PNG


async def test_delete_media_removes_file(client, admin_headers, media_root):
    up = await client.post(
        "/api/v1/media",
        files={"file": ("a.png", PNG, "image/png")},
        headers=admin_headers,
    )
    media_id = up.json()["id"]
    assert len(list(media_root.iterdir())) == 1

    deleted = await client.delete(f"/api/v1/media/{media_id}", headers=admin_headers)
    assert deleted.status_code == 204
    assert list(media_root.iterdir()) == []

    gone = await client.get(f"/api/v1/media/{media_id}", headers=admin_headers)
    assert gone.status_code == 404


async def test_delete_media_forbidden_for_stranger(
    client, admin_headers, teacher2_headers, media_root
):
    up = await client.post(
        "/api/v1/media",
        files={"file": ("a.png", PNG, "image/png")},
        headers=admin_headers,
    )
    resp = await client.delete(f"/api/v1/media/{up.json()['id']}", headers=teacher2_headers)
    assert resp.status_code == 403


async def test_download_png_is_inline_with_nosniff(client, admin_headers, media_root):
    up = await client.post(
        "/api/v1/media",
        files={"file": ("scheme.png", PNG, "image/png")},
        headers=admin_headers,
    )
    dl = await client.get(f"/api/v1/media/{up.json()['id']}", headers=admin_headers)
    assert dl.status_code == 200
    assert dl.headers["x-content-type-options"] == "nosniff"
    assert dl.headers["content-disposition"].startswith("inline;")


async def test_download_svg_is_forced_as_attachment(client, admin_headers, media_root):
    """SVG может содержать скрипты — отдаём его только на скачивание."""
    svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
    up = await client.post(
        "/api/v1/media",
        files={"file": ("scheme.svg", svg, "image/svg+xml")},
        headers=admin_headers,
    )
    assert up.status_code == 201, up.text
    dl = await client.get(f"/api/v1/media/{up.json()['id']}", headers=admin_headers)
    assert dl.status_code == 200
    assert dl.headers["x-content-type-options"] == "nosniff"
    assert dl.headers["content-disposition"].startswith("attachment;")
    assert dl.content == svg
