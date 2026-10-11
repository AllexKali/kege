"""Тесты импорта вариантов и файлов: /api/v1/tasks/*, /api/v1/files/*"""
import uuid

from tests.conftest import FAKE_TASKS


async def test_import_variant(client, admin_headers, monkeypatch):
    async def fake_fetch(kim_number):
        return FAKE_TASKS

    monkeypatch.setattr("app.services.kege_importer.fetch_kim_data", fake_fetch)

    resp = await client.post("/api/v1/tasks/import/12345", headers=admin_headers)
    assert resp.status_code == 201
    body = resp.json()
    assert body["external_kim"] == 12345
    assert body["tasks_count"] == 2
    assert body["already_existed"] is False


async def test_reimport_is_idempotent(client, admin_headers, monkeypatch):
    async def fake_fetch(kim_number):
        return FAKE_TASKS

    monkeypatch.setattr("app.services.kege_importer.fetch_kim_data", fake_fetch)

    first = await client.post("/api/v1/tasks/import/12345", headers=admin_headers)
    assert first.status_code == 201

    second = await client.post("/api/v1/tasks/import/12345", headers=admin_headers)
    assert second.status_code == 201
    assert second.json()["already_existed"] is True
    assert second.json()["test_template_id"] == first.json()["test_template_id"]


async def test_import_forbidden_for_student(client, student_headers, monkeypatch):
    called = {"n": 0}

    async def fake_fetch(kim_number):
        called["n"] += 1
        return FAKE_TASKS

    monkeypatch.setattr("app.services.kege_importer.fetch_kim_data", fake_fetch)

    resp = await client.post("/api/v1/tasks/import/12345", headers=student_headers)
    assert resp.status_code == 403
    # Сеть не должна дёргаться вообще
    assert called["n"] == 0


async def test_import_invalid_number(client, admin_headers):
    resp = await client.post("/api/v1/tasks/import/0", headers=admin_headers)
    assert resp.status_code == 400


async def test_import_network_error_returns_502(client, admin_headers, monkeypatch):
    from app.services.kege_importer import KEGEImportError

    async def fake_fetch(kim_number):
        raise KEGEImportError("Ошибка сети при обращении к сервису kompege.ru: timeout")

    monkeypatch.setattr("app.services.kege_importer.fetch_kim_data", fake_fetch)

    resp = await client.post("/api/v1/tasks/import/12345", headers=admin_headers)
    assert resp.status_code == 502


async def test_list_variants(client, admin_headers, seeded_variant):
    resp = await client.get("/api/v1/tasks/variants", headers=admin_headers)
    assert resp.status_code == 200
    variants = resp.json()
    assert len(variants) == 1
    assert variants[0]["id"] == seeded_variant["test_template_id"]
    assert variants[0]["tasks_count"] == 2
    assert variants[0]["external_kim"] == 777


async def test_list_variants_forbidden_for_student(client, student_headers):
    resp = await client.get("/api/v1/tasks/variants", headers=student_headers)
    assert resp.status_code == 403


# ------------------------------------------------------------------ файлы

async def test_download_file_ok(client, monkeypatch, tmp_path):
    path = tmp_path / "sample_a.ods"
    path.write_bytes(b"fake-file-content")

    async def fake_get_or_download(file_id, session):
        return str(path)

    monkeypatch.setattr("app.api.files.get_or_download_file", fake_get_or_download)

    resp = await client.get(f"/api/v1/files/{uuid.uuid4()}")
    assert resp.status_code == 200
    assert resp.content == b"fake-file-content"


async def test_download_file_not_found(client, monkeypatch):
    async def fake_get_or_download(file_id, session):
        raise FileNotFoundError("Файл не найден в БД")

    monkeypatch.setattr("app.api.files.get_or_download_file", fake_get_or_download)

    resp = await client.get(f"/api/v1/files/{uuid.uuid4()}")
    assert resp.status_code == 404