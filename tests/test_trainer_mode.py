"""Тесты режима тренажёра: проверка ответа по каждому заданию.

Покрывают:
- режим назначения (mode: trainer/exam);
- эндпоинт POST /api/v1/attempts/{id}/check;
- частичную проверку заданий 26/27 (ответ из двух значений через пробел).
"""
from tests.conftest import create_group, get_group_invite_code

# Вариант с двухбалльными заданиями 26/27 (ответ — два значения через пробел).
TWO_POINT_TASKS = [
    {"taskId": 2601, "number": 26, "text": "<p>Задание 26</p>", "key": "7040 52204", "files": []},
    {"taskId": 2701, "number": 27, "text": "<p>Задание 27</p>", "key": "539936 100704", "files": []},
]


async def _import_two_point_variant(client, admin_headers, monkeypatch):
    async def fake_fetch_kim_data(kim_number):
        return TWO_POINT_TASKS

    monkeypatch.setattr("app.services.kege_importer.fetch_kim_variant", fake_fetch_kim_data)
    # Общий вариант: его импортирует администратор, а назначает учитель.
    resp = await client.post("/api/v1/tasks/import/888?is_public=true", headers=admin_headers)
    assert resp.status_code == 201, resp.text
    return resp.json()["test_template_id"]


async def _enroll(client, teacher_headers, student_headers, group_id):
    code = await get_group_invite_code(client, teacher_headers, group_id)
    resp = await client.post(
        "/api/v1/groups/join", json={"invite_code": code}, headers=student_headers
    )
    assert resp.status_code == 200, resp.text


async def test_assignment_mode_defaults_to_exam(client, teacher_headers, seeded_variant):
    grp = await create_group(client, teacher_headers)
    resp = await client.post(
        "/api/v1/assignments/",
        json={"test_template_id": seeded_variant["test_template_id"], "group_id": grp},
        headers=teacher_headers,
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["mode"] == "exam"


async def test_assignment_mode_can_be_changed(client, teacher_headers, seeded_variant):
    grp = await create_group(client, teacher_headers)
    created = await client.post(
        "/api/v1/assignments/",
        json={"test_template_id": seeded_variant["test_template_id"], "group_id": grp},
        headers=teacher_headers,
    )
    assignment_id = created.json()["id"]

    resp = await client.patch(
        f"/api/v1/assignments/{assignment_id}", json={"mode": "trainer"}, headers=teacher_headers
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["mode"] == "trainer"


async def test_check_forbidden_in_exam_mode(client, teacher_headers, student_headers, enrolled_assignment):
    started = (
        await client.post(
            "/api/v1/attempts/start",
            json={"assignment_id": enrolled_assignment["assignment_id"]},
            headers=student_headers,
        )
    ).json()
    task_id = started["tasks"][0]["task_id"]
    resp = await client.post(
        f"/api/v1/attempts/{started['attempt_id']}/check",
        json={"task_id": task_id, "user_answer": "42"},
        headers=student_headers,
    )
    assert resp.status_code == 400
    assert "тренаж" in resp.json()["detail"].lower()


async def test_trainer_check_immediate_feedback(
    client, teacher_headers, student_headers, seeded_variant, monkeypatch
):
    # Используем обычный мок-вариант (задания 1 -> 42, 2 -> ABC)
    grp = await create_group(client, teacher_headers)
    await _enroll(client, teacher_headers, student_headers, grp)
    created = await client.post(
        "/api/v1/assignments/",
        json={"test_template_id": seeded_variant["test_template_id"], "group_id": grp, "mode": "trainer"},
        headers=teacher_headers,
    )
    assert created.status_code == 201, created.text
    assignment_id = created.json()["id"]
    assert created.json()["mode"] == "trainer"

    started = (
        await client.post(
            "/api/v1/attempts/start", json={"assignment_id": assignment_id}, headers=student_headers
        )
    ).json()
    attempt_id = started["attempt_id"]
    t1, t2 = started["tasks"][0]["task_id"], started["tasks"][1]["task_id"]

    # Неверный ответ
    bad = await client.post(
        f"/api/v1/attempts/{attempt_id}/check",
        json={"task_id": t1, "user_answer": "wrong"},
        headers=student_headers,
    )
    assert bad.status_code == 200, bad.text
    assert bad.json()["status"] == "incorrect"
    assert bad.json()["attempt_score"] == 0.0

    # Исправляем — верный ответ
    good = await client.post(
        f"/api/v1/attempts/{attempt_id}/check",
        json={"task_id": t1, "user_answer": " 42 "},
        headers=student_headers,
    )
    assert good.status_code == 200, good.text
    assert good.json()["status"] == "correct"
    assert good.json()["points"] == 1.0
    assert good.json()["correct_key"] is None
    assert good.json()["attempt_score"] == 1.0

    # Второе задание — верно
    second = await client.post(
        f"/api/v1/attempts/{attempt_id}/check",
        json={"task_id": t2, "user_answer": "ABC"},
        headers=student_headers,
    )
    assert second.json()["status"] == "correct"
    assert second.json()["attempt_score"] == 2.0

    # Учитель видит незавершённую попытку с динамикой
    teacher_view = await client.get(f"/api/v1/attempts/{attempt_id}", headers=teacher_headers)
    assert teacher_view.status_code == 200, teacher_view.text
    assert teacher_view.json()["is_finished"] is False
    assert all(t["status"] == "correct" for t in teacher_view.json()["tasks"])

    # Завершаем тренировку
    done = await client.post(
        f"/api/v1/attempts/{attempt_id}/submit",
        json={
            "answers": [
                {"task_id": t1, "user_answer": "42"},
                {"task_id": t2, "user_answer": "ABC"},
            ]
        },
        headers=student_headers,
    )
    assert done.status_code == 200, done.text
    assert done.json()["correct_answers"] == 2
    assert done.json()["score"] == 2.0
    review = await client.get(f"/api/v1/attempts/{attempt_id}", headers=student_headers)
    assert review.status_code == 200, review.text
    assert {task["key"] for task in review.json()["tasks"]} == {"42", "ABC"}


async def test_trainer_check_unknown_task(
    client, teacher_headers, student_headers, seeded_variant
):
    grp = await create_group(client, teacher_headers)
    await _enroll(client, teacher_headers, student_headers, grp)
    created = await client.post(
        "/api/v1/assignments/",
        json={"test_template_id": seeded_variant["test_template_id"], "group_id": grp, "mode": "trainer"},
        headers=teacher_headers,
    )
    assignment_id = created.json()["id"]
    started = (
        await client.post(
            "/api/v1/attempts/start", json={"assignment_id": assignment_id}, headers=student_headers
        )
    ).json()

    import uuid

    resp = await client.post(
        f"/api/v1/attempts/{started['attempt_id']}/check",
        json={"task_id": str(uuid.uuid4()), "user_answer": "42"},
        headers=student_headers,
    )
    assert resp.status_code == 404


async def test_two_point_partial_scoring(
    client, admin_headers, teacher_headers, student_headers, monkeypatch
):
    template_id = await _import_two_point_variant(client, admin_headers, monkeypatch)
    grp = await create_group(client, teacher_headers)
    await _enroll(client, teacher_headers, student_headers, grp)
    created = await client.post(
        "/api/v1/assignments/",
        json={"test_template_id": template_id, "group_id": grp, "mode": "trainer"},
        headers=teacher_headers,
    )
    assert created.status_code == 201, created.text
    assignment_id = created.json()["id"]

    started = (
        await client.post(
            "/api/v1/attempts/start", json={"assignment_id": assignment_id}, headers=student_headers
        )
    ).json()
    attempt_id = started["attempt_id"]
    t26, t27 = started["tasks"][0]["task_id"], started["tasks"][1]["task_id"]

    # Частичный ответ: одно из двух значений верное
    partial = await client.post(
        f"/api/v1/attempts/{attempt_id}/check",
        json={"task_id": t26, "user_answer": "7040"},
        headers=student_headers,
    )
    assert partial.status_code == 200, partial.text
    body = partial.json()
    assert body["status"] == "partial"
    assert body["is_correct"] is False
    assert body["points"] == 1.0
    assert body["max_points"] == 2
    assert body["correct_key"] is None

    # Оба значения — полный балл
    full = await client.post(
        f"/api/v1/attempts/{attempt_id}/check",
        json={"task_id": t26, "user_answer": "52204 7040"},
        headers=student_headers,
    )
    assert full.json()["status"] == "correct"
    assert full.json()["points"] == 2.0

    # Задание 27 — частично (одно из двух верно)
    await client.post(
        f"/api/v1/attempts/{attempt_id}/check",
        json={"task_id": t27, "user_answer": "999 100704"},
        headers=student_headers,
    )

    done = await client.post(
        f"/api/v1/attempts/{attempt_id}/submit",
        json={
            "answers": [
                {"task_id": t26, "user_answer": "7040 52204"},
                {"task_id": t27, "user_answer": "999 100704"},
            ]
        },
        headers=student_headers,
    )
    assert done.status_code == 200, done.text
    body = done.json()
    assert body["correct_answers"] == 1
    assert body["partial_answers"] == 1
    assert body["score"] == 3.0
    assert body["max_score"] == 4
    detail = await client.get(f"/api/v1/attempts/{attempt_id}", headers=student_headers)
    assert detail.status_code == 200, detail.text
    keys = {task["task_id"]: task["key"] for task in detail.json()["tasks"]}
    assert keys[t26] == "7040 52204"


async def test_two_point_variant_hides_key_when_show_answers_disabled(
    client, admin_headers, teacher_headers, student_headers, monkeypatch
):
    template_id = await _import_two_point_variant(client, admin_headers, monkeypatch)
    grp = await create_group(client, teacher_headers)
    await _enroll(client, teacher_headers, student_headers, grp)
    created = await client.post(
        "/api/v1/assignments/",
        json={
            "test_template_id": template_id,
            "group_id": grp,
            "mode": "trainer",
            "show_answers": False,
        },
        headers=teacher_headers,
    )
    assignment_id = created.json()["id"]
    assert created.status_code == 201, created.text

    started = (
        await client.post(
            "/api/v1/attempts/start", json={"assignment_id": assignment_id}, headers=student_headers
        )
    ).json()

    attempt_id = started["attempt_id"]
    t26 = started["tasks"][0]["task_id"]
    resp = await client.post(
        f"/api/v1/attempts/{attempt_id}/check",
        json={"task_id": t26, "user_answer": "7040"},
        headers=student_headers,
    )
    assert resp.status_code == 200, resp.text
    # Статус ученик видит, а сам правильный ответ — нет
    assert resp.json()["status"] == "partial"
    assert resp.json()["correct_key"] is None


async def test_analytics_reflects_trainer_dynamics(
    client, admin_headers, teacher_headers, student_headers, monkeypatch
):
    """Аналитика назначения показывает незавершённую тренировку и статусы по заданиям."""
    template_id = await _import_two_point_variant(client, admin_headers, monkeypatch)
    grp = await create_group(client, teacher_headers)
    await _enroll(client, teacher_headers, student_headers, grp)
    created = await client.post(
        "/api/v1/assignments/",
        json={"test_template_id": template_id, "group_id": grp, "mode": "trainer"},
        headers=teacher_headers,
    )
    assignment_id = created.json()["id"]

    started = (
        await client.post(
            "/api/v1/attempts/start", json={"assignment_id": assignment_id}, headers=student_headers
        )
    ).json()
    attempt_id = started["attempt_id"]
    t26, t27 = started["tasks"][0]["task_id"], started["tasks"][1]["task_id"]

    # Ответы сохраняются сразу после проверки — учитель видит динамику.
    await client.post(
        f"/api/v1/attempts/{attempt_id}/check",
        json={"task_id": t26, "user_answer": "7040"},
        headers=student_headers,
    )
    await client.post(
        f"/api/v1/attempts/{attempt_id}/check",
        json={"task_id": t27, "user_answer": "539936 100704"},
        headers=student_headers,
    )

    analytics = await client.get(
        f"/api/v1/analytics/assignments/{assignment_id}", headers=teacher_headers
    )
    assert analytics.status_code == 200, analytics.text
    body = analytics.json()
    assert body["mode"] == "trainer"
    assert body["max_score"] == 4
    sub = body["submissions"][0]
    assert sub["is_finished"] is False
    assert sub["score"] == 3.0
    assert sub["statuses"] == {"1": "partial", "2": "correct"}

    # История попыток ученика обогащена названием варианта, режимом и максимумом.
    listing = await client.get("/api/v1/attempts/", headers=student_headers)
    assert listing.status_code == 200, listing.text
    item = next(a for a in listing.json() if a["attempt_id"] == attempt_id)
    assert item["variant_title"]
    assert item["mode"] == "trainer"
    assert item["max_score"] == 4
    assert item["is_finished"] is False
    assert item["score"] == 3.0
