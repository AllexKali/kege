"""Тесты эндпоинтов групп: /api/v1/groups/*"""
from datetime import datetime, timedelta
import uuid

from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.models.models import (
    AnswerAttachment,
    CalendarEvent,
    CalendarHomework,
    MediaAsset,
    StudentAnswer,
    Task,
    TestAttempt,
    TestTemplateTask,
)
from tests.conftest import create_group, get_user_id


async def test_teacher_creates_group(client, teacher_headers):
    resp = await client.post("/api/v1/groups/", json={"name": "Моя группа"}, headers=teacher_headers)
    assert resp.status_code == 201
    body = resp.json()
    assert body["name"] == "Моя группа"
    assert body["invite_code"]
    assert "teacher_id" in body


async def test_student_cannot_create_group(client, student_headers):
    resp = await client.post("/api/v1/groups/", json={"name": "x"}, headers=student_headers)
    assert resp.status_code == 403


async def test_join_group_by_invite_code(client, teacher_headers, student_headers):
    group_id = await create_group(client, teacher_headers, "Группа 1")

    # Достаём invite_code
    lst = await client.get("/api/v1/groups/", headers=teacher_headers)
    code = lst.json()[0]["invite_code"]

    join = await client.post("/api/v1/groups/join", json={"invite_code": code}, headers=student_headers)
    assert join.status_code == 200

    # Ученик видит группу у себя
    my = await client.get("/api/v1/groups/", headers=student_headers)
    assert my.status_code == 200
    assert [g["id"] for g in my.json()] == [group_id]
    # В ответе не должно быть password_hash (утечки нет)
    assert "students" not in my.json()[0]


async def test_join_group_twice(client, teacher_headers, student_headers):
    await create_group(client, teacher_headers, "Группа 2")
    lst = await client.get("/api/v1/groups/", headers=teacher_headers)
    code = lst.json()[0]["invite_code"]

    assert (await client.post("/api/v1/groups/join", json={"invite_code": code}, headers=student_headers)).status_code == 200
    again = await client.post("/api/v1/groups/join", json={"invite_code": code}, headers=student_headers)
    assert again.status_code == 400


async def test_join_group_bad_code(client, student_headers):
    resp = await client.post("/api/v1/groups/join", json={"invite_code": "NOPE123"}, headers=student_headers)
    assert resp.status_code == 404


async def test_teacher_adds_student_directly(client, teacher_headers, make_user):
    await make_user("pupil", "pupilpass", "student")
    pupil_id = await get_user_id("pupil")
    group_id = await create_group(client, teacher_headers)

    resp = await client.post(
        f"/api/v1/groups/{group_id}/students",
        json={"student_id": pupil_id},
        headers=teacher_headers,
    )
    assert resp.status_code == 200

    # Повторное добавление — 400
    again = await client.post(
        f"/api/v1/groups/{group_id}/students",
        json={"student_id": pupil_id},
        headers=teacher_headers,
    )
    assert again.status_code == 400


async def test_teacher_cannot_add_to_foreign_group(client, teacher_headers, teacher2_headers, make_user):
    await make_user("pupil", "pupilpass", "student")
    pupil_id = await get_user_id("pupil")
    foreign_group_id = await create_group(client, teacher2_headers)

    resp = await client.post(
        f"/api/v1/groups/{foreign_group_id}/students",
        json={"student_id": pupil_id},
        headers=teacher_headers,
    )
    assert resp.status_code == 403


async def test_get_my_groups_teacher(client, teacher_headers):
    await create_group(client, teacher_headers, "Группа A")
    await create_group(client, teacher_headers, "Группа B")
    resp = await client.get("/api/v1/groups/", headers=teacher_headers)
    assert resp.status_code == 200
    assert len(resp.json()) == 2


# ----------------------------------------------------- детали группы (новый эндпоинт)


async def test_group_details_owner_sees_students(client, teacher_headers, student_headers):
    group_id = await create_group(client, teacher_headers, "Группа с учеником")
    lst = await client.get("/api/v1/groups/", headers=teacher_headers)
    code = lst.json()[0]["invite_code"]
    await client.post("/api/v1/groups/join", json={"invite_code": code}, headers=student_headers)

    resp = await client.get(f"/api/v1/groups/{group_id}", headers=teacher_headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["id"] == group_id
    assert [s["username"] for s in body["students"]] == ["student"]
    # Нет утечки хеша
    assert all("password_hash" not in s for s in body["students"])


async def test_group_details_member_forbidden(client, teacher_headers, student_headers):
    """Ученик не должен видеть состав группы (только её название в списке своих групп)."""
    group_id = await create_group(client, teacher_headers, "Группа для ученика")
    lst = await client.get("/api/v1/groups/", headers=teacher_headers)
    code = lst.json()[0]["invite_code"]
    await client.post("/api/v1/groups/join", json={"invite_code": code}, headers=student_headers)

    # Название группы ученик видит в своём списке...
    mine = await client.get("/api/v1/groups/", headers=student_headers)
    assert mine.status_code == 200
    assert [g["name"] for g in mine.json()] == ["Группа для ученика"]

    # ...но состав — нет.
    resp = await client.get(f"/api/v1/groups/{group_id}", headers=student_headers)
    assert resp.status_code == 403


async def test_group_details_foreign_teacher_forbidden(client, teacher_headers, teacher2_headers):
    group_id = await create_group(client, teacher_headers, "Чужая группа")
    resp = await client.get(f"/api/v1/groups/{group_id}", headers=teacher2_headers)
    assert resp.status_code == 403


async def test_group_details_not_found(client, teacher_headers):
    resp = await client.get("/api/v1/groups/999999", headers=teacher_headers)
    assert resp.status_code == 404


# ----------------------------------------------------- добавление ученика по username


async def test_teacher_adds_student_by_username(client, teacher_headers, make_user):
    await make_user("vasya", "pupilpass", "student")
    group_id = await create_group(client, teacher_headers, "Группа по логину")

    resp = await client.post(
        f"/api/v1/groups/{group_id}/students",
        json={"username": "pupil"},
        headers=teacher_headers,
    )
    # Такого логина нет
    assert resp.status_code == 404

    resp = await client.post(
        f"/api/v1/groups/{group_id}/students",
        json={"username": "vasya"},
        headers=teacher_headers,
    )
    assert resp.status_code == 200, resp.text
    assert "vasya" in resp.json()["message"]

    details = await client.get(f"/api/v1/groups/{group_id}", headers=teacher_headers)
    assert [s["username"] for s in details.json()["students"]] == ["vasya"]


async def test_add_student_requires_identifier(client, teacher_headers):
    group_id = await create_group(client, teacher_headers, "Группа без ученика")
    resp = await client.post(f"/api/v1/groups/{group_id}/students", json={}, headers=teacher_headers)
    assert resp.status_code == 422


async def test_group_journal_homework_uses_last_finished_and_content_fields(
    client, teacher_headers, enrolled_assignment
):
    """ДЗ: последняя завершённая попытка и ответы только кодом/файлом считаются решёнными."""
    group_id = enrolled_assignment["group_id"]
    assignment_id = enrolled_assignment["assignment_id"]
    template_id = enrolled_assignment["test_template_id"]
    student_id = uuid.UUID(await get_user_id("student"))
    teacher_id = uuid.UUID(await get_user_id("teacher"))
    now = datetime.utcnow().replace(microsecond=0)

    async with AsyncSessionLocal() as session:
        task_ids = [
            row[0]
            for row in (
                await session.execute(
                    select(Task.id)
                    .join(TestTemplateTask, TestTemplateTask.task_id == Task.id)
                    .where(TestTemplateTask.test_template_id == template_id)
                    .order_by(TestTemplateTask.order)
                )
            ).all()
        ]
        assert len(task_ids) == 2
        event = CalendarEvent(
            created_by=teacher_id,
            group_id=group_id,
            title="Занятие с ДЗ",
            event_type="Занятие",
            starts_at=now,
            ends_at=now + timedelta(hours=1),
            color="blue",
        )
        session.add(event)
        await session.flush()
        session.add(
            CalendarHomework(
                event_id=event.id,
                occurrence_start=now,
                assignment_id=assignment_id,
                title="ДЗ",
            )
        )
        finished = TestAttempt(
            test_template_id=template_id,
            student_id=student_id,
            assignment_id=assignment_id,
            started_at=now - timedelta(hours=2),
            finished_at=now - timedelta(minutes=30),
            score=0.0,
        )
        draft = TestAttempt(
            test_template_id=template_id,
            student_id=student_id,
            assignment_id=assignment_id,
            started_at=now - timedelta(minutes=10),
            finished_at=None,
            score=None,
        )
        session.add_all([finished, draft])
        await session.flush()
        code_answer = StudentAnswer(
            attempt_id=finished.id,
            task_id=task_ids[0],
            user_answer="",
            is_correct=False,
            status="incorrect",
            points=0.0,
            code="print(1)",
            answered_at=now - timedelta(minutes=60),
        )
        file_answer = StudentAnswer(
            attempt_id=finished.id,
            task_id=task_ids[1],
            user_answer="",
            is_correct=False,
            status="incorrect",
            points=0.0,
            answered_at=now - timedelta(minutes=50),
        )
        session.add_all([code_answer, file_answer])
        await session.flush()
        asset = MediaAsset(
            filename="solution.png",
            content_type="image/png",
            size=10,
            storage_path="test/group-journal-solution.png",
            scope="answer",
            answer_id=file_answer.id,
        )
        session.add(asset)
        await session.flush()
        session.add(
            AnswerAttachment(
                answer_id=file_answer.id,
                media_asset_id=asset.id,
                kind="solution",
            )
        )
        await session.commit()

    response = await client.get(
        f"/api/v1/groups/{group_id}/journal",
        params={
            "date_from": (now - timedelta(days=1)).date().isoformat(),
            "date_to": (now + timedelta(days=1)).date().isoformat(),
        },
        headers=teacher_headers,
    )
    assert response.status_code == 200, response.text
    statuses = response.json()["homework_status"]
    assert len(statuses) == 1
    row = statuses[0]
    assert row["total_tasks"] == 2
    assert row["solved_tasks"] == 2
    assert row["submitted"] is True
    assert row["on_time"] is True