"""Тесты «комфортных» возможностей учителя и ученика:
- генерация пароля при создании пользователя;
- массовое создание учеников;
- получение списка логинов+паролей учеников (пока не сменили пароль);
- статистика ученика по себе;
- переименование и удаление группы.
"""
from tests.conftest import get_user_id, create_group


# =====================================================================
# Генерация пароля
# =====================================================================

async def test_create_user_with_generated_password(client, teacher_headers):
    resp = await client.post(
        "/api/v1/users/",
        json={
            "username": "gen_user",
            "generate_password": True,
            "password_policy": {"length": 12, "digits": True, "lowercase": True, "uppercase": True},
        },
        headers=teacher_headers,
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["username"] == "gen_user"
    assert body["password"] and len(body["password"]) == 12

    login = await client.post("/api/v1/auth/login", data={"username": "gen_user", "password": body["password"]})
    assert login.status_code == 200


async def test_create_user_without_password_fails(client, teacher_headers):
    resp = await client.post(
        "/api/v1/users/",
        json={"username": "nopass_user"},
        headers=teacher_headers,
    )
    assert resp.status_code == 400


async def test_create_user_default_policy_digits_only(client, teacher_headers):
    resp = await client.post(
        "/api/v1/users/",
        json={
            "username": "digits_only",
            "generate_password": True,
            "password_policy": {"length": 8, "digits": True, "lowercase": False, "uppercase": False},
        },
        headers=teacher_headers,
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["password"].isdigit()


# =====================================================================
# Массовое создание учеников
# =====================================================================

async def test_bulk_create_students(client, teacher_headers):
    resp = await client.post(
        "/api/v1/users/bulk",
        json={
            "students": [{"username": "bulk_1"}, {"username": "bulk_2", "password": "manual12"}],
            "generate_password": True,
            "password_policy": {"length": 9},
        },
        headers=teacher_headers,
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["created_count"] == 2
    by_name = {i["username"]: i for i in body["items"]}
    assert len(by_name["bulk_1"]["password"]) == 9
    assert by_name["bulk_2"]["password"] == "manual12"
    assert all(i["role"] == "student" for i in body["items"])

    for name in ("bulk_1", "bulk_2"):
        login = await client.post(
            "/api/v1/auth/login", data={"username": name, "password": by_name[name]["password"]}
        )
        assert login.status_code == 200


async def test_bulk_create_duplicate_in_request(client, teacher_headers):
    resp = await client.post(
        "/api/v1/users/bulk",
        json={"students": [{"username": "dup_bulk"}, {"username": "dup_bulk"}]},
        headers=teacher_headers,
    )
    assert resp.status_code == 400


async def test_bulk_create_taken_username(client, teacher_headers, make_user):
    await make_user("taken_one", "pass1234", "student")
    resp = await client.post(
        "/api/v1/users/bulk",
        json={"students": [{"username": "fresh_bulk"}, {"username": "taken_one"}]},
        headers=teacher_headers,
    )
    assert resp.status_code == 400
    assert "taken_one" in resp.json()["detail"]

    # Никто не должен создаться (атомарность)
    gone = await client.get("/api/v1/users/?search=fresh_bulk", headers=teacher_headers)
    assert gone.json()["total"] == 0


async def test_bulk_create_teacher_forbidden_for_role(client, teacher_headers):
    resp = await client.post(
        "/api/v1/users/bulk",
        json={"students": [{"username": "teacher_bulk"}], "role": "teacher"},
        headers=teacher_headers,
    )
    assert resp.status_code == 403


async def test_bulk_create_admin_can_create_teachers(client, admin_headers):
    resp = await client.post(
        "/api/v1/users/bulk",
        json={"students": [{"username": "t_bulk"}], "role": "teacher"},
        headers=admin_headers,
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["items"][0]["role"] == "teacher"


# =====================================================================
# Получение логинов и паролей учеников
# =====================================================================

async def _add_student_to_group(client, teacher_headers, group_id, username):
    resp = await client.post(
        f"/api/v1/groups/{group_id}/students", json={"username": username}, headers=teacher_headers
    )
    assert resp.status_code == 200, resp.text


async def test_credentials_list_has_no_plaintext_password(client, teacher_headers):
    created = await client.post(
        "/api/v1/users/",
        json={"username": "cred_pupil", "password": "credpass1"},
        headers=teacher_headers,
    )
    assert created.status_code == 201, created.text
    # Пароль выдаётся ровно один раз — в ответе на создание
    assert created.json()["password"] == "credpass1"

    grp = await create_group(client, teacher_headers)
    await _add_student_to_group(client, teacher_headers, grp, "cred_pupil")

    resp = await client.get("/api/v1/users/credentials", params={"group_id": grp}, headers=teacher_headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total"] == 1
    item = body["items"][0]
    assert item["username"] == "cred_pupil"
    # В базе пароль не хранится — в списке его нет
    assert "initial_password" not in item
    assert "password" not in item
    assert item["must_change_password"] is True


async def test_credentials_flag_cleared_after_student_changes_password(client, teacher_headers, auth_headers):
    await client.post(
        "/api/v1/users/",
        json={"username": "selfchange", "password": "startpass1"},
        headers=teacher_headers,
    )
    grp = await create_group(client, teacher_headers)
    await _add_student_to_group(client, teacher_headers, grp, "selfchange")

    student_headers = await auth_headers("selfchange", "startpass1")
    r = await client.post(
        "/api/v1/auth/change-password",
        json={"old_password": "startpass1", "new_password": "myownpass1"},
        headers=student_headers,
    )
    assert r.status_code == 200, r.text

    resp = await client.get("/api/v1/users/credentials", params={"group_id": grp}, headers=teacher_headers)
    assert resp.status_code == 200
    assert resp.json()["items"][0]["must_change_password"] is False


async def test_credentials_after_teacher_reset(client, teacher_headers):
    await client.post(
        "/api/v1/users/",
        json={"username": "reset_pupil", "password": "firstpass1"},
        headers=teacher_headers,
    )
    grp = await create_group(client, teacher_headers)
    await _add_student_to_group(client, teacher_headers, grp, "reset_pupil")
    uid = await get_user_id("reset_pupil")

    # Учитель сбрасывает пароль ученику — новый пароль нигде не хранится,
    # но снова помечен как выданный учителем.
    r = await client.patch(f"/api/v1/users/{uid}", json={"password": "secondpass1"}, headers=teacher_headers)
    assert r.status_code == 200, r.text

    resp = await client.get("/api/v1/users/credentials", params={"group_id": grp}, headers=teacher_headers)
    assert resp.json()["items"][0]["must_change_password"] is True

    # Ученик входит новым паролем
    login = await client.post(
        "/api/v1/auth/login", data={"username": "reset_pupil", "password": "secondpass1"}
    )
    assert login.status_code == 200


async def test_credentials_foreign_group_forbidden(client, teacher_headers, teacher2_headers):
    grp = await create_group(client, teacher_headers)
    resp = await client.get(
        "/api/v1/users/credentials", params={"group_id": grp}, headers=teacher2_headers
    )
    assert resp.status_code == 403


async def test_credentials_forbidden_for_student(client, student_headers):
    resp = await client.get("/api/v1/users/credentials", headers=student_headers)
    assert resp.status_code == 403


async def test_credentials_only_own_students(client, teacher_headers, teacher2_headers):
    """Учитель видит логины/пароли только созданных им учеников."""
    await client.post(
        "/api/v1/users/",
        json={"username": "mine_cred", "password": "minepass1"},
        headers=teacher_headers,
    )
    await client.post(
        "/api/v1/users/",
        json={"username": "other_cred", "password": "otherpass1"},
        headers=teacher2_headers,
    )

    resp = await client.get("/api/v1/users/credentials", headers=teacher_headers)
    assert resp.status_code == 200, resp.text
    assert {i["username"] for i in resp.json()["items"]} == {"mine_cred"}


# =====================================================================
# Ученик видит свою статистику
# =====================================================================

async def test_student_can_view_own_analytics(client, student_headers):
    uid = await get_user_id("student")
    resp = await client.get(f"/api/v1/analytics/students/{uid}", headers=student_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["username"] == "student"


async def test_student_cannot_view_other_analytics(client, student_headers, make_user):
    await make_user("other_pupil", "pass1234", "student")
    other = await get_user_id("other_pupil")
    resp = await client.get(f"/api/v1/analytics/students/{other}", headers=student_headers)
    assert resp.status_code == 403


async def test_teacher_analytics_scoped_to_own_students(client, teacher_headers, make_user):
    """Учитель видит аналитику созданного им ученика, но не чужого."""
    created = await client.post(
        "/api/v1/users/",
        json={"username": "watched", "password": "pass1234", "role": "student"},
        headers=teacher_headers,
    )
    assert created.status_code == 201, created.text
    own_id = created.json()["id"]
    own = await client.get(f"/api/v1/analytics/students/{own_id}", headers=teacher_headers)
    assert own.status_code == 200, own.text
    assert own.json()["username"] == "watched"

    await make_user("foreign", "pass1234", "student")
    foreign_id = await get_user_id("foreign")
    foreign = await client.get(f"/api/v1/analytics/students/{foreign_id}", headers=teacher_headers)
    assert foreign.status_code == 403


# =====================================================================
# Переименование и удаление группы
# =====================================================================

async def test_rename_group(client, teacher_headers):
    grp = await create_group(client, teacher_headers, name="Старое имя")
    resp = await client.patch(f"/api/v1/groups/{grp}", json={"name": "Новое имя"}, headers=teacher_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["name"] == "Новое имя"

    details = await client.get(f"/api/v1/groups/{grp}", headers=teacher_headers)
    assert details.json()["name"] == "Новое имя"


async def test_foreign_teacher_cannot_rename_group(client, teacher_headers, teacher2_headers):
    grp = await create_group(client, teacher_headers)
    resp = await client.patch(f"/api/v1/groups/{grp}", json={"name": "Хак"}, headers=teacher2_headers)
    assert resp.status_code == 403


async def test_delete_group(client, teacher_headers):
    grp = await create_group(client, teacher_headers)
    resp = await client.delete(f"/api/v1/groups/{grp}", headers=teacher_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["deleted"] is True

    gone = await client.get(f"/api/v1/groups/{grp}", headers=teacher_headers)
    assert gone.status_code == 404


async def test_foreign_teacher_cannot_delete_group(client, teacher_headers, teacher2_headers):
    grp = await create_group(client, teacher_headers)
    resp = await client.delete(f"/api/v1/groups/{grp}", headers=teacher2_headers)
    assert resp.status_code == 403


async def test_delete_group_keeps_attempt_history(client, teacher_headers, student_headers, enrolled_assignment):
    # Ученик сдаёт попытку, затем учитель удаляет группу
    from tests.test_management import _start, _submit_correct

    started = await _start(client, student_headers, enrolled_assignment["assignment_id"])
    await _submit_correct(client, student_headers, started)

    grp = enrolled_assignment["group_id"]
    resp = await client.delete(f"/api/v1/groups/{grp}", headers=teacher_headers)
    assert resp.status_code == 200, resp.text

    detail = await client.get(f"/api/v1/attempts/{started['attempt_id']}", headers=student_headers)
    assert detail.status_code == 200, detail.text
    assert detail.json()["assignment_id"] is None
