"""Этап 2: конструктор вариантов, задания и JSON-обмен (ТЗ, разделы 8, 14).

Проверяем ручное создание варианта, добавление/удаление/перестановку заданий с
валидацией по профилю предмета, обмен в формате ``kege-variant/1`` и общие
условия (stimuli). Плюс частичную изоляцию: задание другого предмета в вариант
не добавить.
"""
import uuid

from tests.conftest import create_assignment, create_group, get_user_id


async def _grant(client, admin_headers, username: str, codes: list[str]) -> str:
    user_id = await get_user_id(username)
    resp = await client.put(
        f"/api/v1/users/{user_id}/subjects",
        json={"subjects": codes},
        headers=admin_headers,
    )
    assert resp.status_code == 200, resp.text
    return user_id


async def _create_variant(client, headers, subject="history", title="Демо вариант", **extra):
    body = {"subject": subject, "title": title}
    body.update(extra)
    return await client.post("/api/v1/tasks/variants", json=body, headers=headers)


MATCHING_SPEC = {
    "rows": ["А", "Б"],
    "options": ["1", "2", "3"],
}


# ---------------------------------------------------- создание варианта


async def test_create_variant_manual(client, admin_headers):
    resp = await _create_variant(client, admin_headers, subject="history", year=2027)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["subject"] == "history"
    assert body["kind"] == "exam"
    assert body["source"] == "manual"
    assert body["year"] == 2027
    assert body["tasks_count"] == 0


async def test_create_variant_requires_subject_access(client, admin_headers, teacher_headers):
    # Учитель по умолчанию имеет только информатику.
    resp = await _create_variant(client, teacher_headers, subject="history")
    assert resp.status_code == 403
    assert "предмет" in resp.json()["detail"].lower()


async def test_create_variant_unknown_subject(client, teacher_headers):
    # Незнакомый код предмета у учителя — нет доступа.
    resp = await _create_variant(client, teacher_headers, subject="chemistry")
    assert resp.status_code == 403


async def test_create_variant_unknown_profile_known_db_subject(client, admin_headers):
    """Если в БД предмет есть, а профиля в коде нет — 422 (защита от рассинхрона).

    Дописываем предмет в справочник и проверяем, что профиль обязателен.
    """
    from app.core.database import AsyncSessionLocal
    from app.models.models import Subject

    async with AsyncSessionLocal() as session:
        session.add(Subject(code="chemistry", name="Химия", is_active=True))
        await session.commit()

    resp = await _create_variant(client, admin_headers, subject="chemistry")
    assert resp.status_code == 422
    assert "профиль" in resp.text.lower() or "предмет" in resp.text.lower()


async def test_create_variant_topic_kind(client, admin_headers):
    resp = await _create_variant(client, admin_headers, kind="topic", title="Подборка")
    assert resp.status_code == 201, resp.text
    assert resp.json()["kind"] == "topic"


# ---------------------------------------------------- добавление заданий


async def _new_variant(client, headers, subject="history", **extra) -> int:
    resp = await _create_variant(client, headers, subject=subject, **extra)
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def test_add_history_matching_task(client, admin_headers):
    variant_id = await _new_variant(client, admin_headers)
    resp = await client.post(
        f"/api/v1/tasks/variants/{variant_id}/tasks",
        json={
            "exam_number": 1,
            "part": 1,
            "max_score": 2,
            "answer_type": "matching",
            "text": "<p>Установите соответствие</p>",
            "key": "23",
            "answer_spec": MATCHING_SPEC,
        },
        headers=admin_headers,
    )
    assert resp.status_code == 201, resp.text
    task = resp.json()
    assert task["subject"] == "history"
    assert task["exam_number"] == 1
    assert task["part"] == 1
    assert task["max_score"] == 2
    assert task["answer_type"] == "matching"
    # Правильный ответ хранится в Task.key, а answer_spec его не дублирует.
    assert task["key"] == "23"
    assert "key" not in task["answer_spec"]
    assert task["answer_spec"]["rows"] == ["А", "Б"]


async def test_add_task_appears_in_variant_detail(client, admin_headers):
    variant_id = await _new_variant(client, admin_headers)
    await client.post(
        f"/api/v1/tasks/variants/{variant_id}/tasks",
        json={"exam_number": 1, "answer_type": "matching", "key": "23", "text": "t"},
        headers=admin_headers,
    )
    detail = await client.get(f"/api/v1/tasks/variants/{variant_id}", headers=admin_headers)
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["tasks_count"] == 1
    assert body["tasks"][0]["exam_number"] == 1
    assert body["tasks"][0]["answer_type"] == "matching"
    # Профильный максимум подставлен, даже если не передан явно.
    assert body["tasks"][0]["max_score"] == 2


async def test_add_task_wrong_part_rejected(client, admin_headers):
    variant_id = await _new_variant(client, admin_headers)
    resp = await client.post(
        f"/api/v1/tasks/variants/{variant_id}/tasks",
        json={"exam_number": 1, "part": 2, "answer_type": "matching", "key": "23", "text": "t"},
        headers=admin_headers,
    )
    assert resp.status_code == 422
    assert "части" in resp.json()["detail"].lower()


async def test_add_task_wrong_answer_type_rejected(client, admin_headers):
    variant_id = await _new_variant(client, admin_headers)
    resp = await client.post(
        f"/api/v1/tasks/variants/{variant_id}/tasks",
        json={"exam_number": 1, "answer_type": "text", "key": "23", "text": "t"},
        headers=admin_headers,
    )
    assert resp.status_code == 422
    assert "тип" in resp.json()["detail"].lower() or "типы" in resp.json()["detail"].lower()


async def test_add_task_wrong_max_score_rejected(client, admin_headers):
    variant_id = await _new_variant(client, admin_headers)
    resp = await client.post(
        f"/api/v1/tasks/variants/{variant_id}/tasks",
        json={"exam_number": 1, "answer_type": "matching", "max_score": 5, "key": "23", "text": "t"},
        headers=admin_headers,
    )
    assert resp.status_code == 422
    assert "балл" in resp.json()["detail"].lower()


async def test_add_task_missing_key_rejected(client, admin_headers):
    variant_id = await _new_variant(client, admin_headers)
    resp = await client.post(
        f"/api/v1/tasks/variants/{variant_id}/tasks",
        json={"exam_number": 1, "answer_type": "matching", "text": "t"},
        headers=admin_headers,
    )
    assert resp.status_code == 422
    assert "key" in resp.json()["detail"].lower()


async def test_add_task_bad_answer_spec_rejected(client, admin_headers):
    variant_id = await _new_variant(client, admin_headers)
    resp = await client.post(
        f"/api/v1/tasks/variants/{variant_id}/tasks",
        json={
            "exam_number": 1,
            "answer_type": "matching",
            "key": "23",
            "text": "t",
            # Нет обязательного rows/options.
            "answer_spec": {},
        },
        headers=admin_headers,
    )
    assert resp.status_code == 422
    assert "answer_spec" in resp.json()["detail"]


async def test_add_task_bad_scoring_strategy_rejected(client, admin_headers):
    variant_id = await _new_variant(client, admin_headers)
    resp = await client.post(
        f"/api/v1/tasks/variants/{variant_id}/tasks",
        json={
            "exam_number": 1,
            "answer_type": "matching",
            "key": "23",
            "text": "t",
            "scoring_config": {"strategy": "does_not_exist"},
        },
        headers=admin_headers,
    )
    assert resp.status_code == 422
    assert "стратег" in resp.json()["detail"].lower()


async def test_add_extended_task_requires_fields(client, admin_headers):
    variant_id = await _new_variant(client, admin_headers)
    resp = await client.post(
        f"/api/v1/tasks/variants/{variant_id}/tasks",
        json={"exam_number": 13, "answer_type": "extended", "text": "Развёрнутый ответ"},
        headers=admin_headers,
    )
    assert resp.status_code == 422
    assert "подпол" in resp.json()["detail"].lower() or "fields" in resp.json()["detail"].lower()


async def test_add_extended_task_ok(client, admin_headers):
    variant_id = await _new_variant(client, admin_headers)
    resp = await client.post(
        f"/api/v1/tasks/variants/{variant_id}/tasks",
        json={
            "exam_number": 13,
            "part": 2,
            "answer_type": "extended",
            "text": "Развёрнутый ответ",
            "answer_spec": {"fields": [{"label": "Аргумент 1", "type": "text", "max_length": 500}]},
        },
        headers=admin_headers,
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["part"] == 2
    assert resp.json()["answer_type"] == "extended"


async def test_add_task_forbidden_for_non_author(client, admin_headers, teacher_headers, teacher2_headers):
    variant_id = await _new_variant(client, teacher_headers, subject="informatics", title="Инф")
    # teacher2 — тоже информатика (по умолчанию), но не автор.
    resp = await client.post(
        f"/api/v1/tasks/variants/{variant_id}/tasks",
        json={"exam_number": 1, "answer_type": "text", "key": "1", "text": "t"},
        headers=teacher2_headers,
    )
    assert resp.status_code == 403


async def test_add_existing_task_of_other_subject_rejected(client, admin_headers):
    # Задание информатики.
    info_variant = await _new_variant(client, admin_headers, subject="informatics", title="Инф")
    created = await client.post(
        f"/api/v1/tasks/variants/{info_variant}/tasks",
        json={"exam_number": 1, "answer_type": "text", "key": "42", "text": "t"},
        headers=admin_headers,
    )
    task_id = created.json()["id"]

    history_variant = await _new_variant(client, admin_headers, subject="history", title="Ист")
    resp = await client.post(
        f"/api/v1/tasks/variants/{history_variant}/tasks",
        json={"exam_number": 1, "answer_type": "matching", "key": "23", "text": "", "task_id": task_id},
        headers=admin_headers,
    )
    assert resp.status_code == 422
    assert "предмет" in resp.json()["detail"].lower()


async def test_reuse_task_same_subject(client, admin_headers):
    variant_id = await _new_variant(client, admin_headers, subject="history", title="Ист")
    created = await client.post(
        f"/api/v1/tasks/variants/{variant_id}/tasks",
        json={"exam_number": 1, "answer_type": "matching", "key": "23", "text": "t"},
        headers=admin_headers,
    )
    task_id = created.json()["id"]

    variant2 = await _new_variant(client, admin_headers, subject="history", title="Ист-2")
    reused = await client.post(
        f"/api/v1/tasks/variants/{variant2}/tasks",
        json={"exam_number": 1, "answer_type": "matching", "key": "23", "text": "", "task_id": task_id},
        headers=admin_headers,
    )
    assert reused.status_code == 201, reused.text
    assert reused.json()["id"] == task_id


# ---------------------------------------------------- перестановка/удаление


async def test_reorder_and_remove_tasks(client, admin_headers):
    variant_id = await _new_variant(client, admin_headers)
    ids = []
    for number, atype, key in ((1, "matching", "23"), (8, "short_text", "Иван"), (12, "multi_select", "134")):
        created = await client.post(
            f"/api/v1/tasks/variants/{variant_id}/tasks",
            json={"exam_number": number, "answer_type": atype, "key": key, "text": "t"},
            headers=admin_headers,
        )
        assert created.status_code == 201, created.text
        ids.append(created.json()["id"])

    reordered = await client.post(
        f"/api/v1/tasks/variants/{variant_id}/reorder",
        json={"order": [ids[2], ids[0], ids[1]]},
        headers=admin_headers,
    )
    assert reordered.status_code == 200, reordered.text
    assert reordered.json()["tasks_count"] == 3

    detail = await client.get(f"/api/v1/tasks/variants/{variant_id}", headers=admin_headers)
    order = [t["task_id"] for t in detail.json()["tasks"]]
    assert order == [ids[2], ids[0], ids[1]]

    removed = await client.delete(
        f"/api/v1/tasks/variants/{variant_id}/tasks/{ids[0]}", headers=admin_headers
    )
    assert removed.status_code == 204
    detail2 = await client.get(f"/api/v1/tasks/variants/{variant_id}", headers=admin_headers)
    assert detail2.json()["tasks_count"] == 2


async def test_reorder_rejects_foreign_set(client, admin_headers):
    variant_id = await _new_variant(client, admin_headers)
    created = await client.post(
        f"/api/v1/tasks/variants/{variant_id}/tasks",
        json={"exam_number": 1, "answer_type": "matching", "key": "23", "text": "t"},
        headers=admin_headers,
    )
    resp = await client.post(
        f"/api/v1/tasks/variants/{variant_id}/reorder",
        json={"order": [str(uuid.uuid4())]},
        headers=admin_headers,
    )
    assert resp.status_code == 422
    assert created.status_code == 201


async def test_remove_missing_task(client, admin_headers):
    variant_id = await _new_variant(client, admin_headers)
    resp = await client.delete(
        f"/api/v1/tasks/variants/{variant_id}/tasks/{uuid.uuid4()}", headers=admin_headers
    )
    assert resp.status_code == 404


# ---------------------------------------------------- PATCH задания новыми полями


async def test_patch_task_structural_fields(client, admin_headers):
    variant_id = await _new_variant(client, admin_headers)
    created = await client.post(
        f"/api/v1/tasks/variants/{variant_id}/tasks",
        json={"exam_number": 1, "answer_type": "matching", "key": "23", "text": "t"},
        headers=admin_headers,
    )
    task_id = created.json()["id"]

    resp = await client.patch(
        f"/api/v1/tasks/{task_id}",
        json={"answer_type": "multi_select"},
        headers=admin_headers,
    )
    # Для задания №1 истории допустим только matching.
    assert resp.status_code == 422

    ok = await client.patch(
        f"/api/v1/tasks/{task_id}",
        json={"text": "Новое условие", "answer_spec": MATCHING_SPEC},
        headers=admin_headers,
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["text"] == "Новое условие"


async def test_patch_exam_number_updates_kim_number(client, admin_headers):
    """Номер задания ЕГЭ можно исправить после создания (Task.number тоже)."""
    variant_id = await _new_variant(client, admin_headers, subject="informatics")
    created = await client.post(
        f"/api/v1/tasks/variants/{variant_id}/tasks",
        json={"exam_number": 1, "answer_type": "text", "key": "42", "text": "t"},
        headers=admin_headers,
    )
    assert created.status_code == 201, created.text
    task_id = created.json()["id"]
    assert created.json()["number"] == 1
    assert created.json()["exam_number"] == 1

    resp = await client.patch(
        f"/api/v1/tasks/{task_id}",
        json={"exam_number": 5},
        headers=admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["number"] == 5
    assert resp.json()["exam_number"] == 5


async def test_patch_task_invalid_scoring_config(client, admin_headers):
    variant_id = await _new_variant(client, admin_headers)
    created = await client.post(
        f"/api/v1/tasks/variants/{variant_id}/tasks",
        json={"exam_number": 1, "answer_type": "matching", "key": "23", "text": "t"},
        headers=admin_headers,
    )
    resp = await client.patch(
        f"/api/v1/tasks/{created.json()['id']}",
        json={"scoring_config": {"strategy": "nope"}},
        headers=admin_headers,
    )
    assert resp.status_code == 422


# ---------------------------------------------------- JSON-импорт/экспорт


def _doc(**overrides) -> dict:
    doc = {
        "format": "kege-variant/1",
        "subject": "history",
        "title": "Импортированный вариант",
        "kind": "exam",
        "year": 2027,
        "stimuli": [
            {"ref": "s1", "kind": "text", "title": "Источник", "content": "Текст источника"}
        ],
        "tasks": [
            {
                "exam_number": 1,
                "part": 1,
                "max_score": 2,
                "answer_type": "matching",
                "text": "Установите соответствие",
                "key": "23",
                "answer_spec": MATCHING_SPEC,
                "stimulus_ref": "s1",
            },
            {
                "exam_number": 8,
                "answer_type": "short_text",
                "text": "Назовите термин",
                "key": "Иван",
            },
        ],
    }
    doc.update(overrides)
    return doc


async def test_import_json_ok(client, admin_headers):
    resp = await client.post("/api/v1/tasks/variants/import-json", json=_doc(), headers=admin_headers)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["subject"] == "history"
    assert body["tasks_count"] == 2
    assert body["stimuli_count"] == 1

    detail = await client.get(
        f"/api/v1/tasks/variants/{body['test_template_id']}", headers=admin_headers
    )
    assert detail.json()["source"] == "json_import"
    assert detail.json()["tasks"][0]["stimulus_id"] is not None


async def test_import_json_format_mismatch(client, admin_headers):
    resp = await client.post(
        "/api/v1/tasks/variants/import-json",
        json=_doc(format="kege-variant/2"),
        headers=admin_headers,
    )
    assert resp.status_code == 422
    assert "kege-variant/1" in resp.json()["detail"]


async def test_import_json_subject_query_mismatch(client, admin_headers):
    resp = await client.post(
        "/api/v1/tasks/variants/import-json?subject=social_studies",
        json=_doc(),
        headers=admin_headers,
    )
    assert resp.status_code == 422
    assert "не совпадает" in resp.json()["detail"].lower()


async def test_import_json_requires_subject_access(client, admin_headers, teacher_headers):
    resp = await client.post(
        "/api/v1/tasks/variants/import-json", json=_doc(), headers=teacher_headers
    )
    assert resp.status_code == 403


async def test_import_json_unknown_stimulus_ref(client, admin_headers):
    doc = _doc()
    doc["tasks"][0]["stimulus_ref"] = "missing"
    resp = await client.post("/api/v1/tasks/variants/import-json", json=doc, headers=admin_headers)
    assert resp.status_code == 422
    assert "условие" in resp.json()["detail"].lower()


async def test_import_json_invalid_task(client, admin_headers):
    doc = _doc()
    doc["tasks"][0]["answer_type"] = "text"  # для ист. №1 допустим только matching
    resp = await client.post("/api/v1/tasks/variants/import-json", json=doc, headers=admin_headers)
    assert resp.status_code == 422
    assert "Задание №1" in resp.json()["detail"]


async def test_export_round_trip(client, admin_headers):
    imported = await client.post(
        "/api/v1/tasks/variants/import-json", json=_doc(), headers=admin_headers
    )
    variant_id = imported.json()["test_template_id"]

    exported = await client.get(
        f"/api/v1/tasks/variants/{variant_id}/export", headers=admin_headers
    )
    assert exported.status_code == 200, exported.text
    doc = exported.json()
    assert doc["format"] == "kege-variant/1"
    assert doc["subject"] == "history"
    assert len(doc["tasks"]) == 2
    assert len(doc["stimuli"]) == 1
    assert doc["tasks"][0]["stimulus_ref"] == doc["stimuli"][0]["ref"]

    # Импортируем экспорт заново — структура должна воспроизвестись.
    again = await client.post(
        "/api/v1/tasks/variants/import-json", json=doc, headers=admin_headers
    )
    assert again.status_code == 201, again.text
    assert again.json()["tasks_count"] == 2
    assert again.json()["stimuli_count"] == 1


async def test_export_forbidden_for_stranger(client, admin_headers, teacher_headers):
    variant_id = await _new_variant(client, admin_headers, subject="history", title="Чужой")
    resp = await client.get(
        f"/api/v1/tasks/variants/{variant_id}/export", headers=teacher_headers
    )
    assert resp.status_code == 403


# ---------------------------------------------------- общие условия (stimuli)


async def test_create_stimulus(client, admin_headers):
    resp = await client.post(
        "/api/v1/stimuli",
        json={"subject": "history", "kind": "text", "title": "Источник", "content": "Текст"},
        headers=admin_headers,
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["subject"] == "history"


async def test_create_stimulus_requires_access(client, teacher_headers):
    resp = await client.post(
        "/api/v1/stimuli",
        json={"subject": "history", "kind": "text", "content": "Текст"},
        headers=teacher_headers,
    )
    assert resp.status_code == 403


async def test_create_stimulus_bad_kind(client, admin_headers):
    resp = await client.post(
        "/api/v1/stimuli",
        json={"subject": "history", "kind": "video", "content": "x"},
        headers=admin_headers,
    )
    assert resp.status_code == 422


async def test_stimulus_read_access(client, admin_headers, teacher_headers, teacher2_headers):
    created = await client.post(
        "/api/v1/stimuli",
        json={"subject": "history", "kind": "text", "title": "С", "content": "текст", "is_public": False},
        headers=admin_headers,
    )
    stimulus_id = created.json()["id"]

    ok = await client.get(f"/api/v1/stimuli/{stimulus_id}", headers=admin_headers)
    assert ok.status_code == 200

    # Посторонний учитель (информатика) не видит непубличное условие истории.
    denied = await client.get(f"/api/v1/stimuli/{stimulus_id}", headers=teacher_headers)
    assert denied.status_code == 404


async def test_public_stimulus_visible_to_subject_teacher(client, admin_headers, teacher_headers):
    created = await client.post(
        "/api/v1/stimuli",
        json={"subject": "history", "kind": "text", "content": "текст", "is_public": True},
        headers=admin_headers,
    )
    stimulus_id = created.json()["id"]

    # Учитель информатики не видит чужой предмет — даже публичное условие.
    denied = await client.get(f"/api/v1/stimuli/{stimulus_id}", headers=teacher_headers)
    assert denied.status_code == 404

    # Дадим учителю историю через админа — теперь условие доступно.
    await _grant(client, admin_headers, "teacher", ["history"])
    allowed = await client.get(f"/api/v1/stimuli/{stimulus_id}", headers=teacher_headers)
    assert allowed.status_code == 200, allowed.text


async def test_stimulus_list_scoped_by_subject(client, admin_headers):
    await client.post(
        "/api/v1/stimuli",
        json={"subject": "history", "kind": "text", "content": "1"},
        headers=admin_headers,
    )
    await client.post(
        "/api/v1/stimuli",
        json={"subject": "social_studies", "kind": "text", "content": "2"},
        headers=admin_headers,
    )
    resp = await client.get("/api/v1/stimuli?subject=history", headers=admin_headers)
    assert resp.status_code == 200
    assert all(s["subject"] == "history" for s in resp.json())
    assert len(resp.json()) == 1


async def test_patch_and_delete_stimulus(client, admin_headers):
    created = await client.post(
        "/api/v1/stimuli",
        json={"subject": "history", "kind": "text", "content": "старое"},
        headers=admin_headers,
    )
    stimulus_id = created.json()["id"]

    patched = await client.patch(
        f"/api/v1/stimuli/{stimulus_id}",
        json={"content": "новое", "is_public": True},
        headers=admin_headers,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["content"] == "новое"
    assert patched.json()["is_public"] is True

    deleted = await client.delete(f"/api/v1/stimuli/{stimulus_id}", headers=admin_headers)
    assert deleted.status_code == 204

    gone = await client.get(f"/api/v1/stimuli/{stimulus_id}", headers=admin_headers)
    assert gone.status_code == 404


async def test_delete_stimulus_detaches_tasks(client, admin_headers, teacher_headers):
    """Удаление условия не ломает задания: ``tasks.stimulus_id`` становится NULL."""
    await _grant(client, admin_headers, "teacher", ["history"])
    variant_id = await _new_variant(client, teacher_headers, subject="history", title="Отвязка")
    stimulus = await client.post(
        "/api/v1/stimuli",
        json={"subject": "history", "kind": "text", "content": "источник"},
        headers=teacher_headers,
    )
    stimulus_id = stimulus.json()["id"]
    await client.post(
        f"/api/v1/tasks/variants/{variant_id}/tasks",
        json={
            "exam_number": 1,
            "answer_type": "matching",
            "key": "23",
            "text": "t",
            "answer_spec": MATCHING_SPEC,
            "stimulus_id": stimulus_id,
        },
        headers=teacher_headers,
    )

    deleted = await client.delete(f"/api/v1/stimuli/{stimulus_id}", headers=teacher_headers)
    assert deleted.status_code == 204, deleted.text

    detail = await client.get(f"/api/v1/tasks/variants/{variant_id}", headers=teacher_headers)
    assert detail.status_code == 200, detail.text
    assert detail.json()["tasks"][0]["stimulus_id"] is None


async def test_task_stimulus_visible_to_student_with_attempt(
    client, admin_headers, teacher_headers, student_headers
):
    """Ученик видит общее условие, если по варианту с этим заданием есть попытка."""
    await _grant(client, admin_headers, "teacher", ["history"])
    variant_id = await _new_variant(client, teacher_headers, subject="history", title="Ист-стимул")
    stimulus = await client.post(
        "/api/v1/stimuli",
        json={"subject": "history", "kind": "text", "content": "источник"},
        headers=teacher_headers,
    )
    stimulus_id = stimulus.json()["id"]
    await client.post(
        f"/api/v1/tasks/variants/{variant_id}/tasks",
        json={
            "exam_number": 1,
            "answer_type": "matching",
            "key": "23",
            "text": "t",
            "answer_spec": MATCHING_SPEC,
            "stimulus_id": stimulus_id,
        },
        headers=teacher_headers,
    )

    # До попытки ученику условие недоступно.
    before = await client.get(f"/api/v1/stimuli/{stimulus_id}", headers=student_headers)
    assert before.status_code == 404

    group_id = await create_group(client, teacher_headers, name="История-группа")
    assignment_id = await create_assignment(client, teacher_headers, variant_id, group_id)
    lst = await client.get("/api/v1/groups/", headers=teacher_headers)
    code = next(g["invite_code"] for g in lst.json() if g["id"] == group_id)
    await client.post("/api/v1/groups/join", json={"invite_code": code}, headers=student_headers)
    started = await client.post(
        "/api/v1/attempts/start", json={"assignment_id": assignment_id}, headers=student_headers
    )
    assert started.status_code == 201, started.text

    after = await client.get(f"/api/v1/stimuli/{stimulus_id}", headers=student_headers)
    assert after.status_code == 200, after.text

    # Полезная нагрузка попытки несёт поля для виджетов Части 1 и общее условие.
    task = started.json()["tasks"][0]
    assert task["answer_type"] == "matching"
    assert task["part"] == 1
    assert task["answer_spec"]["rows"] == ["А", "Б"]
    assert task["stimulus"]["content"] == "источник"
    assert task["stimulus"]["id"] == stimulus_id

    # Разбор попытки (для учителя) тоже отдаёт эти поля.
    attempt_id = started.json()["attempt_id"]
    detail = await client.get(f"/api/v1/attempts/{attempt_id}", headers=teacher_headers)
    assert detail.status_code == 200, detail.text
    detail_task = detail.json()["tasks"][0]
    assert detail_task["answer_type"] == "matching"
    assert detail_task["answer_spec"]["rows"] == ["А", "Б"]
    assert detail_task["stimulus"]["id"] == stimulus_id


# ---------------------------------------------------- дублирование (ТЗ, раздел 8)


async def _add_matching(client, headers, variant_id, key="23") -> str:
    resp = await client.post(
        f"/api/v1/tasks/variants/{variant_id}/tasks",
        json={
            "exam_number": 1,
            "answer_type": "matching",
            "text": "t",
            "key": key,
            "answer_spec": MATCHING_SPEC,
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def test_duplicate_variant_makes_independent_copy(client, admin_headers):
    variant_id = await _new_variant(client, admin_headers, title="Оригинал")
    await _add_matching(client, admin_headers, variant_id)
    await _add_matching(client, admin_headers, variant_id, key="31")

    resp = await client.post(
        f"/api/v1/tasks/variants/{variant_id}/duplicate",
        json={"title": "Копия"},
        headers=admin_headers,
    )
    assert resp.status_code == 201, resp.text
    copy = resp.json()
    assert copy["id"] != variant_id
    assert copy["title"] == "Копия"
    assert copy["subject"] == "history"
    assert copy["tasks_count"] == 2

    # У копии свои задания: правка оригинала её не затрагивает.
    detail = await client.get(f"/api/v1/tasks/variants/{copy['id']}", headers=admin_headers)
    copy_task_ids = [t["task_id"] for t in detail.json()["tasks"]]
    original = await client.get(f"/api/v1/tasks/variants/{variant_id}", headers=admin_headers)
    original_task_ids = [t["task_id"] for t in original.json()["tasks"]]
    assert set(copy_task_ids).isdisjoint(original_task_ids)

    # Порядок сохранён.
    assert [t["key"] for t in detail.json()["tasks"]] == ["23", "31"]


async def test_duplicate_variant_default_title_and_public(client, admin_headers):
    variant_id = await _new_variant(client, admin_headers, title="Демо", is_public=True)
    resp = await client.post(
        f"/api/v1/tasks/variants/{variant_id}/duplicate",
        headers=admin_headers,
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["title"] == "Демо (копия)"
    assert resp.json()["is_public"] is True


async def test_duplicate_variant_denied_without_subject_access(
    client, admin_headers, teacher_headers
):
    # Вариант истории, а учитель по умолчанию только с информатикой.
    variant_id = await _new_variant(client, admin_headers, subject="history", title="Чужая история")
    resp = await client.post(
        f"/api/v1/tasks/variants/{variant_id}/duplicate",
        headers=teacher_headers,
    )
    assert resp.status_code == 403


async def test_duplicate_variant_allows_copying_public_foreign_variant(
    client, admin_headers, teacher_headers
):
    """Общий вариант своего предмета можно скопировать себе (ТЗ, раздел 4.4)."""
    await _grant(client, admin_headers, "teacher", ["history"])
    variant_id = await _new_variant(client, admin_headers, title="Общий", is_public=True)
    resp = await client.post(
        f"/api/v1/tasks/variants/{variant_id}/duplicate",
        headers=teacher_headers,
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["id"] != variant_id


async def test_duplicate_task_appends_copy(client, admin_headers):
    variant_id = await _new_variant(client, admin_headers)
    task_id = await _add_matching(client, admin_headers, variant_id, key="23")

    resp = await client.post(
        f"/api/v1/tasks/variants/{variant_id}/tasks/{task_id}/duplicate",
        headers=admin_headers,
    )
    assert resp.status_code == 201, resp.text
    clone = resp.json()
    assert clone["id"] != task_id
    assert clone["key"] == "23"
    assert clone["answer_spec"]["rows"] == ["А", "Б"]
    assert "key" not in clone["answer_spec"]

    detail = await client.get(f"/api/v1/tasks/variants/{variant_id}", headers=admin_headers)
    ids = [t["task_id"] for t in detail.json()["tasks"]]
    assert ids == [task_id, clone["id"]]  # копия в конце


async def test_duplicate_task_from_foreign_variant_is_404(client, admin_headers):
    variant_a = await _new_variant(client, admin_headers, title="A")
    task_id = await _add_matching(client, admin_headers, variant_a)

    variant_b = await _new_variant(client, admin_headers, title="B")
    resp = await client.post(
        f"/api/v1/tasks/variants/{variant_b}/tasks/{task_id}/duplicate",
        headers=admin_headers,
    )
    assert resp.status_code == 404


async def test_duplicate_task_requires_variant_manage(
    client, admin_headers, teacher_headers
):
    await _grant(client, admin_headers, "teacher", ["history"])
    variant_id = await _new_variant(client, admin_headers, title="Чужой")
    task_id = await _add_matching(client, admin_headers, variant_id)
    resp = await client.post(
        f"/api/v1/tasks/variants/{variant_id}/tasks/{task_id}/duplicate",
        headers=teacher_headers,
    )
    assert resp.status_code == 403
