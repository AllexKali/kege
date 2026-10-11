"""Тесты аналитики: /api/v1/analytics/*"""
from tests.conftest import get_user_id


async def _start_and_submit(client, headers, assignment_id, tasks, answers_map):
    started = (
        await client.post("/api/v1/attempts/start", json={"assignment_id": assignment_id}, headers=headers)
    ).json()
    attempt_id = started["attempt_id"]
    answers = [
        {"task_id": t["task_id"], "user_answer": answers_map.get(t["task_id"], "")}
        for t in started["tasks"]
    ]
    resp = await client.post(f"/api/v1/attempts/{attempt_id}/submit", json={"answers": answers}, headers=headers)
    assert resp.status_code == 200, resp.text
    return attempt_id, started["tasks"]


async def test_analytics_forbidden_for_student(client, student_headers, enrolled_assignment):
    resp = await client.get(
        f"/api/v1/analytics/assignments/{enrolled_assignment['assignment_id']}",
        headers=student_headers,
    )
    assert resp.status_code == 403


async def test_assignment_analytics(client, student_headers, teacher_headers, enrolled_assignment):
    started = (
        await client.post(
            "/api/v1/attempts/start",
            json={"assignment_id": enrolled_assignment["assignment_id"]},
            headers=student_headers,
        )
    ).json()
    t1, t2 = started["tasks"][0]["task_id"], started["tasks"][1]["task_id"]
    await client.post(
        f"/api/v1/attempts/{started['attempt_id']}/submit",
        json={"answers": [{"task_id": t1, "user_answer": "42"}, {"task_id": t2, "user_answer": "ABC"}]},
        headers=student_headers,
    )

    resp = await client.get(
        f"/api/v1/analytics/assignments/{enrolled_assignment['assignment_id']}",
        headers=teacher_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["submissions_count"] == 1
    # Метаданные варианта для матрицы «ученики × задания».
    assert body["mode"] == "exam"
    assert body["max_score"] == 2
    assert body["variant_title"]
    assert [t["order"] for t in body["tasks"]] == [1, 2]
    assert all(t["max_points"] == 1 for t in body["tasks"])

    sub = body["submissions"][0]
    assert sub["username"] == "student"
    assert sub["score"] == 2.0
    assert sub["is_finished"] is True
    # Оба задания решены верно — статусы доступны учителю по позициям.
    assert sub["statuses"] == {"1": "correct", "2": "correct"}


async def test_student_analytics(client, student_headers, teacher_headers, enrolled_assignment):
    started = (
        await client.post(
            "/api/v1/attempts/start",
            json={"assignment_id": enrolled_assignment["assignment_id"]},
            headers=student_headers,
        )
    ).json()
    t1 = started["tasks"][0]["task_id"]
    await client.post(
        f"/api/v1/attempts/{started['attempt_id']}/submit",
        json={"answers": [{"task_id": t1, "user_answer": "42"}]},
        headers=student_headers,
    )

    student_id = await get_user_id("student")
    resp = await client.get(f"/api/v1/analytics/students/{student_id}", headers=teacher_headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total_attempts"] == 1
    assert body["finished_attempts"] == 1
    assert body["average_score"] == 1.0


async def test_group_tasks_statistics(client, student_headers, teacher_headers, enrolled_assignment):
    started = (
        await client.post(
            "/api/v1/attempts/start",
            json={"assignment_id": enrolled_assignment["assignment_id"]},
            headers=student_headers,
        )
    ).json()
    t1, t2 = started["tasks"][0]["task_id"], started["tasks"][1]["task_id"]
    await client.post(
        f"/api/v1/attempts/{started['attempt_id']}/submit",
        json={"answers": [{"task_id": t1, "user_answer": "42"}, {"task_id": t2, "user_answer": "no"}]},
        headers=student_headers,
    )

    resp = await client.get(
        f"/api/v1/analytics/groups/{enrolled_assignment['group_id']}/tasks-stats",
        headers=teacher_headers,
    )
    assert resp.status_code == 200, resp.text
    stats = {s["task_number"]: s for s in resp.json()["tasks_statistics"]}
    # Номер 1 решён верно (100%), номер 2 — неверно (0%)
    assert stats[1]["success_rate_percent"] == 100.0
    assert stats[2]["success_rate_percent"] == 0.0


async def test_attempt_details(client, student_headers, teacher_headers, enrolled_assignment):
    started = (
        await client.post(
            "/api/v1/attempts/start",
            json={"assignment_id": enrolled_assignment["assignment_id"]},
            headers=student_headers,
        )
    ).json()
    t1 = started["tasks"][0]["task_id"]
    await client.post(
        f"/api/v1/attempts/{started['attempt_id']}/submit",
        json={"answers": [{"task_id": t1, "user_answer": "42"}]},
        headers=student_headers,
    )

    resp = await client.get(
        f"/api/v1/analytics/attempts/{started['attempt_id']}/details",
        headers=teacher_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["score"] == 1.0
    detail = body["answers"][0]
    assert detail["correct_answer"] == "42"
    assert detail["is_correct"] is True