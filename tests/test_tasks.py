"""Тесты импорта вариантов и файлов: /api/v1/tasks/*, /api/v1/files/*"""
import uuid

from tests.conftest import FAKE_TASKS


# Задания 19/20/21: один taskId, но разные условия и ответы;
# ответы 20 и 21 приходят в subTask задания 19.
SHARED_TASK_ID_KIM = [
    {
        "taskId": 5001,
        "number": 19,
        "text": "<p>Задание 19</p>",
        "key": "29",
        "comment": "источник",
        "files": [],
        "subTask": [
            {
                "taskId": 5001,
                "number": 20,
                "text": "<p>Задание 20</p>",
                "key": "28 48",
                "files": [],
            },
            {
                "taskId": 5001,
                "number": 21,
                "text": "<p>Задание 21</p>",
                "key": "44",
                "files": [],
            },
        ],
    },
    {
        "taskId": 5002,
        "number": 22,
        "text": "<p>Задание 22</p>",
        "key": "8",
        "files": [],
    },
]


async def test_shared_task_id_gets_own_answers(client, admin_headers, monkeypatch):
    """19, 20, 21 имеют общий taskId, но должны храниться как отдельные задачи."""
    async def fake_fetch(kim_number):
        return SHARED_TASK_ID_KIM

    monkeypatch.setattr("app.services.kege_importer.fetch_kim_variant", fake_fetch)

    resp = await client.post("/api/v1/tasks/import/99001", headers=admin_headers)
    assert resp.status_code == 201
    body = resp.json()
    template_id = body["test_template_id"]
    assert body["tasks_count"] == 4

    detail = await client.get(f"/api/v1/tasks/variants/{template_id}", headers=admin_headers)
    assert detail.status_code == 200
    tasks = detail.json()["tasks"]

    assert [t["number"] for t in tasks] == [19, 20, 21, 22]
    assert [t["key"] for t in tasks] == ["29", "28 48", "44", "8"]
    # Разные строки задач в БД (а не одна общая на всех)
    assert len({t["task_id"] for t in tasks}) == 4


async def test_refresh_resyncs_existing_variant(client, admin_headers, monkeypatch):
    """Повторный импорт без refresh не трогает данные, с refresh — пересинхронизирует."""
    async def fake_fetch(kim_number):
        return SHARED_TASK_ID_KIM

    monkeypatch.setattr("app.services.kege_importer.fetch_kim_variant", fake_fetch)

    first = await client.post("/api/v1/tasks/import/99002", headers=admin_headers)
    template_id = first.json()["test_template_id"]

    again = await client.post("/api/v1/tasks/import/99002", headers=admin_headers)
    assert again.status_code == 201
    assert again.json()["already_existed"] is True
    assert again.json()["test_template_id"] == template_id

    refreshed = await client.post("/api/v1/tasks/import/99002?refresh=true", headers=admin_headers)
    assert refreshed.status_code == 201

    detail = await client.get(f"/api/v1/tasks/variants/{template_id}", headers=admin_headers)
    tasks = detail.json()["tasks"]
    assert [t["number"] for t in tasks] == [19, 20, 21, 22]
    assert [t["key"] for t in tasks] == ["29", "28 48", "44", "8"]


# Вариант с «нестандартным» порядком: сначала задание 8, потом 1.
OUT_OF_ORDER_KIM = [
    {"taskId": 7001, "number": 8, "text": "<p>8</p>", "key": "aaa", "files": []},
    {"taskId": 7002, "number": 1, "text": "<p>1</p>", "key": "bbb", "files": []},
]

# Две «тройки» 19/20/21 подряд: cluster 1 (taskId 8001), cluster 2 (taskId 8002).
TRIPLE_CLUSTER_KIM = [
    {
        "taskId": 8001, "number": 19, "text": "<p>19a</p>", "key": "1",
        "files": [],
        "subTask": [
            {"taskId": 8001, "number": 20, "text": "<p>20a</p>", "key": "2", "files": []},
            {"taskId": 8001, "number": 21, "text": "<p>21a</p>", "key": "3", "files": []},
        ],
    },
    {"taskId": 8001, "number": 20, "text": "<p>20a</p>", "key": "2", "files": []},
    {"taskId": 8001, "number": 21, "text": "<p>21a</p>", "key": "3", "files": []},
    {
        "taskId": 8002, "number": 19, "text": "<p>19b</p>", "key": "4",
        "files": [],
        "subTask": [
            {"taskId": 8002, "number": 20, "text": "<p>20b</p>", "key": "5", "files": []},
            {"taskId": 8002, "number": 21, "text": "<p>21b</p>", "key": "6", "files": []},
        ],
    },
    {"taskId": 8002, "number": 20, "text": "<p>20b</p>", "key": "5", "files": []},
    {"taskId": 8002, "number": 21, "text": "<p>21b</p>", "key": "6", "files": []},
]


async def test_import_preserves_variant_order(client, admin_headers, monkeypatch):
    """Порядок задач должен совпадать с порядком в варианте (8, затем 1)."""
    async def fake_fetch(kim_number):
        return OUT_OF_ORDER_KIM

    monkeypatch.setattr("app.services.kege_importer.fetch_kim_variant", fake_fetch)

    resp = await client.post("/api/v1/tasks/import/98001", headers=admin_headers)
    assert resp.status_code == 201
    template_id = resp.json()["test_template_id"]

    detail = await client.get(f"/api/v1/tasks/variants/{template_id}", headers=admin_headers)
    tasks = detail.json()["tasks"]
    assert [t["number"] for t in tasks] == [8, 1]
    # Позиция (order) идёт по порядку варианта
    assert [t["order"] for t in tasks] == [1, 2]


async def test_import_preserves_triple_clusters_order(client, admin_headers, monkeypatch):
    """Две тройки 19/20/21 сохраняют порядок: 19,20,21,19,20,21."""
    async def fake_fetch(kim_number):
        return TRIPLE_CLUSTER_KIM

    monkeypatch.setattr("app.services.kege_importer.fetch_kim_variant", fake_fetch)

    resp = await client.post("/api/v1/tasks/import/98002", headers=admin_headers)
    assert resp.status_code == 201
    template_id = resp.json()["test_template_id"]

    detail = await client.get(f"/api/v1/tasks/variants/{template_id}", headers=admin_headers)
    tasks = detail.json()["tasks"]
    assert [t["number"] for t in tasks] == [19, 20, 21, 19, 20, 21]
    assert [t["key"] for t in tasks] == ["1", "2", "3", "4", "5", "6"]
    # Каждая тройка — из своей задачи-источника (taskId)
    assert len({t["task_id"] for t in tasks}) == 6


async def test_import_uses_description_as_default_title(client, admin_headers, monkeypatch):
    """Если имя не задано, название берётся из поля description kompege.ru."""
    async def fake_fetch(kim_number):
        return {"tasks": FAKE_TASKS, "description": "тест 2 "}

    monkeypatch.setattr("app.services.kege_importer.fetch_kim_variant", fake_fetch)

    resp = await client.post("/api/v1/tasks/import/97001", headers=admin_headers)
    assert resp.status_code == 201
    assert resp.json()["title"] == "тест 2"

    detail = await client.get(
        f"/api/v1/tasks/variants/{resp.json()['test_template_id']}", headers=admin_headers
    )
    assert detail.json()["title"] == "тест 2"


async def test_import_custom_title_overrides_description(client, admin_headers, monkeypatch):
    """Своё название при импорте имеет приоритет над description."""
    async def fake_fetch(kim_number):
        return {"tasks": FAKE_TASKS, "description": "тест 2"}

    monkeypatch.setattr("app.services.kege_importer.fetch_kim_variant", fake_fetch)

    resp = await client.post(
        "/api/v1/tasks/import/97002",
        params={"title": "Домашнее задание №5"},
        headers=admin_headers,
    )
    assert resp.status_code == 201
    assert resp.json()["title"] == "Домашнее задание №5"


async def test_import_falls_back_to_default_title(client, admin_headers, monkeypatch):
    """Без своего имени и без description — запасное название."""
    async def fake_fetch(kim_number):
        return {"tasks": FAKE_TASKS, "description": "   "}

    monkeypatch.setattr("app.services.kege_importer.fetch_kim_variant", fake_fetch)

    resp = await client.post("/api/v1/tasks/import/97003", headers=admin_headers)
    assert resp.status_code == 201
    assert resp.json()["title"] == "Вариант КИМ №97003"


async def test_rename_variant(client, admin_headers, seeded_variant):
    """Переименование варианта меняет название (список и предпросмотр)."""
    template_id = seeded_variant["test_template_id"]

    resp = await client.patch(
        f"/api/v1/tasks/variants/{template_id}",
        json={"title": "Переименованный вариант"},
        headers=admin_headers,
    )
    assert resp.status_code == 200
    assert resp.json()["title"] == "Переименованный вариант"

    listing = await client.get("/api/v1/tasks/variants", headers=admin_headers)
    item = next(v for v in listing.json() if v["id"] == template_id)
    assert item["title"] == "Переименованный вариант"


async def test_rename_variant_forbidden_for_student(client, student_headers, seeded_variant):
    template_id = seeded_variant["test_template_id"]
    resp = await client.patch(
        f"/api/v1/tasks/variants/{template_id}",
        json={"title": "Хак"},
        headers=student_headers,
    )
    assert resp.status_code == 403


async def test_import_variant(client, admin_headers, monkeypatch):
    async def fake_fetch(kim_number):
        return FAKE_TASKS

    monkeypatch.setattr("app.services.kege_importer.fetch_kim_variant", fake_fetch)

    resp = await client.post("/api/v1/tasks/import/12345", headers=admin_headers)
    assert resp.status_code == 201
    body = resp.json()
    assert body["external_kim"] == 12345
    assert body["tasks_count"] == 2
    assert body["already_existed"] is False


async def test_reimport_is_idempotent(client, admin_headers, monkeypatch):
    async def fake_fetch(kim_number):
        return FAKE_TASKS

    monkeypatch.setattr("app.services.kege_importer.fetch_kim_variant", fake_fetch)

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

    monkeypatch.setattr("app.services.kege_importer.fetch_kim_variant", fake_fetch)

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

    monkeypatch.setattr("app.services.kege_importer.fetch_kim_variant", fake_fetch)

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