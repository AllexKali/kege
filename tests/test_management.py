"""Тесты эндпоинтов управления:
- PATCH/DELETE /api/v1/users/{id}
- DELETE /api/v1/groups/{gid}/students/{sid}
- PATCH/DELETE /api/v1/assignments/{id}
- GET/DELETE /api/v1/tasks/variants/{id}, PATCH /api/v1/tasks/{id}
- GET /api/v1/attempts/ и /api/v1/attempts/{id}
- POST /api/v1/auth/change-password
"""
from tests.conftest import get_user_id, create_group


async def _start(client, headers, assignment_id):
    resp = await client.post(
        "/api/v1/attempts/start", json={"assignment_id": assignment_id}, headers=headers
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _submit_correct(client, headers, started):
    """Сдаёт попытку с правильными ответами (мок-задания: 1 -> 42, 2 -> ABC)."""
    answers = [
        {"task_id": started["tasks"][0]["task_id"], "user_answer": "42"},
        {"task_id": started["tasks"][1]["task_id"], "user_answer": "ABC"},
    ]
    resp = await client.post(
        f"/api/v1/attempts/{started['attempt_id']}/submit",
        json={"answers": answers},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


# =====================================================================
# PATCH / DELETE пользователей
# =====================================================================

async def test_teacher_can_deactivate_student(client, teacher_headers):
    created = await client.post(
        "/api/v1/users/",
        json={"username": "pupil_off", "password": "pass1234", "role": "student"},
        headers=teacher_headers,
    )
    assert created.status_code == 201, created.text
    uid = created.json()["id"]

    resp = await client.patch(f"/api/v1/users/{uid}", json={"is_active": False}, headers=teacher_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["is_active"] is False

    login = await client.post("/api/v1/auth/login", data={"username": "pupil_off", "password": "pass1234"})
    assert login.status_code == 403


async def test_teacher_can_activate_student(client, teacher_headers):
    created = await client.post(
        "/api/v1/users/",
        json={"username": "pupil_on", "password": "pass1234", "role": "student"},
        headers=teacher_headers,
    )
    assert created.status_code == 201, created.text
    uid = created.json()["id"]
    await client.patch(f"/api/v1/users/{uid}", json={"is_active": False}, headers=teacher_headers)

    resp = await client.patch(f"/api/v1/users/{uid}", json={"is_active": True}, headers=teacher_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["is_active"] is True


async def test_teacher_cannot_promote_student(client, teacher_headers):
    created = await client.post(
        "/api/v1/users/",
        json={"username": "pupil_promote", "password": "pass1234", "role": "student"},
        headers=teacher_headers,
    )
    assert created.status_code == 201, created.text
    uid = created.json()["id"]

    resp = await client.patch(f"/api/v1/users/{uid}", json={"role": "teacher"}, headers=teacher_headers)
    assert resp.status_code == 403


async def test_teacher_cannot_manage_foreign_student(client, teacher_headers, teacher2_headers):
    """Учитель не может управлять/просматривать учеников, созданных другим учителем."""
    created = await client.post(
        "/api/v1/users/",
        json={"username": "own_pupil", "password": "pass1234", "role": "student"},
        headers=teacher_headers,
    )
    assert created.status_code == 201, created.text
    uid = created.json()["id"]

    # Карточка чужого ученика недоступна
    card = await client.get(f"/api/v1/users/{uid}", headers=teacher2_headers)
    assert card.status_code == 403

    # Деактивировать чужого ученика нельзя
    patch = await client.patch(f"/api/v1/users/{uid}", json={"is_active": False}, headers=teacher2_headers)
    assert patch.status_code == 403

    # Удалить чужого ученика нельзя
    delete = await client.delete(f"/api/v1/users/{uid}", headers=teacher2_headers)
    assert delete.status_code == 403

    # Владелец-создатель по-прежнему управляет своим учеником
    ok = await client.patch(f"/api/v1/users/{uid}", json={"is_active": False}, headers=teacher_headers)
    assert ok.status_code == 200, ok.text


async def test_teacher_cannot_block_other_teacher(client, teacher_headers, teacher2_headers):
    uid = await get_user_id("teacher2")
    resp = await client.patch(f"/api/v1/users/{uid}", json={"is_active": False}, headers=teacher_headers)
    assert resp.status_code == 403


async def test_admin_can_promote_student(client, admin_headers, make_user):
    await make_user("pupil_ok", "pass1234", "student")
    uid = await get_user_id("pupil_ok")

    resp = await client.patch(f"/api/v1/users/{uid}", json={"role": "teacher"}, headers=admin_headers)
    assert resp.status_code == 200, resp.text
    assert [r["name"] for r in resp.json()["roles"]] == ["teacher"]


async def test_admin_can_reset_password(client, admin_headers, make_user):
    await make_user("reset_me", "pass1234", "student")
    uid = await get_user_id("reset_me")

    resp = await client.patch(f"/api/v1/users/{uid}", json={"password": "newpass123"}, headers=admin_headers)
    assert resp.status_code == 200, resp.text

    ok = await client.post("/api/v1/auth/login", data={"username": "reset_me", "password": "newpass123"})
    assert ok.status_code == 200


async def test_cannot_demote_last_admin(client, admin_headers):
    uid = await get_user_id("admin")
    resp = await client.patch(f"/api/v1/users/{uid}", json={"role": "teacher"}, headers=admin_headers)
    assert resp.status_code == 400


async def test_cannot_block_last_admin(client, admin_headers):
    uid = await get_user_id("admin")
    resp = await client.patch(f"/api/v1/users/{uid}", json={"is_active": False}, headers=admin_headers)
    assert resp.status_code == 400


async def test_patch_unknown_user(client, admin_headers):
    import uuid
    resp = await client.patch(f"/api/v1/users/{uuid.uuid4()}", json={"is_active": False}, headers=admin_headers)
    assert resp.status_code == 404


async def test_patch_user_forbidden_for_student(client, student_headers, make_user):
    await make_user("victim", "pass1234", "student")
    uid = await get_user_id("victim")
    resp = await client.patch(f"/api/v1/users/{uid}", json={"is_active": False}, headers=student_headers)
    assert resp.status_code == 403


async def test_delete_user_without_history_hard_deletes(client, admin_headers, make_user):
    await make_user("ghost", "pass1234", "student")
    uid = await get_user_id("ghost")

    resp = await client.delete(f"/api/v1/users/{uid}", headers=admin_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["deleted"] is True

    gone = await client.get(f"/api/v1/users/{uid}", headers=admin_headers)
    assert gone.status_code == 404


async def test_delete_user_with_history_blocks(client, admin_headers, student_headers, enrolled_assignment):
    await _start(client, student_headers, enrolled_assignment["assignment_id"])
    uid = await get_user_id("student")

    resp = await client.delete(f"/api/v1/users/{uid}", headers=admin_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["deleted"] is False

    # Аккаунт заблокирован (вход запрещён), но карточка ещё существует
    login = await client.post("/api/v1/auth/login", data={"username": "student", "password": "studentpass"})
    assert login.status_code == 403
    still = await client.get(f"/api/v1/users/{uid}", headers=admin_headers)
    assert still.status_code == 200


async def test_cannot_delete_self(client, admin_headers):
    uid = await get_user_id("admin")
    resp = await client.delete(f"/api/v1/users/{uid}", headers=admin_headers)
    assert resp.status_code == 400


async def test_teacher_cannot_delete_teacher(client, teacher_headers, teacher2_headers):
    uid = await get_user_id("teacher2")
    resp = await client.delete(f"/api/v1/users/{uid}", headers=teacher_headers)
    assert resp.status_code == 403


# =====================================================================
# DELETE /api/v1/groups/{gid}/students/{sid}
# =====================================================================

async def test_remove_student_from_group(client, teacher_headers, student_headers, enrolled_assignment):
    gid = enrolled_assignment["group_id"]
    sid = await get_user_id("student")

    resp = await client.delete(f"/api/v1/groups/{gid}/students/{sid}", headers=teacher_headers)
    assert resp.status_code == 200, resp.text

    details = await client.get(f"/api/v1/groups/{gid}", headers=teacher_headers)
    assert sid not in [s["id"] for s in details.json()["students"]]


async def test_remove_student_not_in_group(client, teacher_headers, make_user):
    grp = await create_group(client, teacher_headers)
    await make_user("lonely", "pass1234", "student")
    sid = await get_user_id("lonely")

    resp = await client.delete(f"/api/v1/groups/{grp}/students/{sid}", headers=teacher_headers)
    assert resp.status_code == 404


async def test_foreign_teacher_cannot_remove_student(client, teacher2_headers, student_headers, enrolled_assignment):
    gid = enrolled_assignment["group_id"]
    sid = await get_user_id("student")

    resp = await client.delete(f"/api/v1/groups/{gid}/students/{sid}", headers=teacher2_headers)
    assert resp.status_code == 403


# =====================================================================
# PATCH / DELETE /api/v1/assignments/{id}
# =====================================================================

async def test_patch_assignment_deadline(client, teacher_headers, enrolled_assignment):
    aid = enrolled_assignment["assignment_id"]
    resp = await client.patch(
        f"/api/v1/assignments/{aid}", json={"deadline": "2030-01-01T12:00:00"}, headers=teacher_headers
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["deadline"].startswith("2030-01-01T12:00:00")


async def test_patch_assignment_clear_deadline(client, teacher_headers, enrolled_assignment):
    aid = enrolled_assignment["assignment_id"]
    await client.patch(
        f"/api/v1/assignments/{aid}", json={"deadline": "2030-01-01T12:00:00"}, headers=teacher_headers
    )

    resp = await client.patch(f"/api/v1/assignments/{aid}", json={"deadline": None}, headers=teacher_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["deadline"] is None


async def test_patch_assignment_keeps_deadline_when_omitted(client, teacher_headers, enrolled_assignment):
    aid = enrolled_assignment["assignment_id"]
    await client.patch(
        f"/api/v1/assignments/{aid}", json={"deadline": "2030-01-01T12:00:00"}, headers=teacher_headers
    )

    # Пустое тело — время окончания не должно меняться
    resp = await client.patch(f"/api/v1/assignments/{aid}", json={}, headers=teacher_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["deadline"].startswith("2030-01-01T12:00:00")


async def test_foreign_teacher_cannot_patch_assignment(client, teacher2_headers, enrolled_assignment):
    aid = enrolled_assignment["assignment_id"]
    resp = await client.patch(f"/api/v1/assignments/{aid}", json={"deadline": None}, headers=teacher2_headers)
    assert resp.status_code == 403


async def test_delete_assignment(client, teacher_headers, enrolled_assignment):
    aid = enrolled_assignment["assignment_id"]

    resp = await client.delete(f"/api/v1/assignments/{aid}", headers=teacher_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["deleted"] is True

    gone = await client.get(f"/api/v1/assignments/{aid}", headers=teacher_headers)
    assert gone.status_code == 404


async def test_foreign_teacher_cannot_delete_assignment(client, teacher2_headers, enrolled_assignment):
    aid = enrolled_assignment["assignment_id"]
    resp = await client.delete(f"/api/v1/assignments/{aid}", headers=teacher2_headers)
    assert resp.status_code == 403


async def test_delete_assignment_keeps_attempt_history(client, teacher_headers, student_headers, enrolled_assignment):
    started = await _start(client, student_headers, enrolled_assignment["assignment_id"])
    await _submit_correct(client, student_headers, started)
    aid = enrolled_assignment["assignment_id"]

    await client.delete(f"/api/v1/assignments/{aid}", headers=teacher_headers)

    detail = await client.get(f"/api/v1/attempts/{started['attempt_id']}", headers=student_headers)
    assert detail.status_code == 200, detail.text
    assert detail.json()["assignment_id"] is None


# =====================================================================
# GET / DELETE /api/v1/tasks/variants/{id} + PATCH /api/v1/tasks/{id}
# =====================================================================

async def test_variant_preview_includes_keys_and_files(client, admin_headers, seeded_variant):
    vid = seeded_variant["test_template_id"]
    resp = await client.get(f"/api/v1/tasks/variants/{vid}", headers=admin_headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["tasks_count"] == 2
    assert [t["order"] for t in body["tasks"]] == [1, 2]
    assert body["tasks"][0]["key"] == "42"
    assert body["tasks"][0]["files"][0]["name"] == "a.ods"


async def test_variant_preview_not_found(client, admin_headers):
    resp = await client.get("/api/v1/tasks/variants/999999", headers=admin_headers)
    assert resp.status_code == 404


async def test_student_cannot_preview_variant(client, student_headers, seeded_variant):
    vid = seeded_variant["test_template_id"]
    resp = await client.get(f"/api/v1/tasks/variants/{vid}", headers=student_headers)
    assert resp.status_code == 403


async def test_teacher_cannot_delete_foreign_variant(client, teacher_headers, seeded_variant):
    # Вариант импортирован администратором — учитель его удалить не может
    vid = seeded_variant["test_template_id"]
    resp = await client.delete(f"/api/v1/tasks/variants/{vid}", headers=teacher_headers)
    assert resp.status_code == 403


async def test_admin_delete_unused_variant(client, admin_headers, seeded_variant):
    vid = seeded_variant["test_template_id"]
    resp = await client.delete(f"/api/v1/tasks/variants/{vid}", headers=admin_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["deleted_attempts"] == 0

    gone = await client.get(f"/api/v1/tasks/variants/{vid}", headers=admin_headers)
    assert gone.status_code == 404


async def test_delete_variant_with_attempts_requires_force(client, admin_headers, student_headers, enrolled_assignment):
    vid = enrolled_assignment["test_template_id"]
    await _start(client, student_headers, enrolled_assignment["assignment_id"])

    blocked = await client.delete(f"/api/v1/tasks/variants/{vid}", headers=admin_headers)
    assert blocked.status_code == 409, blocked.text

    forced = await client.delete(f"/api/v1/tasks/variants/{vid}?force=true", headers=admin_headers)
    assert forced.status_code == 200, forced.text
    assert forced.json()["deleted_attempts"] == 1


async def test_patch_task_key_and_hidden(client, admin_headers, seeded_variant):
    vid = seeded_variant["test_template_id"]
    preview = await client.get(f"/api/v1/tasks/variants/{vid}", headers=admin_headers)
    task_id = preview.json()["tasks"][0]["task_id"]

    resp = await client.patch(
        f"/api/v1/tasks/{task_id}", json={"key": "99", "is_hidden": True}, headers=admin_headers
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["key"] == "99"
    assert resp.json()["is_hidden"] is True


async def test_student_cannot_patch_task(client, student_headers, admin_headers, seeded_variant):
    vid = seeded_variant["test_template_id"]
    preview = await client.get(f"/api/v1/tasks/variants/{vid}", headers=admin_headers)
    task_id = preview.json()["tasks"][0]["task_id"]

    resp = await client.patch(f"/api/v1/tasks/{task_id}", json={"key": "0"}, headers=student_headers)
    assert resp.status_code == 403


async def test_patch_unknown_task(client, admin_headers):
    import uuid
    resp = await client.patch(f"/api/v1/tasks/{uuid.uuid4()}", json={"key": "1"}, headers=admin_headers)
    assert resp.status_code == 404


# =====================================================================
# GET /api/v1/attempts/ и /api/v1/attempts/{id}
# =====================================================================

async def test_attempt_history_lists_only_own(client, student_headers, teacher_headers, enrolled_assignment):
    await _start(client, student_headers, enrolled_assignment["assignment_id"])

    mine = await client.get("/api/v1/attempts/", headers=student_headers)
    assert mine.status_code == 200, mine.text
    assert len(mine.json()) == 1

    teachers = await client.get("/api/v1/attempts/", headers=teacher_headers)
    assert teachers.status_code == 200
    assert teachers.json() == []


async def test_attempt_detail_available_before_finish(client, student_headers, enrolled_assignment):
    started = await _start(client, student_headers, enrolled_assignment["assignment_id"])
    resp = await client.get(f"/api/v1/attempts/{started['attempt_id']}", headers=student_headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["is_finished"] is False
    assert body["answers_revealed"] is False
    assert all(task["key"] is None for task in body["tasks"])


async def test_attempt_detail_after_submit(client, student_headers, enrolled_assignment):
    started = await _start(client, student_headers, enrolled_assignment["assignment_id"])
    await _submit_correct(client, student_headers, started)

    resp = await client.get(f"/api/v1/attempts/{started['attempt_id']}", headers=student_headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total_tasks"] == 2
    assert body["correct_answers"] == 2
    assert body["tasks"][0]["key"] == "42"
    assert body["tasks"][0]["user_answer"] == "42"
    assert body["tasks"][0]["is_correct"] is True


async def test_teacher_can_view_any_attempt(client, teacher_headers, student_headers, enrolled_assignment):
    started = await _start(client, student_headers, enrolled_assignment["assignment_id"])
    await _submit_correct(client, student_headers, started)

    resp = await client.get(f"/api/v1/attempts/{started['attempt_id']}", headers=teacher_headers)
    assert resp.status_code == 200, resp.text


async def test_foreign_student_cannot_view_attempt(client, student_headers, make_user, auth_headers, enrolled_assignment):
    started = await _start(client, student_headers, enrolled_assignment["assignment_id"])
    await _submit_correct(client, student_headers, started)

    u, p = await make_user("peeper", "peeperpass", "student")
    peeper = await auth_headers(u, p)
    resp = await client.get(f"/api/v1/attempts/{started['attempt_id']}", headers=peeper)
    assert resp.status_code == 403


async def test_attempt_detail_not_found(client, student_headers):
    import uuid
    resp = await client.get(f"/api/v1/attempts/{uuid.uuid4()}", headers=student_headers)
    assert resp.status_code == 404


# =====================================================================
# POST /api/v1/auth/change-password
# =====================================================================

async def test_change_password_success(client, student_headers):
    resp = await client.post(
        "/api/v1/auth/change-password",
        json={"old_password": "studentpass", "new_password": "brandnew1"},
        headers=student_headers,
    )
    assert resp.status_code == 200, resp.text

    old = await client.post("/api/v1/auth/login", data={"username": "student", "password": "studentpass"})
    assert old.status_code == 401

    new = await client.post("/api/v1/auth/login", data={"username": "student", "password": "brandnew1"})
    assert new.status_code == 200


async def test_change_password_wrong_old(client, student_headers):
    resp = await client.post(
        "/api/v1/auth/change-password",
        json={"old_password": "wrongpass", "new_password": "brandnew1"},
        headers=student_headers,
    )
    assert resp.status_code == 400


async def test_change_password_too_short(client, student_headers):
    resp = await client.post(
        "/api/v1/auth/change-password",
        json={"old_password": "studentpass", "new_password": "123"},
        headers=student_headers,
    )
    assert resp.status_code == 422


async def test_change_password_requires_auth(client):
    resp = await client.post(
        "/api/v1/auth/change-password",
        json={"old_password": "x", "new_password": "brandnew1"},
    )
    assert resp.status_code == 401
