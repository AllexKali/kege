"""Тесты кабинета репетитора: источники и профиль ученика."""
from tests.conftest import create_group


async def _create_student(client, headers, username: str) -> str:
    resp = await client.post(
        "/api/v1/users/",
        json={"username": username, "password": "pass1234", "role": "student"},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def test_student_profile_defaults_to_regular(client, teacher_headers):
    student_id = await _create_student(client, teacher_headers, "profile_pupil")

    resp = await client.get(f"/api/v1/users/{student_id}/profile", headers=teacher_headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["username"] == "profile_pupil"
    assert body["category"] == "regular"
    assert body["source"] is None
    assert body["payment_type"] is None


async def test_teacher_saves_private_student_profile(client, teacher_headers):
    student_id = await _create_student(client, teacher_headers, "private_pupil")
    group_id = await create_group(client, teacher_headers, "Частники")

    source = await client.post(
        "/api/v1/student-sources",
        json={"name": "Школа №5", "note": "11А"},
        headers=teacher_headers,
    )
    assert source.status_code == 201, source.text
    source_id = source.json()["id"]

    resp = await client.put(
        f"/api/v1/users/{student_id}/profile",
        json={
            "source_id": source_id,
            "source_note": "класс 11А",
            "category": "private",
            "private_basis": "Подготовка к ЕГЭ по информатике",
            "payment_type": "private_group",
            "private_group_id": group_id,
            "payment_note": "8 занятий / 12 000 ₽",
        },
        headers=teacher_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["category"] == "private"
    assert body["source"]["name"] == "Школа №5"
    assert body["source_note"] == "класс 11А"
    assert body["private_basis"] == "Подготовка к ЕГЭ по информатике"
    assert body["payment_type"] == "private_group"
    assert body["private_group_id"] == group_id
    assert body["private_group_name"] == "Частники"

    # Профиль попадает в список учеников — для бейджей в таблице.
    listed = await client.get("/api/v1/users/credentials", headers=teacher_headers)
    assert listed.status_code == 200, listed.text
    item = next(i for i in listed.json()["items"] if i["id"] == student_id)
    assert item["category"] == "private"
    assert item["payment_type"] == "private_group"
    assert item["source_name"] == "Школа №5"
    assert item["private_group_id"] == group_id


async def test_switching_to_regular_clears_private_terms(client, teacher_headers):
    student_id = await _create_student(client, teacher_headers, "back_to_regular")
    await client.put(
        f"/api/v1/users/{student_id}/profile",
        json={
            "category": "private",
            "private_basis": "Разовые консультации",
            "payment_type": "per_lesson",
            "payment_note": "2000 ₽",
        },
        headers=teacher_headers,
    )

    resp = await client.put(
        f"/api/v1/users/{student_id}/profile",
        json={"category": "regular"},
        headers=teacher_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["category"] == "regular"
    assert body["private_basis"] is None
    assert body["payment_type"] is None
    assert body["payment_note"] is None


async def test_private_student_requires_payment_type(client, teacher_headers):
    student_id = await _create_student(client, teacher_headers, "no_payment")

    resp = await client.put(
        f"/api/v1/users/{student_id}/profile",
        json={"category": "private"},
        headers=teacher_headers,
    )
    assert resp.status_code == 400


async def test_private_group_payment_requires_group(client, teacher_headers):
    student_id = await _create_student(client, teacher_headers, "no_group")

    resp = await client.put(
        f"/api/v1/users/{student_id}/profile",
        json={"category": "private", "payment_type": "private_group"},
        headers=teacher_headers,
    )
    assert resp.status_code == 400


async def test_teacher_cannot_use_foreign_group(client, teacher_headers, teacher2_headers):
    student_id = await _create_student(client, teacher_headers, "foreign_group_pupil")
    foreign_group_id = await create_group(client, teacher2_headers, "Чужие частники")

    resp = await client.put(
        f"/api/v1/users/{student_id}/profile",
        json={
            "category": "private",
            "payment_type": "private_group",
            "private_group_id": foreign_group_id,
        },
        headers=teacher_headers,
    )
    assert resp.status_code == 403


async def test_teacher_cannot_edit_foreign_student_profile(
    client, teacher_headers, teacher2_headers
):
    student_id = await _create_student(client, teacher_headers, "only_mine")

    resp = await client.get(f"/api/v1/users/{student_id}/profile", headers=teacher2_headers)
    assert resp.status_code == 403

    update = await client.put(
        f"/api/v1/users/{student_id}/profile",
        json={"category": "regular"},
        headers=teacher2_headers,
    )
    assert update.status_code == 403


async def test_student_cannot_access_profiles(client, teacher_headers, student_headers):
    student_id = await _create_student(client, teacher_headers, "self_profile")

    resp = await client.get(f"/api/v1/users/{student_id}/profile", headers=student_headers)
    assert resp.status_code == 403


async def test_teacher_sources_are_private(client, teacher_headers, teacher2_headers):
    created = await client.post(
        "/api/v1/student-sources",
        json={"name": "Мой Instagram"},
        headers=teacher_headers,
    )
    assert created.status_code == 201, created.text

    mine = await client.get("/api/v1/student-sources", headers=teacher_headers)
    assert mine.status_code == 200
    assert [s["name"] for s in mine.json()] == ["Мой Instagram"]

    other = await client.get("/api/v1/student-sources", headers=teacher2_headers)
    assert other.status_code == 200
    assert other.json() == []


async def test_admin_source_is_visible_to_teachers(client, admin_headers, teacher_headers):
    created = await client.post(
        "/api/v1/student-sources",
        json={"name": "Общая школа"},
        headers=admin_headers,
    )
    assert created.status_code == 201, created.text
    assert created.json()["created_by_id"] is None

    resp = await client.get("/api/v1/student-sources", headers=teacher_headers)
    assert resp.status_code == 200
    assert [s["name"] for s in resp.json()] == ["Общая школа"]


async def test_duplicate_source_name_rejected(client, teacher_headers):
    payload = {"name": "Рекомендация"}
    first = await client.post("/api/v1/student-sources", json=payload, headers=teacher_headers)
    assert first.status_code == 201, first.text

    second = await client.post("/api/v1/student-sources", json=payload, headers=teacher_headers)
    assert second.status_code == 400
