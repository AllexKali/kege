"""API-импорт заданий ФИПИ напрямую из банка (без CLI/дампа JSON)."""
import pytest

from app.services.fipi_source import FipiFetchResult
from tests.test_fipi_import import FIPI_TASKS


def _fake_fetch(tasks=None, total=1678, error: Exception | None = None):
    """Синхронная заглушка вместо сетевого парсера (запускается в потоке)."""

    def _fetch(**_kwargs):
        if error is not None:
            raise error
        return FipiFetchResult(tasks=list(tasks or []), total_in_bank=total)

    return _fetch


@pytest.mark.asyncio
async def test_fipi_options_are_filtered_by_teacher_subjects(
    client, admin_headers, teacher_headers
):
    """Администратор видит все поддерживаемые предметы, учитель — свои."""
    admin = await client.get("/api/v1/tasks/fipi/options", headers=admin_headers)
    assert admin.status_code == 200, admin.text
    admin_codes = {item["subject"] for item in admin.json()["subjects"]}
    assert admin_codes == {"social_studies", "history", "informatics"}
    assert admin.json()["qkinds"]

    teacher = await client.get("/api/v1/tasks/fipi/options", headers=teacher_headers)
    assert teacher.status_code == 200, teacher.text
    # По умолчанию учителю выдана только информатика.
    assert [item["subject"] for item in teacher.json()["subjects"]] == ["informatics"]


@pytest.mark.asyncio
async def test_fipi_bank_import_downloads_and_creates_draft(
    client, admin_headers, monkeypatch
):
    """Эндпоинт сам скачивает задания и возвращает счётчики импорта."""
    monkeypatch.setattr(
        "app.api.constructor.fetch_fipi_tasks",
        _fake_fetch(tasks=FIPI_TASKS, total=1678),
    )

    resp = await client.post(
        "/api/v1/tasks/fipi/import",
        json={"subject": "social_studies", "theme": "3.8", "limit": 2},
        headers=admin_headers,
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["fetched"] == 2
    assert body["total_in_bank"] == 1678
    assert body["imported"] == 2
    assert body["drafts"] == 1
    assert body["is_published"] is False
    assert body["title"] == "ФИПИ · Обществознание · 3.8"

    detail = await client.get(
        f"/api/v1/tasks/variants/{body['test_template_id']}", headers=admin_headers
    )
    assert detail.status_code == 200, detail.text
    assert len(detail.json()["tasks"]) == 2


@pytest.mark.asyncio
async def test_fipi_bank_import_reports_network_error(client, admin_headers, monkeypatch):
    """Недоступность ege.fipi.ru превращается в понятный 502."""
    monkeypatch.setattr(
        "app.api.constructor.fetch_fipi_tasks",
        _fake_fetch(error=RuntimeError("timeout")),
    )
    resp = await client.post(
        "/api/v1/tasks/fipi/import",
        json={"subject": "social_studies", "limit": 5},
        headers=admin_headers,
    )
    assert resp.status_code == 502, resp.text
    assert "ege.fipi.ru" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_fipi_bank_import_empty_selection(client, admin_headers, monkeypatch):
    """Пустая выдача банка — 404, вариант не создаётся."""
    monkeypatch.setattr(
        "app.api.constructor.fetch_fipi_tasks",
        _fake_fetch(tasks=[], total=0),
    )
    resp = await client.post(
        "/api/v1/tasks/fipi/import",
        json={"subject": "social_studies", "theme": "9.9", "limit": 5},
        headers=admin_headers,
    )
    assert resp.status_code == 404, resp.text


@pytest.mark.asyncio
async def test_fipi_bank_import_requires_subject_access(client, teacher_headers):
    """Учитель без доступа к предмету не может тянуть его из банка."""
    resp = await client.post(
        "/api/v1/tasks/fipi/import",
        json={"subject": "social_studies", "limit": 5},
        headers=teacher_headers,
    )
    assert resp.status_code == 403, resp.text


@pytest.mark.asyncio
async def test_fipi_bank_import_rejects_unknown_qkind(client, admin_headers):
    """Неизвестный тип задания отсекается до сетевого запроса."""
    resp = await client.post(
        "/api/v1/tasks/fipi/import",
        json={"subject": "social_studies", "qkind": "ILI_UNKNOWN", "limit": 5},
        headers=admin_headers,
    )
    assert resp.status_code == 422, resp.text
