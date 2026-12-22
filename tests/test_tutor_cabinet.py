"""HTTP-тесты кабинета репетитора (MVP): CRUD, доступ и отсутствие побочных эффектов."""
import uuid

import pytest
from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.models.models import (
    Assignment,
    CalendarLessonRecord,
    TestAttempt,
    group_students,
)
from app.schemas.tutor import DEFAULT_DEDUCTING_STATUSES

from tests.conftest import create_group

PAST = "2020-01-01T00:00:00"


async def _student(client, teacher_headers, name: str) -> str:
    resp = await client.post(
        "/api/v1/users/",
        json={"username": name, "password": "pass12345", "role": "student"},
        headers=teacher_headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def _join(group_id: int, student_id: str) -> None:
    async with AsyncSessionLocal() as session:
        await session.execute(
            group_students.insert().values(group_id=group_id, student_id=uuid.UUID(student_id))
        )
        await session.commit()


async def _package(client, headers, **overrides) -> dict:
    payload = {
        "name": "Абонемент 5",
        "balance_type": "individual",
        "lessons_count": 5,
        "package_price": 5000,
        "validity_type": "unlimited",
    }
    payload.update(overrides)
    resp = await client.post("/api/v1/tutor/packages", json=payload, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _payment(client, headers, **payload) -> dict:
    resp = await client.post("/api/v1/tutor/payments", json=payload, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _lesson(client, headers, **payload) -> dict:
    resp = await client.post("/api/v1/tutor/lessons", json=payload, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


@pytest.mark.asyncio
async def test_settings_defaults_and_update(client, teacher_headers):
    resp = await client.get("/api/v1/tutor/settings", headers=teacher_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json() == {
        "expired_payment_policy": "warning_only",
        "deducting_statuses": DEFAULT_DEDUCTING_STATUSES,
    }

    resp = await client.patch(
        "/api/v1/tutor/settings",
        json={
            "expired_payment_policy": "block_deduction",
            "deducting_statuses": ["проведено", "проведено"],
        },
        headers=teacher_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["expired_payment_policy"] == "block_deduction"
    assert resp.json()["deducting_statuses"] == ["проведено"]

    invalid = await client.patch(
        "/api/v1/tutor/settings",
        json={"expired_payment_policy": "unknown"},
        headers=teacher_headers,
    )
    assert invalid.status_code == 422


@pytest.mark.asyncio
async def test_package_crud_snapshot_and_inactive_restriction(
    client, teacher_headers, make_user
):
    student_id = await _student(client, teacher_headers, "package_student")
    package = await _package(client, teacher_headers, name="Пакет А")

    patched = await client.patch(
        f"/api/v1/tutor/packages/{package['id']}",
        json={"lessons_count": 7, "package_price": 7000},
        headers=teacher_headers,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["lessons_count"] == 7

    inactive = await client.patch(
        f"/api/v1/tutor/packages/{package['id']}",
        json={"is_active": False},
        headers=teacher_headers,
    )
    assert inactive.status_code == 200, inactive.text
    active_list = await client.get(
        "/api/v1/tutor/packages?include_inactive=false", headers=teacher_headers
    )
    assert active_list.status_code == 200, active_list.text
    assert all(item["id"] != package["id"] for item in active_list.json())

    rejected = await client.post(
        "/api/v1/tutor/payments",
        json={"student_id": student_id, "package_id": package["id"], "paid_at": PAST},
        headers=teacher_headers,
    )
    assert rejected.status_code == 400, rejected.text

    # Старые оплаты не зависят от деактивации и удаления пакета.
    activated = await client.patch(
        f"/api/v1/tutor/packages/{package['id']}",
        json={"is_active": True},
        headers=teacher_headers,
    )
    assert activated.status_code == 200, activated.text
    payment = await _payment(
        client, teacher_headers,
        student_id=student_id, package_id=package["id"], paid_at=PAST,
    )
    assert payment["lessons_count"] == 7
    assert payment["package_name"] == "Пакет А"

    await client.patch(
        f"/api/v1/tutor/packages/{package['id']}",
        json={"lessons_count": 99},
        headers=teacher_headers,
    )
    payments = await client.get("/api/v1/tutor/payments", headers=teacher_headers)
    row = next(item for item in payments.json() if item["id"] == payment["id"])
    assert row["lessons_count"] == 7

    deleted = await client.delete(
        f"/api/v1/tutor/packages/{package['id']}", headers=teacher_headers
    )
    assert deleted.status_code == 200, deleted.text
    payments = await client.get("/api/v1/tutor/payments", headers=teacher_headers)
    row = next(item for item in payments.json() if item["id"] == payment["id"])
    assert row["package_id"] is None
    assert row["package_name"] == "Пакет А"
    assert row["lessons_count"] == 7


@pytest.mark.asyncio
async def test_group_lesson_attendance_history_and_target_change(
    client, teacher_headers, make_user
):
    first = await _student(client, teacher_headers, "att_first")
    second = await _student(client, teacher_headers, "att_second")
    newcomer = await _student(client, teacher_headers, "att_newcomer")
    group_id = await create_group(client, teacher_headers, "История посещаемости")
    await _join(group_id, first)
    await _join(group_id, second)

    lesson = await _lesson(
        client, teacher_headers, group_id=group_id, starts_at=PAST, status="проведено"
    )
    attendance = await client.get(
        f"/api/v1/tutor/lessons/{lesson['id']}/attendance", headers=teacher_headers
    )
    assert attendance.status_code == 200, attendance.text
    assert len(attendance.json()) == 2
    assert all(item["attendance"] in ("not_marked", "не отмечен") for item in attendance.json())

    marked = await client.put(
        f"/api/v1/tutor/lessons/{lesson['id']}/attendance",
        json={
            "items": [
                {"student_id": first, "attendance": "был"},
                {"student_id": second, "attendance": "болеет", "comment": "температура"},
            ]
        },
        headers=teacher_headers,
    )
    assert marked.status_code == 200, marked.text
    assert {item["attendance"] for item in marked.json()} == {"present", "sick"}

    # Новый участник группы не добавляется в прошедшее занятие автоматически.
    await _join(group_id, newcomer)
    patched = await client.patch(
        f"/api/v1/tutor/lessons/{lesson['id']}",
        json={"status": "отменено"},
        headers=teacher_headers,
    )
    assert patched.status_code == 200, patched.text
    attendance = await client.get(
        f"/api/v1/tutor/lessons/{lesson['id']}/attendance", headers=teacher_headers
    )
    assert len(attendance.json()) == 2

    # Явная смена цели пересобирает отметки уже по другому составу.
    other_group = await create_group(client, teacher_headers, "Другая группа")
    await _join(other_group, newcomer)
    patched = await client.patch(
        f"/api/v1/tutor/lessons/{lesson['id']}",
        json={"student_id": None, "group_id": other_group},
        headers=teacher_headers,
    )
    assert patched.status_code == 200, patched.text
    attendance = await client.get(
        f"/api/v1/tutor/lessons/{lesson['id']}/attendance", headers=teacher_headers
    )
    assert [item["student_id"] for item in attendance.json()] == [newcomer]

    async with AsyncSessionLocal() as session:
        assert (await session.get(CalendarLessonRecord, uuid.UUID(attendance.json()[0]["id"]))) is not None


@pytest.mark.asyncio
async def test_homework_crud_and_status(client, teacher_headers):
    student_id = await _student(client, teacher_headers, "hw_student")
    created = await client.post(
        "/api/v1/tutor/homework",
        json={
            "student_id": student_id,
            "text": "Решить zadanie 5",
            "url": "https://example.test/hw",
            "due_at": "2035-01-01T10:00:00",
        },
        headers=teacher_headers,
    )
    assert created.status_code == 201, created.text
    homework_id = created.json()["id"]
    assert created.json()["status"] == "задано"

    patched = await client.patch(
        f"/api/v1/tutor/homework/{homework_id}",
        json={"status": "проверено", "comment": "Отлично"},
        headers=teacher_headers,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["status"] == "проверено"

    lesson = await _lesson(
        client, teacher_headers,
        student_id=student_id, starts_at=PAST, status="проведено",
    )
    from_lesson = await client.post(
        "/api/v1/tutor/homework",
        json={"lesson_id": lesson["id"], "text": "Повторить тему"},
        headers=teacher_headers,
    )
    assert from_lesson.status_code == 201, from_lesson.text
    assert from_lesson.json()["student_id"] == student_id
    assert from_lesson.json()["lesson_id"] == lesson["id"]

    # Delta: variant_id/url ?? ??????????????; ?????????????? ?????????? ???????????.
    no_assignment = await client.post(
        "/api/v1/tutor/homework",
        json={
            "student_id": student_id,
            "text": "??????? ??? ????????",
            "assignment_id": 999999,
        },
        headers=teacher_headers,
    )
    assert no_assignment.status_code == 404

    filtered = await client.get(
        f"/api/v1/tutor/homework?student_id={student_id}&status=проверено",
        headers=teacher_headers,
    )
    assert filtered.status_code == 200, filtered.text
    assert [item["id"] for item in filtered.json()] == [homework_id]

    deleted = await client.delete(
        f"/api/v1/tutor/homework/{homework_id}", headers=teacher_headers
    )
    assert deleted.status_code == 200, deleted.text


@pytest.mark.asyncio
async def test_teacher_isolation_admin_access_and_student_denied(
    client, teacher_headers, teacher2_headers, admin_headers, student_headers,
    make_user,
):
    student_id = await _student(client, teacher_headers, "iso_student")
    group_id = await create_group(client, teacher_headers, "Кабинет teacher")
    await _join(group_id, student_id)
    package = await _package(client, teacher_headers, name="Частный пакет")
    payment = await _payment(
        client, teacher_headers, student_id=student_id, lessons_count=2, paid_at=PAST
    )
    lesson = await _lesson(
        client, teacher_headers,
        student_id=student_id, starts_at=PAST, status="проведено",
    )

    other_packages = await client.get("/api/v1/tutor/packages", headers=teacher2_headers)
    assert other_packages.status_code == 200, other_packages.text
    assert other_packages.json() == []

    for path in (
        f"/api/v1/tutor/packages/{package['id']}",
        f"/api/v1/tutor/payments/{payment['id']}",
        f"/api/v1/tutor/lessons/{lesson['id']}",
    ):
        denied = await client.patch(path, json={}, headers=teacher2_headers)
        assert denied.status_code == 404, (path, denied.text)

    forbidden = await client.post(
        "/api/v1/tutor/payments",
        json={"student_id": student_id, "lessons_count": 1, "paid_at": PAST},
        headers=teacher2_headers,
    )
    assert forbidden.status_code == 403, forbidden.text
    forbidden_group = await client.post(
        "/api/v1/tutor/lessons",
        json={"group_id": group_id, "starts_at": PAST, "status": "проведено"},
        headers=teacher2_headers,
    )
    assert forbidden_group.status_code == 403, forbidden_group.text

    admin_list = await client.get("/api/v1/tutor/payments", headers=admin_headers)
    assert admin_list.status_code == 200, admin_list.text
    assert any(item["id"] == payment["id"] for item in admin_list.json())
    admin_balance = await client.get(
        f"/api/v1/tutor/balances/students/{student_id}", headers=admin_headers
    )
    assert admin_balance.status_code == 200, admin_balance.text
    assert admin_balance.json()["remaining"] == 1

    student_denied = await client.get("/api/v1/tutor/settings", headers=student_headers)
    assert student_denied.status_code == 403


@pytest.mark.asyncio
async def test_overviews_contain_balances_and_limited_lists(
    client, teacher_headers, make_user
):
    student_id = await _student(client, teacher_headers, "overview_student")
    group_id = await create_group(client, teacher_headers, "Группа overview")
    await _join(group_id, student_id)
    await _payment(client, teacher_headers, student_id=student_id, lessons_count=3, paid_at=PAST)
    await _payment(client, teacher_headers, group_id=group_id, lessons_count=2, paid_at=PAST)
    await _lesson(
        client, teacher_headers, group_id=group_id, starts_at=PAST, status="проведено"
    )

    student_view = await client.get(
        f"/api/v1/tutor/students/{student_id}/overview", headers=teacher_headers
    )
    assert student_view.status_code == 200, student_view.text
    body = student_view.json()
    assert body["balance"]["remaining"] == 3
    assert len(body["payments"]) == 1
    assert body["payments"][0]["balance_remaining"] == 3

    group_view = await client.get(
        f"/api/v1/tutor/groups/{group_id}/overview", headers=teacher_headers
    )
    assert group_view.status_code == 200, group_view.text
    group_body = group_view.json()
    assert group_body["balance"]["remaining"] == 1
    assert [member["id"] for member in group_body["members"]] == [student_id]
    assert len(group_body["lessons"]) == 1


@pytest.mark.asyncio
async def test_tutor_cabinet_does_not_touch_assignments_attempts_or_analytics(
    client, teacher_headers, make_user
):
    student_id = await _student(client, teacher_headers, "no_side_effects")
    group_id = await create_group(client, teacher_headers, "Группа без сайд-эффектов")
    await _join(group_id, student_id)

    async with AsyncSessionLocal() as session:
        assignments_before = len((await session.execute(select(Assignment.id))).all())
        attempts_before = len((await session.execute(select(TestAttempt.id))).all())

    package = await _package(
        client, teacher_headers, name="Изолированный пакет", balance_type="group"
    )
    payment = await _payment(
        client, teacher_headers, group_id=group_id, package_id=package["id"], paid_at=PAST
    )
    await _lesson(client, teacher_headers, group_id=group_id, starts_at=PAST, status="проведено")
    homework = await client.post(
        "/api/v1/tutor/homework",
        json={"student_id": student_id, "text": "ДЗ вне аналитики"},
        headers=teacher_headers,
    )
    assert homework.status_code == 201, homework.text
    assert payment["package_name"] == "Изолированный пакет"

    async with AsyncSessionLocal() as session:
        assert len((await session.execute(select(Assignment.id))).all()) == assignments_before
        assert len((await session.execute(select(TestAttempt.id))).all()) == attempts_before
