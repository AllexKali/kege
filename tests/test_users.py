"""Тесты эндпоинтов пользователей: /api/v1/users/*"""


async def test_create_user_by_admin(client, admin_headers):
    resp = await client.post(
        "/api/v1/users/",
        json={"username": "teacher_x", "password": "secret123", "role": "teacher"},
        headers=admin_headers,
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["username"] == "teacher_x"
    assert [r["name"] for r in body["roles"]] == ["teacher"]
    assert "password_hash" not in body


async def test_create_student_by_teacher(client, teacher_headers):
    resp = await client.post(
        "/api/v1/users/",
        json={"username": "pupil", "password": "secret123", "role": "student"},
        headers=teacher_headers,
    )
    assert resp.status_code == 201
    assert resp.json()["roles"][0]["name"] == "student"


async def test_create_user_forbidden_for_student(client, student_headers):
    resp = await client.post(
        "/api/v1/users/",
        json={"username": "hacker", "password": "secret123", "role": "admin"},
        headers=student_headers,
    )
    assert resp.status_code == 403


async def test_create_user_duplicate_username(client, admin_headers):
    payload = {"username": "dup", "password": "secret123", "role": "student"}
    first = await client.post("/api/v1/users/", json=payload, headers=admin_headers)
    assert first.status_code == 201

    second = await client.post("/api/v1/users/", json=payload, headers=admin_headers)
    assert second.status_code == 400


async def test_create_user_unknown_role(client, admin_headers):
    resp = await client.post(
        "/api/v1/users/",
        json={"username": "user_x", "password": "secret123", "role": "superuser"},
        headers=admin_headers,
    )
    assert resp.status_code == 400


async def test_new_user_can_login(client, admin_headers):
    await client.post(
        "/api/v1/users/",
        json={"username": "fresh", "password": "secret123", "role": "student"},
        headers=admin_headers,
    )
    resp = await client.post("/api/v1/auth/login", data={"username": "fresh", "password": "secret123"})
    assert resp.status_code == 200


async def test_list_users(client, admin_headers, make_user):
    await make_user("teacher_one", "pass1234", "teacher")
    await make_user("pupil_one", "pass1234", "student")

    resp = await client.get("/api/v1/users/", headers=admin_headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    # admin + teacher + student
    assert body["total"] == 3
    usernames = {u["username"] for u in body["items"]}
    assert usernames == {"admin", "teacher_one", "pupil_one"}
    # Нет утечки хеша пароля
    assert all("password_hash" not in u for u in body["items"])


async def test_list_users_filter_by_role(client, admin_headers, make_user):
    await make_user("teacher_one", "pass1234", "teacher")
    await make_user("pupil_one", "pass1234", "student")
    await make_user("pupil_two", "pass1234", "student")

    resp = await client.get("/api/v1/users/?role=student", headers=admin_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 2
    assert {u["username"] for u in body["items"]} == {"pupil_one", "pupil_two"}


async def test_list_users_search_and_pagination(client, admin_headers, make_user):
    for name in ("anna", "anna2", "boris"):
        await make_user(name, "pass1234", "student")

    resp = await client.get("/api/v1/users/?search=anna", headers=admin_headers)
    assert resp.status_code == 200
    assert {u["username"] for u in resp.json()["items"]} == {"anna", "anna2"}

    paged = await client.get("/api/v1/users/?limit=1&offset=0", headers=admin_headers)
    assert paged.status_code == 200
    assert len(paged.json()["items"]) == 1
    assert paged.json()["total"] == 4  # admin + 3


async def test_list_users_forbidden_for_student(client, student_headers):
    resp = await client.get("/api/v1/users/", headers=student_headers)
    assert resp.status_code == 403


async def test_teacher_sees_only_own_students(client, teacher_headers, teacher2_headers):
    """Учитель видит в списке только созданных им пользователей."""
    mine = await client.post(
        "/api/v1/users/",
        json={"username": "mine_1", "password": "pass1234", "role": "student"},
        headers=teacher_headers,
    )
    assert mine.status_code == 201, mine.text
    other = await client.post(
        "/api/v1/users/",
        json={"username": "other_1", "password": "pass1234", "role": "student"},
        headers=teacher2_headers,
    )
    assert other.status_code == 201, other.text

    resp = await client.get("/api/v1/users/", headers=teacher_headers)
    assert resp.status_code == 200, resp.text
    assert {u["username"] for u in resp.json()["items"]} == {"mine_1"}


async def test_get_user_by_id(client, admin_headers, make_user):
    from tests.conftest import get_user_id

    await make_user("pupil_one", "pass1234", "student")
    uid = await get_user_id("pupil_one")

    resp = await client.get(f"/api/v1/users/{uid}", headers=admin_headers)
    assert resp.status_code == 200
    assert resp.json()["username"] == "pupil_one"


async def test_get_user_not_found(client, admin_headers):
    import uuid

    resp = await client.get(f"/api/v1/users/{uuid.uuid4()}", headers=admin_headers)
    assert resp.status_code == 404


# ------------------------------------------------- политика регистрации ролей


async def test_teacher_cannot_create_teacher(client, teacher_headers):
    """Учитель не может регистрировать других учителей — только супер-админ."""
    resp = await client.post(
        "/api/v1/users/",
        json={"username": "teacher_y", "password": "secret123", "role": "teacher"},
        headers=teacher_headers,
    )
    assert resp.status_code == 403


async def test_teacher_cannot_create_admin(client, teacher_headers):
    """Учитель не может создать администратора (эскалация прав запрещена)."""
    resp = await client.post(
        "/api/v1/users/",
        json={"username": "fake_admin", "password": "secret123", "role": "admin"},
        headers=teacher_headers,
    )
    assert resp.status_code == 403


async def test_teacher_create_student_default_role(client, teacher_headers):
    """Если роль не указана — создаётся ученик, и это разрешено учителю."""
    resp = await client.post(
        "/api/v1/users/",
        json={"username": "pupil_default", "password": "secret123"},
        headers=teacher_headers,
    )
    assert resp.status_code == 201
    assert resp.json()["roles"][0]["name"] == "student"


async def test_admin_can_create_admin(client, admin_headers):
    """Супер-админ может создавать любые роли."""
    resp = await client.post(
        "/api/v1/users/",
        json={"username": "admin2", "password": "secret123", "role": "admin"},
        headers=admin_headers,
    )
    assert resp.status_code == 201
    assert resp.json()["roles"][0]["name"] == "admin"


async def test_no_public_registration_endpoint(client):
    """Самостоятельной регистрации быть не должно."""
    for path in ("/api/v1/auth/register", "/api/v1/auth/signup", "/api/v1/auth/signup/"):
        resp = await client.post(
            path,
            json={"username": "self", "password": "secret123", "role": "student"},
        )
        assert resp.status_code == 404, f"{path} unexpectedly exists: {resp.status_code}"