"""Тесты назначений: /api/v1/assignments/*"""
from tests.conftest import create_group, create_assignment


async def test_create_assignment(client, teacher_headers, seeded_variant):
    group_id = await create_group(client, teacher_headers)
    resp = await client.post(
        "/api/v1/assignments/",
        json={"test_template_id": seeded_variant["test_template_id"], "group_id": group_id},
        headers=teacher_headers,
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["group_id"] == group_id
    assert body["test_template_id"] == seeded_variant["test_template_id"]


async def test_create_assignment_unknown_template(client, teacher_headers):
    group_id = await create_group(client, teacher_headers)
    resp = await client.post(
        "/api/v1/assignments/",
        json={"test_template_id": 999999, "group_id": group_id},
        headers=teacher_headers,
    )
    assert resp.status_code == 404


async def test_create_assignment_foreign_group_forbidden(client, teacher_headers, teacher2_headers, seeded_variant):
    foreign_group = await create_group(client, teacher2_headers)
    resp = await client.post(
        "/api/v1/assignments/",
        json={"test_template_id": seeded_variant["test_template_id"], "group_id": foreign_group},
        headers=teacher_headers,
    )
    assert resp.status_code == 403


async def test_create_assignment_forbidden_for_student(client, student_headers, seeded_variant):
    resp = await client.post(
        "/api/v1/assignments/",
        json={"test_template_id": seeded_variant["test_template_id"], "group_id": 1},
        headers=student_headers,
    )
    assert resp.status_code == 403


async def test_teacher_sees_own_assignments(client, teacher_headers, seeded_variant):
    group_id = await create_group(client, teacher_headers)
    await create_assignment(client, teacher_headers, seeded_variant["test_template_id"], group_id)

    resp = await client.get("/api/v1/assignments/", headers=teacher_headers)
    assert resp.status_code == 200
    assert len(resp.json()) == 1


async def test_student_sees_assignments_of_own_groups(client, teacher_headers, student_headers, seeded_variant):
    group_id = await create_group(client, teacher_headers)
    assignment_id = await create_assignment(client, teacher_headers, seeded_variant["test_template_id"], group_id)

    # До вступления ученик ничего не видит
    before = await client.get("/api/v1/assignments/", headers=student_headers)
    assert before.json() == []

    # Вступаем в группу
    lst = await client.get("/api/v1/groups/", headers=teacher_headers)
    code = lst.json()[0]["invite_code"]
    await client.post("/api/v1/groups/join", json={"invite_code": code}, headers=student_headers)

    after = await client.get("/api/v1/assignments/", headers=student_headers)
    assert after.status_code == 200
    assert [a["id"] for a in after.json()] == [assignment_id]


async def test_list_assignments_filter_by_subject(client, admin_headers, teacher_headers, seeded_variant):
    """?subject= фильтрует список назначений по предмету варианта (ТЗ, раздел 4)."""
    # Учителю выдаём второй предмет, чтобы создать вариант по истории.
    users = (await client.get("/api/v1/users/", headers=admin_headers)).json()
    teacher_id = next(u["id"] for u in users["items"] if u["username"] == "teacher")
    grant = await client.put(
        f"/api/v1/users/{teacher_id}/subjects",
        json={"subjects": ["informatics", "history"]},
        headers=admin_headers,
    )
    assert grant.status_code == 200, grant.text

    group_id = await create_group(client, teacher_headers)
    info_assignment = await create_assignment(client, teacher_headers, seeded_variant["test_template_id"], group_id)

    variant = await client.post(
        "/api/v1/tasks/variants",
        json={"subject": "history", "title": "История-тест"},
        headers=teacher_headers,
    )
    assert variant.status_code == 201, variant.text
    history_assignment = await create_assignment(client, teacher_headers, variant.json()["id"], group_id)

    # Без фильтра — оба назначения.
    all_resp = await client.get("/api/v1/assignments/", headers=teacher_headers)
    assert {a["id"] for a in all_resp.json()} == {info_assignment, history_assignment}

    # Только история.
    history_resp = await client.get("/api/v1/assignments/?subject=history", headers=teacher_headers)
    assert [a["id"] for a in history_resp.json()] == [history_assignment]
    # Serializer отдаёт предмет варианта (для цветовой индикации в аналитике).
    assert history_resp.json()[0]["subject"] == "history"

    # Только информатика.
    info_resp = await client.get("/api/v1/assignments/?subject=informatics", headers=teacher_headers)
    assert [a["id"] for a in info_resp.json()] == [info_assignment]
    assert info_resp.json()[0]["subject"] == "informatics"

    # Неизвестный предмет — пусто.
    empty_resp = await client.get("/api/v1/assignments/?subject=chemistry", headers=teacher_headers)
    assert empty_resp.json() == []


# ---------------------------------------------------- карточка назначения (новый эндпоинт)


async def test_get_assignment_owner(client, teacher_headers, seeded_variant):
    group_id = await create_group(client, teacher_headers)
    assignment_id = await create_assignment(
        client, teacher_headers, seeded_variant["test_template_id"], group_id
    )

    resp = await client.get(f"/api/v1/assignments/{assignment_id}", headers=teacher_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["id"] == assignment_id
    assert resp.json()["group_id"] == group_id


async def test_get_assignment_foreign_teacher_forbidden(client, teacher_headers, teacher2_headers, seeded_variant):
    group_id = await create_group(client, teacher_headers)
    assignment_id = await create_assignment(
        client, teacher_headers, seeded_variant["test_template_id"], group_id
    )

    resp = await client.get(f"/api/v1/assignments/{assignment_id}", headers=teacher2_headers)
    assert resp.status_code == 403


async def test_get_assignment_student_member(client, teacher_headers, student_headers, seeded_variant):
    group_id = await create_group(client, teacher_headers)
    assignment_id = await create_assignment(
        client, teacher_headers, seeded_variant["test_template_id"], group_id
    )
    lst = await client.get("/api/v1/groups/", headers=teacher_headers)
    code = lst.json()[0]["invite_code"]
    await client.post("/api/v1/groups/join", json={"invite_code": code}, headers=student_headers)

    resp = await client.get(f"/api/v1/assignments/{assignment_id}", headers=student_headers)
    assert resp.status_code == 200


async def test_get_assignment_student_not_member_forbidden(
    client, teacher_headers, student_headers, seeded_variant, make_user, auth_headers
):
    group_id = await create_group(client, teacher_headers)
    assignment_id = await create_assignment(
        client, teacher_headers, seeded_variant["test_template_id"], group_id
    )

    u, p = await make_user("outsider", "outsiderpass", "student")
    outsider_headers = await auth_headers(u, p)
    resp = await client.get(f"/api/v1/assignments/{assignment_id}", headers=outsider_headers)
    assert resp.status_code == 403


async def test_get_assignment_not_found(client, teacher_headers):
    resp = await client.get("/api/v1/assignments/999999", headers=teacher_headers)
    assert resp.status_code == 404