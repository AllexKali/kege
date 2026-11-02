"""Одновременная работа класса: ответы не должны блокировать друг друга.

Тесты намеренно отправляют несколько запросов через ``asyncio.gather``:
несколько учеников работают с одним назначением, а один ученик может
несколько раз нажать сохранение/проверку. Проверяем, что:
* запросы завершаются успешно;
* на (attempt_id, task_id) остаётся ровно одна строка;
* итоговый score считается по всем ответам.
"""

import asyncio
import uuid
from collections import Counter

from sqlalchemy import func, select

from app.core.database import AsyncSessionLocal
from app.models.models import StudentAnswer, TestAttempt
from tests.conftest import get_group_invite_code

ANSWERS_BY_ORDER = {1: "42", 2: "ABC"}


async def _make_students(
    client,
    teacher_headers,
    make_user,
    auth_headers,
    group_id: int,
    count: int,
    prefix: str,
) -> list[dict]:
    """Создаёт учеников и добавляет их в группу назначения."""
    invite_code = await get_group_invite_code(client, teacher_headers, group_id)
    result = []
    for index in range(count):
        username = f"conc_{prefix}_{index}"
        login, password = await make_user(username, "studentpass", "student")
        headers = await auth_headers(login, password)
        joined = await client.post(
            "/api/v1/groups/join",
            json={"invite_code": invite_code},
            headers=headers,
        )
        assert joined.status_code == 200, joined.text
        result.append(headers)
    return result


async def _start_attempts(client, headers_list: list[dict], assignment_id: int) -> list[dict]:
    responses = await asyncio.gather(
        *[
            client.post(
                "/api/v1/attempts/start",
                json={"assignment_id": assignment_id},
                headers=headers,
            )
            for headers in headers_list
        ]
    )
    for response in responses:
        assert response.status_code == 201, response.text
    return [response.json() for response in responses]


async def _answer_rows(attempt_ids: list[uuid.UUID]) -> list[StudentAnswer]:
    async with AsyncSessionLocal() as session:
        return (
            await session.execute(
                select(StudentAnswer).where(StudentAnswer.attempt_id.in_(attempt_ids))
            )
        ).scalars().all()


async def _attempt_scores(attempt_ids: list[uuid.UUID]) -> dict[uuid.UUID, float]:
    async with AsyncSessionLocal() as session:
        rows = (
            await session.execute(
                select(TestAttempt.id, TestAttempt.score).where(
                    TestAttempt.id.in_(attempt_ids)
                )
            )
        ).all()
    return {attempt_id: score for attempt_id, score in rows}


async def test_concurrent_starts_for_one_student_create_single_attempt(
    client,
    student_headers,
    enrolled_assignment,
):
    """Двойной клик по «Начать» не создаёт две незавершённые попытки."""
    responses = await asyncio.gather(
        *[
            client.post(
                "/api/v1/attempts/start",
                json={"assignment_id": enrolled_assignment["assignment_id"]},
                headers=student_headers,
            )
            for _ in range(2)
        ]
    )
    assert all(response.status_code == 201 for response in responses), [
        response.text for response in responses if response.status_code != 201
    ]
    attempt_ids = {response.json()["attempt_id"] for response in responses}
    assert len(attempt_ids) == 1

    async with AsyncSessionLocal() as session:
        count = (
            await session.execute(
                select(func.count())
                .select_from(TestAttempt)
                .where(TestAttempt.id.in_(uuid.UUID(item) for item in attempt_ids))
            )
        ).scalar_one()
    assert count == 1


async def test_concurrent_drafts_from_many_students_are_not_duplicated(
    client,
    teacher_headers,
    make_user,
    auth_headers,
    enrolled_assignment,
):
    """Каждый ученик сохраняет свой ответ одновременно с остальными."""
    students = await _make_students(
        client,
        teacher_headers,
        make_user,
        auth_headers,
        enrolled_assignment["group_id"],
        count=4,
        prefix="draft_many",
    )
    starts = await _start_attempts(
        client, students, enrolled_assignment["assignment_id"]
    )
    task_id = starts[0]["tasks"][0]["task_id"]

    responses = await asyncio.gather(
        *[
            client.put(
                f"/api/v1/attempts/{start['attempt_id']}/answers",
                json={
                    "answers": [
                        {"task_id": task_id, "user_answer": f"draft-{index}"}
                    ]
                },
                headers=headers,
            )
            for index, (headers, start) in enumerate(zip(students, starts))
        ]
    )
    assert all(response.status_code == 200 for response in responses), [
        response.text for response in responses if response.status_code != 200
    ]

    attempt_ids = [uuid.UUID(start["attempt_id"]) for start in starts]
    rows = await _answer_rows(attempt_ids)
    assert len(rows) == len(students)
    counts = Counter((row.attempt_id, row.task_id) for row in rows)
    assert set(counts.values()) == {1}


async def test_concurrent_drafts_for_same_answer_do_not_duplicate(
    client,
    student_headers,
    enrolled_assignment,
):
    """Несколько параллельных сохранений одного и того же ответа — одна строка."""
    started = await client.post(
        "/api/v1/attempts/start",
        json={"assignment_id": enrolled_assignment["assignment_id"]},
        headers=student_headers,
    )
    assert started.status_code == 201, started.text
    start = started.json()
    task_id = start["tasks"][0]["task_id"]

    responses = await asyncio.gather(
        *[
            client.put(
                f"/api/v1/attempts/{start['attempt_id']}/answers",
                json={
                    "answers": [
                        {"task_id": task_id, "user_answer": f"variant-{index}"}
                    ]
                },
                headers=student_headers,
            )
            for index in range(8)
        ]
    )
    assert all(response.status_code == 200 for response in responses), [
        response.text for response in responses if response.status_code != 200
    ]

    rows = await _answer_rows([uuid.UUID(start["attempt_id"])])
    assert len(rows) == 1
    assert rows[0].user_answer in {f"variant-{index}" for index in range(8)}


async def test_concurrent_trainer_checks_and_score(
    client,
    teacher_headers,
    make_user,
    auth_headers,
    enrolled_assignment,
):
    """Параллельные проверки разных учеников и заданий дают верный score."""
    students = await _make_students(
        client,
        teacher_headers,
        make_user,
        auth_headers,
        enrolled_assignment["group_id"],
        count=4,
        prefix="check_many",
    )

    trainer_assignment = await client.post(
        "/api/v1/assignments/",
        json={
            "test_template_id": enrolled_assignment["test_template_id"],
            "group_id": enrolled_assignment["group_id"],
            "mode": "trainer",
        },
        headers=teacher_headers,
    )
    assert trainer_assignment.status_code == 201, trainer_assignment.text
    assignment_id = trainer_assignment.json()["id"]

    starts = await _start_attempts(client, students, assignment_id)
    tasks = starts[0]["tasks"]

    responses = await asyncio.gather(
        *[
            client.post(
                f"/api/v1/attempts/{start['attempt_id']}/check",
                json={
                    "task_id": task["task_id"],
                    "user_answer": ANSWERS_BY_ORDER[task["order"]],
                },
                headers=headers,
            )
            for headers, start in zip(students, starts)
            for task in tasks
        ]
    )
    assert all(response.status_code == 200 for response in responses), [
        response.text for response in responses if response.status_code != 200
    ]

    attempt_ids = [uuid.UUID(start["attempt_id"]) for start in starts]
    rows = await _answer_rows(attempt_ids)
    assert len(rows) == len(students) * len(tasks)
    counts = Counter((row.attempt_id, row.task_id) for row in rows)
    assert set(counts.values()) == {1}

    scores = await _attempt_scores(attempt_ids)
    assert scores == {attempt_id: float(len(tasks)) for attempt_id in attempt_ids}


async def test_concurrent_submits_from_many_students(
    client,
    teacher_headers,
    make_user,
    auth_headers,
    enrolled_assignment,
):
    """Одновременная сдача несколькими учениками не теряет ответы."""
    students = await _make_students(
        client,
        teacher_headers,
        make_user,
        auth_headers,
        enrolled_assignment["group_id"],
        count=4,
        prefix="submit_many",
    )
    starts = await _start_attempts(
        client, students, enrolled_assignment["assignment_id"]
    )
    tasks = starts[0]["tasks"]

    responses = await asyncio.gather(
        *[
            client.post(
                f"/api/v1/attempts/{start['attempt_id']}/submit",
                json={
                    "answers": [
                        {
                            "task_id": task["task_id"],
                            "user_answer": ANSWERS_BY_ORDER[task["order"]],
                        }
                        for task in tasks
                    ]
                },
                headers=headers,
            )
            for headers, start in zip(students, starts)
        ]
    )
    assert all(response.status_code == 200 for response in responses), [
        response.text for response in responses if response.status_code != 200
    ]
    for response in responses:
        payload = response.json()
        assert payload["correct_answers"] == len(tasks)
        assert payload["score"] == float(len(tasks))

    attempt_ids = [uuid.UUID(start["attempt_id"]) for start in starts]
    rows = await _answer_rows(attempt_ids)
    counts = Counter((row.attempt_id, row.task_id) for row in rows)
    assert len(rows) == len(students) * len(tasks)
    assert set(counts.values()) == {1}
