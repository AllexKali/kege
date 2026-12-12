"""API-импорт заданий ФИПИ напрямую из банка в базу знаний (без CLI/дампа JSON)."""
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
    admin = await client.get("/api/v1/knowledge/fipi/options", headers=admin_headers)
    assert admin.status_code == 200, admin.text
    admin_codes = {item["subject"] for item in admin.json()["subjects"]}
    assert admin_codes == {"social_studies", "history", "informatics"}
    assert admin.json()["qkinds"]

    teacher = await client.get("/api/v1/knowledge/fipi/options", headers=teacher_headers)
    assert teacher.status_code == 200, teacher.text
    # По умолчанию учителю выдана только информатика.
    assert [item["subject"] for item in teacher.json()["subjects"]] == ["informatics"]


@pytest.mark.asyncio
async def test_fipi_bank_import_adds_tasks_to_knowledge_base(
    client, admin_headers, monkeypatch
):
    """Эндпоинт скачивает задания и добавляет их в базу знаний без варианта."""
    monkeypatch.setattr(
        "app.api.knowledge.fetch_fipi_tasks",
        _fake_fetch(tasks=FIPI_TASKS, total=1678),
    )

    resp = await client.post(
        "/api/v1/knowledge/fipi/import",
        json={"subject": "social_studies", "theme": "3.8", "limit": 2},
        headers=admin_headers,
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["subject"] == "social_studies"
    assert body["fetched"] == 2
    assert body["total_in_bank"] == 1678
    assert body["imported"] == 2
    assert body["reused"] == 0
    assert body["skipped"] == 0
    assert body["drafts"] == 1

    # Вариант не создаётся: задания лежат в базе знаний.
    variants = await client.get("/api/v1/tasks/variants", headers=admin_headers)
    assert variants.status_code == 200, variants.text
    assert variants.json() == []

    tasks = await client.get(
        "/api/v1/knowledge/tasks",
        params={"subject": "social_studies"},
        headers=admin_headers,
    )
    assert tasks.status_code == 200, tasks.text
    by_guid = {task["external_guid"]: task for task in tasks.json()}
    assert set(by_guid) == {
        "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    }
    assert all(task["key"] == "" for task in by_guid.values())
    # Развёрнутый ответ не требует ключа, задание с выбором — черновик.
    assert by_guid["aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"]["is_published"] is False
    assert by_guid["bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"]["is_published"] is True


@pytest.mark.asyncio
async def test_fipi_bank_import_is_idempotent(client, admin_headers, monkeypatch):
    """Повторный импорт переиспользует задания и не создаёт дублей."""
    monkeypatch.setattr(
        "app.api.knowledge.fetch_fipi_tasks",
        _fake_fetch(tasks=FIPI_TASKS, total=1678),
    )

    first = await client.post(
        "/api/v1/knowledge/fipi/import",
        json={"subject": "social_studies", "theme": "3.8", "limit": 2},
        headers=admin_headers,
    )
    assert first.status_code == 201, first.text
    assert first.json()["imported"] == 2

    second = await client.post(
        "/api/v1/knowledge/fipi/import",
        json={"subject": "social_studies", "theme": "3.8", "limit": 2},
        headers=admin_headers,
    )
    assert second.status_code == 201, second.text
    body = second.json()
    assert body["imported"] == 0
    assert body["reused"] == 2
    assert body["drafts"] == 1

    tasks = await client.get(
        "/api/v1/knowledge/tasks",
        params={"subject": "social_studies"},
        headers=admin_headers,
    )
    assert len(tasks.json()) == 2


@pytest.mark.asyncio
async def test_fipi_bank_import_reports_network_error(client, admin_headers, monkeypatch):
    """Недоступность ege.fipi.ru превращается в понятный 502."""
    monkeypatch.setattr(
        "app.api.knowledge.fetch_fipi_tasks",
        _fake_fetch(error=RuntimeError("timeout")),
    )
    resp = await client.post(
        "/api/v1/knowledge/fipi/import",
        json={"subject": "social_studies", "limit": 5},
        headers=admin_headers,
    )
    assert resp.status_code == 502, resp.text
    assert "ege.fipi.ru" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_fipi_bank_import_empty_selection(client, admin_headers, monkeypatch):
    """Пустая выдача банка — 404, задания не создаются."""
    monkeypatch.setattr(
        "app.api.knowledge.fetch_fipi_tasks",
        _fake_fetch(tasks=[], total=0),
    )
    resp = await client.post(
        "/api/v1/knowledge/fipi/import",
        json={"subject": "social_studies", "theme": "9.9", "limit": 5},
        headers=admin_headers,
    )
    assert resp.status_code == 404, resp.text


@pytest.mark.asyncio
async def test_fipi_bank_import_by_task_id(client, admin_headers, monkeypatch):
    """Импорт по номеру задания банка: qid имеет приоритет над темой и типом."""
    seen = {}

    def _fetch(**kwargs):
        seen.update(kwargs)
        return FipiFetchResult(tasks=FIPI_TASKS[:1], total_in_bank=1)

    monkeypatch.setattr("app.api.knowledge.fetch_fipi_tasks", _fetch)

    resp = await client.post(
        "/api/v1/knowledge/fipi/import",
        json={
            "subject": "social_studies",
            "qid": "q4F4A4E",
            "theme": "3.8",
            "qkind": "ILI_STD_SHORT",
            "limit": 1,
        },
        headers=admin_headers,
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["total_in_bank"] == 1
    # Ведущая q отбрасывается, а тема и тип не мешают поиску по ID.
    assert seen["qid"] == "4F4A4E"
    assert seen["theme"] == ""
    assert seen["qkind"] == ""


@pytest.mark.asyncio
async def test_fipi_bank_import_rejects_invalid_task_id(client, admin_headers):
    """Номер задания проверяется до сетевого запроса."""
    resp = await client.post(
        "/api/v1/knowledge/fipi/import",
        json={"subject": "social_studies", "qid": "4F4A4E!", "limit": 1},
        headers=admin_headers,
    )
    assert resp.status_code == 422, resp.text


@pytest.mark.asyncio
async def test_fipi_bank_import_requires_subject_access(client, teacher_headers):
    """Учитель без доступа к предмету не может тянуть его из банка."""
    resp = await client.post(
        "/api/v1/knowledge/fipi/import",
        json={"subject": "social_studies", "limit": 5},
        headers=teacher_headers,
    )
    assert resp.status_code == 403, resp.text


@pytest.mark.asyncio
async def test_fipi_bank_import_rejects_unknown_qkind(client, admin_headers):
    """Неизвестный тип задания отсекается до сетевого запроса."""
    resp = await client.post(
        "/api/v1/knowledge/fipi/import",
        json={"subject": "social_studies", "qkind": "ILI_UNKNOWN", "limit": 5},
        headers=admin_headers,
    )
    assert resp.status_code == 422, resp.text
