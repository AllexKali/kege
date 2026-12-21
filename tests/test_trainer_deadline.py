"""Тесты правил времени для тренажёра: дедлайн не закрывает открытую попытку,
но блокирует старт новой."""

from datetime import datetime, timedelta

from tests.conftest import create_group, get_group_invite_code


async def _enroll(client, teacher_headers, student_headers, group_id):
    code = await get_group_invite_code(client, teacher_headers, group_id)
    resp = await client.post(
        "/api/v1/groups/join", json={"invite_code": code}, headers=student_headers
    )
    assert resp.status_code == 200, resp.text


async def test_trainer_resumes_unfinished_after_deadline(
    client, teacher_headers, student_headers, seeded_variant
):
    grp = await create_group(client, teacher_headers)
    await _enroll(client, teacher_headers, student_headers, grp)
    created = await client.post(
        "/api/v1/assignments/",
        json={
            "test_template_id": seeded_variant["test_template_id"],
            "group_id": grp,
            "mode": "trainer",
        },
        headers=teacher_headers,
    )
    assert created.status_code == 201, created.text
    assignment_id = created.json()["id"]

    started = await client.post(
        "/api/v1/attempts/start",
        json={"assignment_id": assignment_id},
        headers=student_headers,
    )
    assert started.status_code == 201, started.text
    assert started.json()["resumed"] is False

    # Делаем дедлайн прошедшим.
    patched = await client.patch(
        f"/api/v1/assignments/{assignment_id}",
        json={"deadline": (datetime.utcnow() - timedelta(days=1)).isoformat()},
        headers=teacher_headers,
    )
    assert patched.status_code == 200, patched.text

    resumed = await client.post(
        "/api/v1/attempts/start",
        json={"assignment_id": assignment_id},
        headers=student_headers,
    )
    assert resumed.status_code == 201, resumed.text
    assert resumed.json()["resumed"] is True
    assert resumed.json()["attempt_id"] == started.json()["attempt_id"]


async def test_trainer_new_attempt_blocked_after_deadline(
    client, teacher_headers, student_headers, seeded_variant
):
    grp = await create_group(client, teacher_headers)
    await _enroll(client, teacher_headers, student_headers, grp)
    created = await client.post(
        "/api/v1/assignments/",
        json={
            "test_template_id": seeded_variant["test_template_id"],
            "group_id": grp,
            "mode": "trainer",
            "deadline": (datetime.utcnow() - timedelta(days=1)).isoformat(),
        },
        headers=teacher_headers,
    )
    assert created.status_code == 201, created.text
    assignment_id = created.json()["id"]

    started = await client.post(
        "/api/v1/attempts/start",
        json={"assignment_id": assignment_id},
        headers=student_headers,
    )
    assert started.status_code == 400, started.text


async def test_trainer_expired_duration_not_finalized(
    client, teacher_headers, student_headers, seeded_variant
):
    from app.core.database import AsyncSessionLocal
    from app.models.models import TestAttempt
    import uuid

    grp = await create_group(client, teacher_headers)
    await _enroll(client, teacher_headers, student_headers, grp)
    created = await client.post(
        "/api/v1/assignments/",
        json={
            "test_template_id": seeded_variant["test_template_id"],
            "group_id": grp,
            "mode": "trainer",
            "duration_minutes": 1,
        },
        headers=teacher_headers,
    )
    assert created.status_code == 201, created.text
    assignment_id = created.json()["id"]

    started = await client.post(
        "/api/v1/attempts/start",
        json={"assignment_id": assignment_id},
        headers=student_headers,
    )
    assert started.status_code == 201, started.text
    attempt_id = started.json()["attempt_id"]

    started_at = datetime.utcnow() - timedelta(minutes=5)
    async with AsyncSessionLocal() as session:
        attempt = await session.get(TestAttempt, uuid.UUID(attempt_id))
        assert attempt is not None
        attempt.started_at = started_at
        await session.commit()

    history = await client.get("/api/v1/attempts/", headers=student_headers)
    assert history.status_code == 200, history.text
    row = next(item for item in history.json() if item["attempt_id"] == attempt_id)
    assert row["is_finished"] is False
