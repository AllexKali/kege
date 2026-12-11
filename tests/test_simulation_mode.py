"""Тесты режима «Станция КЕГЭ» (mode: simulation).

Покрывают:
- приём режима ``simulation`` при создании, изменении и массовом назначении;
- номер КИМ в карточке назначения (``external_kim``) для шапки станции;
- поведение попытки: как в проверочной, без копирования ответов тренажёра.
"""
from tests.conftest import create_group, get_group_invite_code


async def _enroll(client, teacher_headers, student_headers, group_id):
    code = await get_group_invite_code(client, teacher_headers, group_id)
    resp = await client.post(
        "/api/v1/groups/join", json={"invite_code": code}, headers=student_headers
    )
    assert resp.status_code == 200, resp.text


async def _create_assignment(client, headers, template_id, group_id, **extra):
    resp = await client.post(
        "/api/v1/assignments/",
        json={"test_template_id": template_id, "group_id": group_id, **extra},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def test_assignment_accepts_simulation_mode(client, teacher_headers, seeded_variant):
    """Создание и изменение назначения принимают режим станции КЕГЭ."""
    grp = await create_group(client, teacher_headers)
    created = await _create_assignment(
        client,
        teacher_headers,
        seeded_variant["test_template_id"],
        grp,
        mode="simulation",
    )
    assert created["mode"] == "simulation"
    # Номер КИМ нужен полноэкранной станции для шапки и бланка регистрации.
    assert created["external_kim"] == 777

    assignment_id = created["id"]
    to_exam = await client.patch(
        f"/api/v1/assignments/{assignment_id}",
        json={"mode": "exam"},
        headers=teacher_headers,
    )
    assert to_exam.status_code == 200, to_exam.text
    assert to_exam.json()["mode"] == "exam"

    back_to_simulation = await client.patch(
        f"/api/v1/assignments/{assignment_id}",
        json={"mode": "simulation"},
        headers=teacher_headers,
    )
    assert back_to_simulation.status_code == 200, back_to_simulation.text
    assert back_to_simulation.json()["mode"] == "simulation"


async def test_bulk_assignment_accepts_simulation_mode(client, teacher_headers, seeded_variant):
    """Массовое назначение тоже поддерживает станцию КЕГЭ."""
    grp = await create_group(client, teacher_headers)
    resp = await client.post(
        "/api/v1/assignments/bulk",
        json={
            "test_template_id": seeded_variant["test_template_id"],
            "group_ids": [grp],
            "mode": "simulation",
        },
        headers=teacher_headers,
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["count"] == 1
    assert body["assignments"][0]["mode"] == "simulation"


async def test_simulation_assignment_in_calendar(client, teacher_headers, seeded_variant):
    """В календаре станция КЕГЭ подписана отдельно от тренажёра и проверочной."""
    grp = await create_group(client, teacher_headers)
    created = await _create_assignment(
        client,
        teacher_headers,
        seeded_variant["test_template_id"],
        grp,
        mode="simulation",
        start_time="2026-11-10T10:00:00",
        deadline="2026-11-10T12:00:00",
    )
    resp = await client.get(
        "/api/v1/calendar",
        params={"start": "2026-11-01T00:00:00", "end": "2026-12-01T00:00:00"},
        headers=teacher_headers,
    )
    assert resp.status_code == 200, resp.text
    item = next(
        item
        for item in resp.json()
        if item["kind"] == "assignment" and item["assignment_id"] == created["id"]
    )
    assert item["event_type"] == "Станция КЕГЭ"
    assert item["color"] == "rose"


async def test_simulation_attempt_behaves_like_exam(
    client, teacher_headers, student_headers, seeded_variant
):
    """Станция КЕГЭ: сдача в конце, без копирования ответов тренажёра."""
    grp = await create_group(client, teacher_headers)
    await _enroll(client, teacher_headers, student_headers, grp)
    created = await _create_assignment(
        client,
        teacher_headers,
        seeded_variant["test_template_id"],
        grp,
        mode="simulation",
        max_attempts=2,
    )
    assignment_id = created["id"]

    first = (
        await client.post(
            "/api/v1/attempts/start",
            json={"assignment_id": assignment_id},
            headers=student_headers,
        )
    ).json()
    assert first["mode"] == "simulation"
    assert first["resumed"] is False
    task_1, task_2 = first["tasks"][0]["task_id"], first["tasks"][1]["task_id"]

    # Проверка по одному заданию доступна только в тренажёре.
    check = await client.post(
        f"/api/v1/attempts/{first['attempt_id']}/check",
        json={"task_id": task_1, "user_answer": "42"},
        headers=student_headers,
    )
    assert check.status_code == 400, check.text
    assert "тренаж" in check.json()["detail"].lower()

    submitted = await client.post(
        f"/api/v1/attempts/{first['attempt_id']}/submit",
        json={
            "answers": [
                {"task_id": task_1, "user_answer": "42"},
                {"task_id": task_2, "user_answer": "wrong"},
            ]
        },
        headers=student_headers,
    )
    assert submitted.status_code == 200, submitted.text
    assert submitted.json()["correct_answers"] == 1
    assert submitted.json()["score"] == 1.0

    # Вторая попытка станции не копирует ответы предыдущей (это поведение
    # только тренажёра), но лимит попыток и режим соблюдаются.
    second = (
        await client.post(
            "/api/v1/attempts/start",
            json={"assignment_id": assignment_id},
            headers=student_headers,
        )
    ).json()
    assert second["resumed"] is False
    assert second["mode"] == "simulation"
    assert {task["user_answer"] for task in second["tasks"]} == {""}
