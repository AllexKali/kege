"""Табличный журнал учителя: колонки оценок (дельта)."""
from datetime import datetime

import pytest
from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.models.models import (
    Assignment, StudentAnswer, Task, TestAttempt, TestTemplate, TestTemplateTask, User,
)
from tests.conftest import create_group


async def _create_lesson(client, headers, group_id: int, starts_at: str = "2026-11-10T10:00:00") -> dict:
    created = await client.post(
        "/api/v1/calendar/events",
        json={
            "title": "Занятие",
            "event_type": "Занятие",
            "starts_at": starts_at,
            "ends_at": starts_at.replace("T10:00:00", "T11:00:00"),
            "group_id": group_id,
            "color": "blue",
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    return created.json()


async def _make_student_in_group(client, make_user, auth_headers, teacher_headers, group_id: int, suffix: str):
    username = f"stud_{suffix}"
    password = "studentpass"
    await make_user(username, password, "student")
    student_headers = await auth_headers(username, password)
    code_resp = await client.get("/api/v1/groups/", headers=teacher_headers)
    assert code_resp.status_code == 200
    invite = next(g["invite_code"] for g in code_resp.json() if g["id"] == group_id)
    join = await client.post("/api/v1/groups/join", json={"invite_code": invite}, headers=student_headers)
    assert join.status_code == 200, join.text
    async with AsyncSessionLocal() as session:
        user = (await session.execute(select(User).where(User.username == username))).scalar_one()
        return user.id


@pytest.mark.asyncio
async def test_manual_grade_column_crud_and_group_journal(client, make_user, auth_headers, teacher_headers):
    group_id = await create_group(client, teacher_headers, name="Журнал: колонки")
    student_id = await _make_student_in_group(client, make_user, auth_headers, teacher_headers, group_id, "m1")
    starts_at = "2026-11-10T10:00:00"
    event = await _create_lesson(client, teacher_headers, group_id, starts_at=starts_at)
    occ = starts_at

    created = await client.post(
        "/api/v1/journal/columns",
        json={
            "event_id": event["event_id"],
            "occurrence_start": occ,
            "title": "ДЗ",
            "source_kind": "manual",
            "min_value": 2,
            "max_value": 5,
        },
        headers=teacher_headers,
    )
    assert created.status_code == 200, created.text
    col = created.json()
    assert col["title"] == "ДЗ"
    assert col["effective_min_value"] == 2
    assert col["effective_max_value"] == 5

    cell = await client.put(
        f"/api/v1/journal/columns/{col['id']}/cells/{student_id}",
        json={"value": 4},
        headers=teacher_headers,
    )
    assert cell.status_code == 200, cell.text
    assert cell.json()["value"] == 4

    bad = await client.put(
        f"/api/v1/journal/columns/{col['id']}/cells/{student_id}",
        json={"value": 1},
        headers=teacher_headers,
    )
    assert bad.status_code == 422

    journal = await client.get(
        f"/api/v1/groups/{group_id}/journal",
        params={"date_from": "2026-11-01", "date_to": "2026-11-30"},
        headers=teacher_headers,
    )
    assert journal.status_code == 200, journal.text
    body = journal.json()
    assert any(c["id"] == col["id"] for c in body["grade_columns"])
    assert any(c["column_id"] == col["id"] and c["student_id"] == str(student_id) and c["value"] == 4 for c in body["grade_cells"])
    assert body["assignment_results"] == []

    patched = await client.patch(
        f"/api/v1/journal/columns/{col['id']}",
        json={"title": "Домашняя работа"},
        headers=teacher_headers,
    )
    assert patched.status_code == 200
    assert patched.json()["title"] == "Домашняя работа"

    deleted = await client.delete(f"/api/v1/journal/columns/{col['id']}", headers=teacher_headers)
    assert deleted.status_code == 200
    journal2 = await client.get(
        f"/api/v1/groups/{group_id}/journal",
        params={"date_from": "2026-11-01", "date_to": "2026-11-30"},
        headers=teacher_headers,
    )
    assert all(c["id"] != col["id"] for c in journal2.json()["grade_columns"])


@pytest.mark.asyncio
async def test_assignment_column_pulls_last_stat_eligible_attempt(client, make_user, auth_headers, teacher_headers):
    group_id = await create_group(client, teacher_headers, name="Журнал: assignment")
    student_id = await _make_student_in_group(client, make_user, auth_headers, teacher_headers, group_id, "a1")
    starts_at = "2026-11-11T10:00:00"
    event = await _create_lesson(client, teacher_headers, group_id, starts_at=starts_at)
    occ = starts_at

    async with AsyncSessionLocal() as session:
        teacher = (await session.execute(select(User).where(User.username == "teacher"))).scalar_one()
        template = TestTemplate(title="T", subject="informatics", author_id=teacher.id, is_public=False, is_published=True)
        session.add(template)
        await session.flush()
        task = Task(
            subject="informatics", number=1, key="42", text="t", answer_type="text",
            max_score=1, is_published=True, author_id=teacher.id,
        )
        session.add(task)
        await session.flush()
        session.add(TestTemplateTask(test_template_id=template.id, task_id=task.id, order=1, subject="informatics"))
        assignment = Assignment(test_template_id=template.id, group_id=group_id, assigned_by=teacher.id, mode="trainer")
        session.add(assignment)
        await session.flush()
        attempt = TestAttempt(
            assignment_id=assignment.id, test_template_id=template.id, student_id=student_id,
            attempt_number=1, started_at=datetime(2026, 11, 11, 12, 0, 0), finished_at=None, score=None,
        )
        session.add(attempt)
        await session.flush()
        session.add(StudentAnswer(attempt_id=attempt.id, task_id=task.id, user_answer="42", is_correct=True, status="correct", points=1.0))
        await session.commit()
        assignment_id = assignment.id

    created = await client.post(
        "/api/v1/journal/columns",
        json={
            "event_id": event["event_id"],
            "occurrence_start": occ,
            "title": "Тренажер",
            "source_kind": "assignment",
            "assignment_id": assignment_id,
        },
        headers=teacher_headers,
    )
    assert created.status_code == 200, created.text
    col = created.json()

    journal = await client.get(
        f"/api/v1/groups/{group_id}/journal",
        params={"date_from": "2026-11-01", "date_to": "2026-11-30"},
        headers=teacher_headers,
    )
    assert journal.status_code == 200, journal.text
    body = journal.json()
    results = [r for r in body["assignment_results"] if r["column_id"] == col["id"] and r["student_id"] == str(student_id)]
    assert len(results) == 1
    assert results[0]["score"] == 1.0
    assert results[0]["max_score"] == 1.0
    assert results[0]["mode"] == "trainer"


@pytest.mark.asyncio
async def test_student_journal_table_endpoint(client, make_user, auth_headers, teacher_headers):
    group_id = await create_group(client, teacher_headers, name="Журнал: ученик")
    student_id = await _make_student_in_group(client, make_user, auth_headers, teacher_headers, group_id, "s1")
    starts_at = "2026-11-12T10:00:00"
    event = await _create_lesson(client, teacher_headers, group_id, starts_at=starts_at)
    occ = starts_at

    # existing per-lesson record endpoint still works
    rec = await client.put(
        f"/api/v1/students/{student_id}/journal/lessons/{event['event_id']}",
        json={"occurrence_start": occ, "attendance": "present", "grade": 5},
        headers=teacher_headers,
    )
    assert rec.status_code == 200, rec.text

    table = await client.get(
        f"/api/v1/students/{student_id}/journal/table",
        params={"date_from": "2026-11-01", "date_to": "2026-11-30"},
        headers=teacher_headers,
    )
    assert table.status_code == 200, table.text
    body = table.json()
    assert body["student"]["id"] == str(student_id)
    assert any(l["event_id"] == event["event_id"] for l in body["lessons"])
    assert any(r["attendance"] == "present" and r["grade"] == 5 for r in body["records"])
    assert "grade_columns" in body and "grade_cells" in body and "assignment_results" in body

    # old aggregate journal still works
    old = await client.get(
        f"/api/v1/students/{student_id}/journal",
        params={"date_from": "2026-11-01", "date_to": "2026-11-30"},
        headers=teacher_headers,
    )
    assert old.status_code == 200, old.text
    assert old.json()["lesson_work"]["records"]
