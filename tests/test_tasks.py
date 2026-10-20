"""Тесты импорта вариантов и файлов: /api/v1/tasks/*, /api/v1/files/*"""
import io
import uuid
import zipfile

from app.services.file_service import FileFetchError
from tests.conftest import FAKE_TASKS, create_group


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


async def test_import_creates_stimulus_for_triples(client, admin_headers, monkeypatch):
    """Каждая тройка 19/20/21 получает свой стимул с текстом задания 19."""
    async def fake_fetch(kim_number):
        return TRIPLE_CLUSTER_KIM

    monkeypatch.setattr("app.services.kege_importer.fetch_kim_variant", fake_fetch)

    resp = await client.post("/api/v1/tasks/import/98003", headers=admin_headers)
    assert resp.status_code == 201, resp.text

    listed = await client.get(
        "/api/v1/knowledge/tasks?subject=informatics", headers=admin_headers
    )
    assert listed.status_code == 200, listed.text
    tasks = listed.json()
    by_text = {task["text"]: task for task in tasks}

    a19, a20, a21 = (by_text[f"<p>{n}a</p>"] for n in (19, 20, 21))
    b19, b20, b21 = (by_text[f"<p>{n}b</p>"] for n in (19, 20, 21))

    # Тройка связана одним стимулом, тройки между собой различаются
    assert a19["stimulus_id"] == a20["stimulus_id"] == a21["stimulus_id"]
    assert b19["stimulus_id"] == b20["stimulus_id"] == b21["stimulus_id"]
    assert a19["stimulus_id"] != b19["stimulus_id"]

    # Содержимое — текст задания 19, название — с номером КИМ
    assert a19["stimulus"]["content"] == "<p>19a</p>"
    assert b19["stimulus"]["content"] == "<p>19b</p>"
    assert a19["stimulus"]["title"] == "КИМ 98003 · задания 19–21"
    # Подпись номерной группы — из профиля предмета (19–21).
    assert a19["stimulus"]["numbers"] == "19–21"
    assert b19["stimulus"]["numbers"] == "19–21"


async def test_reimport_keeps_single_stimulus_per_triple(client, admin_headers, monkeypatch):
    """Повторный импорт (refresh) не плодит дубли стимулов."""
    async def fake_fetch(kim_number):
        return TRIPLE_CLUSTER_KIM

    monkeypatch.setattr("app.services.kege_importer.fetch_kim_variant", fake_fetch)

    first = await client.post("/api/v1/tasks/import/98004", headers=admin_headers)
    assert first.status_code == 201, first.text
    second = await client.post(
        "/api/v1/tasks/import/98004?refresh=true", headers=admin_headers
    )
    assert second.status_code == 201, second.text

    stimuli = await client.get("/api/v1/stimuli?subject=informatics", headers=admin_headers)
    assert stimuli.status_code == 200, stimuli.text
    assert len(stimuli.json()) == 2  # по одному на каждую тройку, без дублей

    listed = await client.get(
        "/api/v1/knowledge/tasks?subject=informatics", headers=admin_headers
    )
    for task in listed.json():
        assert task["stimulus_id"] is not None


async def test_import_without_triples_creates_no_stimulus(client, admin_headers, monkeypatch):
    """Обычный вариант без троек — стимулы не создаются."""
    async def fake_fetch(kim_number):
        return FAKE_TASKS

    monkeypatch.setattr("app.services.kege_importer.fetch_kim_variant", fake_fetch)

    resp = await client.post("/api/v1/tasks/import/98005", headers=admin_headers)
    assert resp.status_code == 201, resp.text

    stimuli = await client.get("/api/v1/stimuli?subject=informatics", headers=admin_headers)
    assert stimuli.status_code == 200, stimuli.text
    assert stimuli.json() == []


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


# ------------------------------------------------------------------ доступ к вариантам

async def _import_variant(client, headers, monkeypatch, kim: int, is_public: bool | None = None) -> int:
    """Импортирует вариант от имени переданного пользователя и возвращает его id."""
    async def fake_fetch(kim_number):
        return FAKE_TASKS

    monkeypatch.setattr("app.services.kege_importer.fetch_kim_variant", fake_fetch)
    url = f"/api/v1/tasks/import/{kim}"
    if is_public is not None:
        url += f"?is_public={'true' if is_public else 'false'}"
    resp = await client.post(url, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()["test_template_id"]


async def test_import_defaults_to_personal(client, teacher_headers, monkeypatch):
    """По умолчанию новый вариант — личный (не общий)."""
    vid = await _import_variant(client, teacher_headers, monkeypatch, kim=88801)
    lst = await client.get("/api/v1/tasks/variants", headers=teacher_headers)
    item = next(v for v in lst.json() if v["id"] == vid)
    assert item["is_public"] is False


async def test_personal_variant_hidden_from_other_teacher(
    client, teacher_headers, teacher2_headers, admin_headers, monkeypatch
):
    """Личный вариант виден только автору (и администратору), но не другим учителям."""
    vid = await _import_variant(client, teacher_headers, monkeypatch, kim=88802)

    assert any(
        v["id"] == vid
        for v in (await client.get("/api/v1/tasks/variants", headers=teacher_headers)).json()
    )
    assert all(
        v["id"] != vid
        for v in (await client.get("/api/v1/tasks/variants", headers=teacher2_headers)).json()
    )
    assert any(
        v["id"] == vid
        for v in (await client.get("/api/v1/tasks/variants", headers=admin_headers)).json()
    )

    # Прямой доступ к чужому личному варианту закрыт
    forbidden = await client.get(f"/api/v1/tasks/variants/{vid}", headers=teacher2_headers)
    assert forbidden.status_code == 404


async def test_shared_variant_visible_to_all_teachers(
    client, teacher_headers, teacher2_headers, monkeypatch
):
    """Общий вариант (is_public=true) виден другим учителям."""
    vid = await _import_variant(client, teacher_headers, monkeypatch, kim=88803, is_public=True)
    listing2 = (await client.get("/api/v1/tasks/variants", headers=teacher2_headers)).json()
    item = next(v for v in listing2 if v["id"] == vid)
    assert item["is_public"] is True
    assert item["author_username"] == "teacher"


async def test_toggle_variant_visibility(
    client, teacher_headers, teacher2_headers, monkeypatch
):
    """Автор может открыть доступ к своему личному варианту."""
    vid = await _import_variant(client, teacher_headers, monkeypatch, kim=88804)
    assert all(
        v["id"] != vid
        for v in (await client.get("/api/v1/tasks/variants", headers=teacher2_headers)).json()
    )

    resp = await client.patch(
        f"/api/v1/tasks/variants/{vid}", json={"is_public": True}, headers=teacher_headers
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["is_public"] is True

    assert any(
        v["id"] == vid
        for v in (await client.get("/api/v1/tasks/variants", headers=teacher2_headers)).json()
    )


async def test_cannot_change_foreign_variant_visibility(
    client, teacher_headers, teacher2_headers, monkeypatch
):
    """Чужой личный вариант нельзя перевести в общий."""
    vid = await _import_variant(client, teacher_headers, monkeypatch, kim=88805)
    resp = await client.patch(
        f"/api/v1/tasks/variants/{vid}", json={"is_public": True}, headers=teacher2_headers
    )
    assert resp.status_code == 403


async def test_list_variants_scope_filter(client, teacher_headers, monkeypatch):
    """scope=shared/personal фильтрует варианты по доступу."""
    personal_id = await _import_variant(
        client, teacher_headers, monkeypatch, kim=88806, is_public=False
    )
    shared_id = await _import_variant(
        client, teacher_headers, monkeypatch, kim=88807, is_public=True
    )

    shared = (
        await client.get("/api/v1/tasks/variants?scope=shared", headers=teacher_headers)
    ).json()
    personal = (
        await client.get("/api/v1/tasks/variants?scope=personal", headers=teacher_headers)
    ).json()

    assert any(v["id"] == shared_id for v in shared)
    assert all(v["id"] != personal_id for v in shared)
    assert any(v["id"] == personal_id for v in personal)
    assert all(v["id"] != shared_id for v in personal)


async def test_patch_variant_without_changes_is_rejected(client, teacher_headers, monkeypatch):
    vid = await _import_variant(client, teacher_headers, monkeypatch, kim=88809)
    resp = await client.patch(
        f"/api/v1/tasks/variants/{vid}", json={}, headers=teacher_headers
    )
    assert resp.status_code == 400


async def test_teacher_cannot_assign_foreign_private_variant(
    client, teacher_headers, teacher2_headers, monkeypatch
):
    """Нельзя назначить чужой личный вариант."""
    vid = await _import_variant(client, teacher_headers, monkeypatch, kim=88808)
    group_id = await create_group(client, teacher2_headers)
    resp = await client.post(
        "/api/v1/assignments/",
        json={"test_template_id": vid, "group_id": group_id},
        headers=teacher2_headers,
    )
    assert resp.status_code == 403


# ------------------------------------------------------------------ файлы

class _FakeFile:
    """Заглушка TaskFile для тестов стриминга файлов."""

    def __init__(self, name="a.ods", relative_url="/files/a.ods"):
        self.name = name
        self.relative_url = relative_url


async def test_download_file_streams_from_kompege(client, monkeypatch):
    """Файл скачивается с kompege и отдаётся, на диск ничего не сохраняется."""

    async def fake_get_task_file(session, file_id):
        return _FakeFile()

    async def fake_fetch(task_file):
        return b"fake-file-content"

    monkeypatch.setattr("app.api.files.get_task_file", fake_get_task_file)
    monkeypatch.setattr("app.api.files.fetch_task_file_content", fake_fetch)

    resp = await client.get(f"/api/v1/files/{uuid.uuid4()}")
    assert resp.status_code == 200
    assert resp.content == b"fake-file-content"
    assert "attachment" in resp.headers["content-disposition"]


async def test_download_file_not_found(client, monkeypatch):
    async def fake_get_task_file(session, file_id):
        raise FileNotFoundError("Файл не найден в БД")

    monkeypatch.setattr("app.api.files.get_task_file", fake_get_task_file)

    resp = await client.get(f"/api/v1/files/{uuid.uuid4()}")
    assert resp.status_code == 404


async def test_download_file_remote_error(client, monkeypatch):
    async def fake_get_task_file(session, file_id):
        return _FakeFile()

    async def fake_fetch(task_file):
        raise FileFetchError("kompege недоступен")

    monkeypatch.setattr("app.api.files.get_task_file", fake_get_task_file)
    monkeypatch.setattr("app.api.files.fetch_task_file_content", fake_fetch)

    resp = await client.get(f"/api/v1/files/{uuid.uuid4()}")
    assert resp.status_code == 502


# ------------------------------------------------------------------ архив файлов варианта

def _patch_remote_files(monkeypatch):
    """Подменяет скачивание файлов с kompege, чтобы не ходить в сеть."""

    async def fake_fetch_remote(relative_url):
        return f"content:{relative_url}".encode()

    monkeypatch.setattr("app.services.file_service.fetch_remote_file", fake_fetch_remote)


async def test_variant_archive_for_teacher(client, admin_headers, seeded_variant, monkeypatch):
    _patch_remote_files(monkeypatch)
    vid = seeded_variant["test_template_id"]

    resp = await client.get(f"/api/v1/files/variant/{vid}/archive", headers=admin_headers)
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"] == "application/zip"

    with zipfile.ZipFile(io.BytesIO(resp.content)) as archive:
        names = archive.namelist()
        assert names == ["a.ods"]
        assert archive.read("a.ods") == b"content:/files/a.ods"


async def test_variant_archive_without_files(client, admin_headers, monkeypatch):
    """Вариант без файлов — архив недоступен."""
    async def fake_fetch_kim_data(kim_number):
        return [
            {"taskId": 9001, "number": 1, "text": "<p>1</p>", "key": "1", "files": []},
        ]

    monkeypatch.setattr("app.services.kege_importer.fetch_kim_variant", fake_fetch_kim_data)
    resp = await client.post("/api/v1/tasks/import/12345?is_public=true", headers=admin_headers)
    assert resp.status_code == 201, resp.text
    vid = resp.json()["test_template_id"]

    resp = await client.get(f"/api/v1/files/variant/{vid}/archive", headers=admin_headers)
    assert resp.status_code == 404


async def test_variant_archive_requires_access(client, teacher_headers, teacher2_headers, monkeypatch):
    """Чужой личный вариант: архива нет (404), даже у другого учителя."""
    _patch_remote_files(monkeypatch)

    async def fake_fetch_kim_data(kim_number):
        return [
            {
                "taskId": 9101,
                "number": 1,
                "text": "<p>1</p>",
                "key": "1",
                "files": [{"url": "/files/x.ods", "name": "x.ods"}],
            },
        ]

    monkeypatch.setattr("app.services.kege_importer.fetch_kim_variant", fake_fetch_kim_data)
    resp = await client.post("/api/v1/tasks/import/555", headers=teacher_headers)  # личный вариант
    assert resp.status_code == 201, resp.text
    vid = resp.json()["test_template_id"]

    # Автор видит архив
    resp = await client.get(f"/api/v1/files/variant/{vid}/archive", headers=teacher_headers)
    assert resp.status_code == 200, resp.text

    # Другой учитель — нет
    resp = await client.get(f"/api/v1/files/variant/{vid}/archive", headers=teacher2_headers)
    assert resp.status_code == 404


async def test_variant_archive_student_access(
    client, student_headers, enrolled_assignment, monkeypatch
):
    """Ученик получает архив, если по варианту есть попытка прохождения."""
    _patch_remote_files(monkeypatch)
    vid = enrolled_assignment["test_template_id"]

    # Без попытки — доступа нет
    resp = await client.get(f"/api/v1/files/variant/{vid}/archive", headers=student_headers)
    assert resp.status_code == 404

    # Начинаем прохождение — попытка появляется
    start = await client.post(
        "/api/v1/attempts/start",
        json={"assignment_id": enrolled_assignment["assignment_id"]},
        headers=student_headers,
    )
    assert start.status_code == 201, start.text

    resp = await client.get(f"/api/v1/files/variant/{vid}/archive", headers=student_headers)
    assert resp.status_code == 200, resp.text
    with zipfile.ZipFile(io.BytesIO(resp.content)) as archive:
        assert archive.read("a.ods") == b"content:/files/a.ods"


async def test_variant_archive_requires_auth(client, seeded_variant):
    resp = await client.get(f"/api/v1/files/variant/{seeded_variant['test_template_id']}/archive")
    assert resp.status_code == 401