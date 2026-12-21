"""Динамический расчёт балансов кабинета репетитора (MVP).

Тесты используют те же HTTP-эндпоинты, что и frontend: баланс не хранится,
поэтому после каждой правки оплаты/занятия проверяется актуальный ответ.
"""
import uuid
from datetime import datetime

import pytest

from app.core.database import AsyncSessionLocal
from app.models.models import group_students
from app.services.tutor_balance import get_student_balance
from tests.conftest import create_group, get_user_id

PAST = "2020-01-01T00:00:00"
FUTURE = "2035-01-01T00:00:00"


async def _student(client, teacher_headers, name: str) -> str:
    resp = await client.post(
        "/api/v1/users/",
        json={"username": name, "password": "pass12345", "role": "student"},
        headers=teacher_headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def _join_group(group_id: int, student_id: str) -> None:
    async with AsyncSessionLocal() as session:
        await session.execute(
            group_students.insert().values(group_id=group_id, student_id=uuid.UUID(student_id))
        )
        await session.commit()


async def _payment(client, headers, **payload) -> dict:
    resp = await client.post("/api/v1/tutor/payments", json=payload, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _lesson(client, headers, **payload) -> dict:
    resp = await client.post("/api/v1/tutor/lessons", json=payload, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _student_balance(client, headers, student_id: str) -> dict:
    resp = await client.get(f"/api/v1/tutor/balances/students/{student_id}", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _group_balance(client, headers, group_id: int) -> dict:
    resp = await client.get(f"/api/v1/tutor/balances/groups/{group_id}", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


@pytest.mark.asyncio
async def test_multiple_payments_sum_and_balances_are_independent(
    client, teacher_headers, make_user
):
    student_id = await _student(client, teacher_headers, "balance_student")
    other_id = await _student(client, teacher_headers, "balance_other")
    group_id = await create_group(client, teacher_headers, "Группа для баланса")
    await _join_group(group_id, other_id)

    await _payment(client, teacher_headers, student_id=student_id, lessons_count=3, paid_at=PAST)
    await _payment(client, teacher_headers, student_id=student_id, lessons_count=2, paid_at=PAST)
    await _payment(client, teacher_headers, group_id=group_id, lessons_count=4, paid_at=PAST)

    await _lesson(
        client, teacher_headers,
        student_id=student_id, starts_at=PAST, status="проведено",
    )
    await _lesson(
        client, teacher_headers,
        group_id=group_id, starts_at=PAST, status="проведено",
    )

    student = await _student_balance(client, teacher_headers, student_id)
    group = await _group_balance(client, teacher_headers, group_id)
    assert (student["paid"], student["deducted"], student["remaining"]) == (5, 1, 4)
    assert (group["paid"], group["deducted"], group["remaining"]) == (4, 1, 3)

    overview = await client.get(
        f"/api/v1/tutor/students/{student_id}/overview", headers=teacher_headers
    )
    assert overview.status_code == 200, overview.text
    assert overview.json()["balance"]["remaining"] == 4
    # Групповые оплаты и занятия не попадают в индивидуальную карточку.
    assert all(item["student_id"] == student_id for item in overview.json()["payments"])


@pytest.mark.asyncio
async def test_negative_balance_allowed_and_non_tutoring_never_deducts(
    client, teacher_headers, make_user
):
    student_id = await _student(client, teacher_headers, "debt_student")
    await _payment(client, teacher_headers, student_id=student_id, lessons_count=1, paid_at=PAST)

    for status in ("проведено", "неявка_поздняя_отмена"):
        await _lesson(
            client, teacher_headers,
            student_id=student_id, starts_at=PAST, status=status,
        )
    await _lesson(
        client, teacher_headers,
        student_id=student_id, starts_at=PAST,
        status="проведено", lesson_type="нерепетиторское",
    )

    balance = await _student_balance(client, teacher_headers, student_id)
    assert balance["deducted"] == 2
    assert balance["remaining"] == -1
    assert balance["debt"] == 1


@pytest.mark.asyncio
async def test_backdated_lesson_status_date_and_target_recalculate(
    client, teacher_headers, make_user
):
    first = await _student(client, teacher_headers, "backdate_first")
    second = await _student(client, teacher_headers, "backdate_second")
    await _payment(client, teacher_headers, student_id=first, lessons_count=2, paid_at=PAST)

    lesson = await _lesson(
        client, teacher_headers,
        student_id=first, starts_at="2026-06-01T10:00:00", status="запланировано",
    )
    assert (await _student_balance(client, teacher_headers, first))["deducted"] == 0

    patch = await client.patch(
        f"/api/v1/tutor/lessons/{lesson['id']}",
        json={"status": "проведено", "starts_at": "2026-05-01T10:00:00"},
        headers=teacher_headers,
    )
    assert patch.status_code == 200, patch.text
    assert (await _student_balance(client, teacher_headers, first))["deducted"] == 1

    patch = await client.patch(
        f"/api/v1/tutor/lessons/{lesson['id']}",
        json={"student_id": second, "group_id": None},
        headers=teacher_headers,
    )
    assert patch.status_code == 200, patch.text
    assert (await _student_balance(client, teacher_headers, first))["deducted"] == 0
    second_balance = await _student_balance(client, teacher_headers, second)
    assert second_balance["deducted"] == 1
    assert second_balance["remaining"] == -1


@pytest.mark.asyncio
async def test_custom_deducting_statuses(client, teacher_headers):
    student_id = await _student(client, teacher_headers, "statuses_student")
    await _payment(client, teacher_headers, student_id=student_id, lessons_count=3, paid_at=PAST)
    await _lesson(client, teacher_headers, student_id=student_id, starts_at=PAST, status="проведено")
    await _lesson(
        client, teacher_headers,
        student_id=student_id, starts_at=PAST, status="неявка_поздняя_отмена",
    )

    changed = await client.patch(
        "/api/v1/tutor/settings",
        json={"deducting_statuses": ["проведено"]},
        headers=teacher_headers,
    )
    assert changed.status_code == 200, changed.text
    assert (await _student_balance(client, teacher_headers, student_id))["deducted"] == 1

    changed = await client.patch(
        "/api/v1/tutor/settings", json={"deducting_statuses": []}, headers=teacher_headers
    )
    assert changed.status_code == 200, changed.text
    assert (await _student_balance(client, teacher_headers, student_id))["deducted"] == 0


@pytest.mark.asyncio
async def test_expired_payment_policies(client, teacher_headers):
    student_id = await _student(client, teacher_headers, "expiry_student")
    await _payment(
        client, teacher_headers,
        student_id=student_id, lessons_count=2, paid_at=PAST, valid_until=FUTURE,
    )
    await _payment(
        client, teacher_headers,
        student_id=student_id, lessons_count=3, paid_at=PAST, valid_until=PAST,
    )
    for _ in range(4):
        await _lesson(
            client, teacher_headers,
            student_id=student_id, starts_at=PAST, status="проведено",
        )

    warning = await _student_balance(client, teacher_headers, student_id)
    assert (warning["paid"], warning["effective_paid"], warning["deducted"]) == (5, 5, 4)
    assert warning["remaining"] == 1
    assert warning["expired_paid"] == 3

    resp = await client.patch(
        "/api/v1/tutor/settings",
        json={"expired_payment_policy": "block_deduction"},
        headers=teacher_headers,
    )
    assert resp.status_code == 200, resp.text
    blocked = await _student_balance(client, teacher_headers, student_id)
    assert (blocked["paid"], blocked["effective_paid"], blocked["remaining"]) == (5, 2, -2)
    assert blocked["debt"] == 2

    resp = await client.patch(
        "/api/v1/tutor/settings",
        json={"expired_payment_policy": "ignore_in_balance"},
        headers=teacher_headers,
    )
    assert resp.status_code == 200, resp.text
    ignored = await _student_balance(client, teacher_headers, student_id)
    assert (ignored["paid"], ignored["effective_paid"], ignored["remaining"]) == (2, 2, -2)


@pytest.mark.asyncio
async def test_unlimited_payment_ignores_expiry_policy(client, teacher_headers):
    student_id = await _student(client, teacher_headers, "unlimited_student")
    await _payment(client, teacher_headers, student_id=student_id, lessons_count=6, paid_at=PAST)
    resp = await client.patch(
        "/api/v1/tutor/settings",
        json={"expired_payment_policy": "ignore_in_balance"},
        headers=teacher_headers,
    )
    assert resp.status_code == 200, resp.text
    balance = await _student_balance(client, teacher_headers, student_id)
    assert balance["paid"] == 6
    assert balance["expired_paid"] == 0
    assert balance["remaining"] == 6


@pytest.mark.asyncio
async def test_group_lesson_deducts_once_and_attendance_does_not_change_it(
    client, teacher_headers, make_user
):
    members = [
        await _student(client, teacher_headers, f"attendance_{index}")
        for index in range(3)
    ]
    group_id = await create_group(client, teacher_headers, "Группа посещаемости")
    for student_id in members:
        await _join_group(group_id, student_id)
    await _payment(client, teacher_headers, group_id=group_id, lessons_count=5, paid_at=PAST)
    lesson = await _lesson(
        client, teacher_headers, group_id=group_id, starts_at=PAST, status="проведено"
    )

    marks = [
        {"student_id": members[0], "attendance": "был"},
        {"student_id": members[1], "attendance": "болеет", "comment": "температура"},
        {"student_id": members[2], "attendance": "предупредил_уважительная_причина"},
    ]
    resp = await client.put(
        f"/api/v1/tutor/lessons/{lesson['id']}/attendance",
        json={"items": marks},
        headers=teacher_headers,
    )
    assert resp.status_code == 200, resp.text
    assert len(resp.json()) == 3

    balance = await _group_balance(client, teacher_headers, group_id)
    assert balance["deducted"] == 1
    assert balance["remaining"] == 4

    # Исключение ученика из группы не переписывает историю отметок и списаний.
    async with AsyncSessionLocal() as session:
        await session.execute(
            group_students.delete().where(
                group_students.c.group_id == group_id,
                group_students.c.student_id == uuid.UUID(members[0]),
            )
        )
        await session.commit()
    history = await client.get(
        f"/api/v1/tutor/lessons/{lesson['id']}/attendance", headers=teacher_headers
    )
    assert history.status_code == 200, history.text
    assert len(history.json()) == 3
    assert (await _group_balance(client, teacher_headers, group_id))["deducted"] == 1


@pytest.mark.asyncio
async def test_payment_edits_and_deletion_recalculate(client, teacher_headers):
    student_id = await _student(client, teacher_headers, "payment_edit_student")
    payment = await _payment(
        client, teacher_headers, student_id=student_id, lessons_count=2, paid_at=PAST
    )
    assert (await _student_balance(client, teacher_headers, student_id))["paid"] == 2

    patched = await client.patch(
        f"/api/v1/tutor/payments/{payment['id']}",
        json={"lessons_count": 5},
        headers=teacher_headers,
    )
    assert patched.status_code == 200, patched.text
    assert (await _student_balance(client, teacher_headers, student_id))["paid"] == 5

    deleted = await client.delete(
        f"/api/v1/tutor/payments/{payment['id']}", headers=teacher_headers
    )
    assert deleted.status_code == 200, deleted.text
    assert (await _student_balance(client, teacher_headers, student_id))["paid"] == 0


@pytest.mark.asyncio
async def test_balance_service_as_of_uses_historical_state(
    client, teacher_headers, make_user
):
    student_id = await _student(client, teacher_headers, "as_of_student")
    await _payment(
        client, teacher_headers,
        student_id=student_id, lessons_count=3, paid_at="2026-03-01T00:00:00",
    )
    await _payment(
        client, teacher_headers,
        student_id=student_id, lessons_count=2, paid_at="2026-06-01T00:00:00",
    )
    await _lesson(
        client, teacher_headers,
        student_id=student_id, starts_at="2026-04-01T00:00:00", status="проведено",
    )

    teacher_id = uuid.UUID(await get_user_id("teacher"))
    async with AsyncSessionLocal() as session:
        before = await get_student_balance(
            session, teacher_id, uuid.UUID(student_id),
            as_of=datetime(2026, 5, 1),
        )
        after = await get_student_balance(
            session, teacher_id, uuid.UUID(student_id),
            as_of=datetime(2026, 7, 1),
        )
    assert (before.paid, before.deducted, before.remaining) == (3, 1, 2)
    assert (after.paid, after.deducted, after.remaining) == (5, 1, 4)
