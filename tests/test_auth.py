"""Тесты эндпоинтов аутентификации: /api/v1/auth/*"""


async def test_login_success(client, make_user):
    await make_user("student", "studentpass", "student")
    resp = await client.post(
        "/api/v1/auth/login", data={"username": "student", "password": "studentpass"}
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["token_type"] == "bearer"
    assert len(body["access_token"]) > 20


async def test_login_wrong_password(client, make_user):
    await make_user("student", "studentpass", "student")
    resp = await client.post(
        "/api/v1/auth/login", data={"username": "student", "password": "wrong"}
    )
    assert resp.status_code == 401


async def test_login_unknown_user(client):
    resp = await client.post(
        "/api/v1/auth/login", data={"username": "nobody", "password": "whatever"}
    )
    assert resp.status_code == 401


async def test_me_without_token(client):
    resp = await client.get("/api/v1/auth/me")
    assert resp.status_code == 401


async def test_me_with_invalid_token(client):
    resp = await client.get("/api/v1/auth/me", headers={"Authorization": "Bearer bad.token.here"})
    assert resp.status_code == 401


async def test_me_with_token(client, student_headers):
    resp = await client.get("/api/v1/auth/me", headers=student_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["username"] == "student"
    role_names = [r["name"] for r in body["roles"]]
    assert "student" in role_names
    # Не должно быть password_hash в ответе
    assert "password_hash" not in body