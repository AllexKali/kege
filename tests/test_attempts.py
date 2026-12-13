"""Тесты прохождения тестов: /api/v1/attempts/*"""
from datetime import datetime, timedelta


async def _start(client, headers, assignment_id):
    resp = await client.post("/api/v1/attempts/start", json={"assignment_id": assignment_id}, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


async def test_start_attempt_returns_tasks_without_answers(client, student_headers, enrolled_assignment):
    data = await _start(client, student_headers, enrolled_assignment["assignment_id"])
    assert data["attempt_id"]
    tasks = data["tasks"]
    assert len(tasks) == 2
    # Задачи идут по порядку
    assert [t["order"] for t in tasks] == [1, 2]
    # Правильных ответов в ответе быть не должно
    for t in tasks:
        assert "key" not in t
        assert "answer" not in t
    # Файл первого задания подгружен (selectinload)
    assert tasks[0]["files"][0]["name"] == "a.ods"


async def test_start_attempt_unknown_assignment(client, student_headers):
    resp = await client.post("/api/v1/attempts/start", json={"assignment_id": 999999}, headers=student_headers)
    assert resp.status_code == 404


async def test_start_attempt_after_deadline(client, teacher_headers, student_headers, enrolled_assignment):
    # Создаём назначение с прошедшим временем окончания
    resp = await client.post(
        "/api/v1/assignments/",
        json={
            "test_template_id": enrolled_assignment["test_template_id"],
            "group_id": enrolled_assignment["group_id"],
            "deadline": (datetime.utcnow() - timedelta(days=1)).isoformat(),
        },
        headers=teacher_headers,
    )
    assert resp.status_code == 201, resp.text
    expired_id = resp.json()["id"]

    started = await client.post("/api/v1/attempts/start", json={"assignment_id": expired_id}, headers=student_headers)
    assert started.status_code == 400


async def test_submit_attempt_scores_correctly(client, student_headers, enrolled_assignment):
    started = await _start(client, student_headers, enrolled_assignment["assignment_id"])
    attempt_id = started["attempt_id"]

    # task[0] -> key "42" (правильно), task[1] -> key "ABC" (ответим неверно)
    t1, t2 = started["tasks"][0]["task_id"], started["tasks"][1]["task_id"]
    answers = [
        {"task_id": t1, "user_answer": " 42 "},   # пробелы обрезаются
        {"task_id": t2, "user_answer": "wrong"},
    ]
    resp = await client.post(
        f"/api/v1/attempts/{attempt_id}/submit", json={"answers": answers}, headers=student_headers
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["correct_answers"] == 1
    assert body["total_tasks"] == 2
    assert body["score"] == 1.0


async def test_submit_twice_is_idempotent(client, student_headers, enrolled_assignment):
    """Повторная сдача (двойной клик, retry после обрыва сети) не перепроверяет
    работу: возвращается уже сохранённый итог, баллы не меняются."""
    started = await _start(client, student_headers, enrolled_assignment["assignment_id"])
    attempt_id = started["attempt_id"]
    t1 = started["tasks"][0]["task_id"]

    payload = {"answers": [{"task_id": t1, "user_answer": "42"}]}
    first = await client.post(f"/api/v1/attempts/{attempt_id}/submit", json=payload, headers=student_headers)
    assert first.status_code == 200

    second = await client.post(
        f"/api/v1/attempts/{attempt_id}/submit",
        json={"answers": [{"task_id": t1, "user_answer": "wrong"}]},
        headers=student_headers,
    )
    assert second.status_code == 200, second.text
    assert second.json()["attempt_id"] == first.json()["attempt_id"]
    assert second.json()["score"] == first.json()["score"]
    assert second.json()["message"] == "Тест уже был сдан"


async def test_submit_foreign_attempt_forbidden(client, student_headers, make_user, auth_headers, enrolled_assignment):
    started = await _start(client, student_headers, enrolled_assignment["assignment_id"])
    attempt_id = started["attempt_id"]

    u, p = await make_user("intruder", "intruderpass", "student")
    intruder_headers = await auth_headers(u, p)

    resp = await client.post(
        f"/api/v1/attempts/{attempt_id}/submit",
        json={"answers": []},
        headers=intruder_headers,
    )
    assert resp.status_code == 403


async def test_submit_ignores_foreign_tasks(client, student_headers, enrolled_assignment):
    started = await _start(client, student_headers, enrolled_assignment["assignment_id"])
    attempt_id = started["attempt_id"]

    import uuid
    answers = [
        {"task_id": str(uuid.uuid4()), "user_answer": "42"},  # не из этого варианта
    ]
    resp = await client.post(
        f"/api/v1/attempts/{attempt_id}/submit", json={"answers": answers}, headers=student_headers
    )
    assert resp.status_code == 200
    assert resp.json()["correct_answers"] == 0


async def test_start_attempt_resumes_unfinished(client, student_headers, enrolled_assignment):
    """Повторный start не создаёт новую попытку, а возвращает ту же."""
    first = await _start(client, student_headers, enrolled_assignment["assignment_id"])
    assert first["resumed"] is False

    second = await _start(client, student_headers, enrolled_assignment["assignment_id"])
    assert second["attempt_id"] == first["attempt_id"]
    assert second["resumed"] is True


async def test_draft_saved_and_restored_on_resume(client, student_headers, enrolled_assignment):
    """Черновик ответов сохраняется и восстанавливается при возобновлении."""
    started = await _start(client, student_headers, enrolled_assignment["assignment_id"])
    attempt_id = started["attempt_id"]
    first_task = started["tasks"][0]

    save = await client.put(
        f"/api/v1/attempts/{attempt_id}/answers",
        json={"answers": [{"task_id": first_task["task_id"], "user_answer": "42"}]},
        headers=student_headers,
    )
    assert save.status_code == 200, save.text
    assert save.json()["saved"] == 1

    resumed = await _start(client, student_headers, enrolled_assignment["assignment_id"])
    assert resumed["resumed"] is True
    restored = next(t for t in resumed["tasks"] if t["task_id"] == first_task["task_id"])
    assert restored["user_answer"] == "42"


async def test_draft_clearing_answer_removes_payload(client, student_headers, enrolled_assignment):
    """Очистка ответа в черновике убирает и структурированный payload."""
    started = await _start(client, student_headers, enrolled_assignment["assignment_id"])
    attempt_id = started["attempt_id"]
    task_id = started["tasks"][0]["task_id"]
    payload = {"fields": {"1": "развёрнутый ответ"}}

    save = await client.put(
        f"/api/v1/attempts/{attempt_id}/answers",
        json={"answers": [{"task_id": task_id, "user_answer": "42", "payload": payload}]},
        headers=student_headers,
    )
    assert save.status_code == 200, save.text

    resumed = await _start(client, student_headers, enrolled_assignment["assignment_id"])
    stored = next(t for t in resumed["tasks"] if t["task_id"] == task_id)
    assert stored["user_answer"] == "42"
    assert stored["payload"] == payload

    clear = await client.put(
        f"/api/v1/attempts/{attempt_id}/answers",
        json={"answers": [{"task_id": task_id, "user_answer": "", "payload": None}]},
        headers=student_headers,
    )
    assert clear.status_code == 200, clear.text

    resumed_after = await _start(client, student_headers, enrolled_assignment["assignment_id"])
    cleared = next(t for t in resumed_after["tasks"] if t["task_id"] == task_id)
    assert cleared["user_answer"] == ""
    assert cleared["payload"] is None


async def test_resume_does_not_consume_limit(client, teacher_headers, student_headers, enrolled_assignment):
    """Возобновление незавершённой попытки не упирается в лимит."""
    resp = await client.post(
        "/api/v1/assignments/",
        json={
            "test_template_id": enrolled_assignment["test_template_id"],
            "group_id": enrolled_assignment["group_id"],
            "max_attempts": 1,
        },
        headers=teacher_headers,
    )
    assert resp.status_code == 201, resp.text
    limited_id = resp.json()["id"]

    first = await _start(client, student_headers, limited_id)
    second = await _start(client, student_headers, limited_id)
    assert second["attempt_id"] == first["attempt_id"]
    assert second["resumed"] is True


async def test_draft_rejected_for_finished_attempt(client, student_headers, enrolled_assignment):
    """После сдачи черновик по попытке сохранить нельзя."""
    started = await _start(client, student_headers, enrolled_assignment["assignment_id"])
    attempt_id = started["attempt_id"]

    await client.post(
        f"/api/v1/attempts/{attempt_id}/submit",
        json={"answers": [{"task_id": started["tasks"][0]["task_id"], "user_answer": "42"}]},
        headers=student_headers,
    )
    save = await client.put(
        f"/api/v1/attempts/{attempt_id}/answers",
        json={"answers": [{"task_id": started["tasks"][0]["task_id"], "user_answer": "42"}]},
        headers=student_headers,
    )
    assert save.status_code == 400


async def test_submit_sends_all_fields_and_clears_emptied_draft(
    client, student_headers, enrolled_assignment
):
    """При завершении отправляются все поля, а очищенный черновик удаляется."""
    started = await _start(client, student_headers, enrolled_assignment["assignment_id"])
    attempt_id = started["attempt_id"]
    t1, t2 = started["tasks"][0]["task_id"], started["tasks"][1]["task_id"]

    save = await client.put(
        f"/api/v1/attempts/{attempt_id}/answers",
        json={"answers": [{"task_id": t1, "user_answer": "42"}]},
        headers=student_headers,
    )
    assert save.status_code == 200, save.text

    # Ученик очистил первое поле, не нажимая «Сохранить», и заполнил второе.
    submit = await client.post(
        f"/api/v1/attempts/{attempt_id}/submit",
        json={
            "answers": [
                {"task_id": t1, "user_answer": ""},
                {"task_id": t2, "user_answer": "ABC"},
            ]
        },
        headers=student_headers,
    )
    assert submit.status_code == 200, submit.text
    body = submit.json()
    assert body["correct_answers"] == 1
    assert body["score"] == 1.0

    detail = await client.get(f"/api/v1/attempts/{attempt_id}", headers=student_headers)
    assert detail.status_code == 200, detail.text
    by_order = {task["order"]: task for task in detail.json()["tasks"]}
    assert by_order[1]["user_answer"] is None
    assert by_order[2]["user_answer"] == "ABC"
    assert by_order[2]["status"] == "correct"


async def test_expired_attempt_is_finalized_from_history(
    client, teacher_headers, student_headers, enrolled_assignment
):
    """После времени окончания сохранённый черновик закрывается автоматически."""
    started = await _start(client, student_headers, enrolled_assignment["assignment_id"])
    attempt_id = started["attempt_id"]
    t1 = started["tasks"][0]["task_id"]

    save = await client.put(
        f"/api/v1/attempts/{attempt_id}/answers",
        json={"answers": [{"task_id": t1, "user_answer": "42"}]},
        headers=student_headers,
    )
    assert save.status_code == 200, save.text

    deadline = datetime.utcnow() - timedelta(minutes=1)
    patched = await client.patch(
        f"/api/v1/assignments/{enrolled_assignment['assignment_id']}",
        json={"deadline": deadline.isoformat()},
        headers=teacher_headers,
    )
    assert patched.status_code == 200, patched.text

    history = await client.get("/api/v1/attempts/", headers=student_headers)
    assert history.status_code == 200, history.text
    row = next(item for item in history.json() if item["attempt_id"] == attempt_id)
    assert row["is_finished"] is True
    assert row["score"] == 1.0
    assert row["finished_at"] is not None


async def test_expired_attempt_by_duration_is_finalized(
    client, teacher_headers, student_headers, enrolled_assignment
):
    """Попытка закрывается и по длительности назначения, а не только по deadline."""
    import uuid

    from app.core.database import AsyncSessionLocal
    from app.models.models import TestAttempt

    aid = enrolled_assignment["assignment_id"]
    patched = await client.patch(
        f"/api/v1/assignments/{aid}",
        json={"duration_minutes": 1},
        headers=teacher_headers,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["duration_minutes"] == 1

    started = await _start(client, student_headers, aid)
    attempt_id = started["attempt_id"]
    t1 = started["tasks"][0]["task_id"]
    save = await client.put(
        f"/api/v1/attempts/{attempt_id}/answers",
        json={"answers": [{"task_id": t1, "user_answer": "42"}]},
        headers=student_headers,
    )
    assert save.status_code == 200, save.text

    started_at = datetime.utcnow() - timedelta(minutes=5)
    async with AsyncSessionLocal() as session:
        attempt = await session.get(TestAttempt, uuid.UUID(attempt_id))
        assert attempt is not None
        attempt.started_at = started_at
        await session.commit()

    history = await client.get("/api/v1/attempts/", headers=student_headers)
    assert history.status_code == 200, history.text
    row = next(item for item in history.json() if item["attempt_id"] == attempt_id)
    assert row["is_finished"] is True
    finished_at = datetime.fromisoformat(row["finished_at"])
    expected = started_at + timedelta(minutes=1)
    assert abs((finished_at - expected).total_seconds()) < 1


async def test_finalize_expired_attempts_is_batched(
    client, teacher_headers, student_headers, enrolled_assignment
):
    """Просроченные попытки закрываются пачками, а не все в одной транзакции."""
    from app.core.database import AsyncSessionLocal
    from app.services.attempt_finalizer import finalize_expired_attempts

    assignment_ids = []
    for offset in range(3):
        created = await client.post(
            "/api/v1/assignments/",
            json={
                "test_template_id": enrolled_assignment["test_template_id"],
                "group_id": enrolled_assignment["group_id"],
            },
            headers=teacher_headers,
        )
        assert created.status_code == 201, created.text
        assignment_id = created.json()["id"]
        assignment_ids.append(assignment_id)

        started = await _start(client, student_headers, assignment_id)
        saved = await client.put(
            f"/api/v1/attempts/{started['attempt_id']}/answers",
            json={
                "answers": [
                    {"task_id": started["tasks"][0]["task_id"], "user_answer": "42"}
                ]
            },
            headers=student_headers,
        )
        assert saved.status_code == 200, saved.text

        deadline = datetime.utcnow() - timedelta(minutes=3 - offset)
        patched = await client.patch(
            f"/api/v1/assignments/{assignment_id}",
            json={"deadline": deadline.isoformat()},
            headers=teacher_headers,
        )
        assert patched.status_code == 200, patched.text

    async with AsyncSessionLocal() as session:
        first = await finalize_expired_attempts(
            session, assignment_ids=assignment_ids, limit=2
        )
    assert first == 2

    async with AsyncSessionLocal() as session:
        second = await finalize_expired_attempts(
            session, assignment_ids=assignment_ids, limit=2
        )
    assert second == 1


async def test_owner_can_open_unfinished_attempt_for_review(
    client, student_headers, enrolled_assignment
):
    """Ученик может открыть разбор своей незавершённой попытки.

    Видны собственные ответы и задания, но правильные ответы, эталон и
    авторское решение остаются скрытыми до сдачи.
    """
    started = await _start(client, student_headers, enrolled_assignment["assignment_id"])
    attempt_id = started["attempt_id"]
    t1 = started["tasks"][0]["task_id"]

    saved = await client.put(
        f"/api/v1/attempts/{attempt_id}/answers",
        json={"answers": [{"task_id": t1, "user_answer": "42"}]},
        headers=student_headers,
    )
    assert saved.status_code == 200, saved.text

    detail = await client.get(f"/api/v1/attempts/{attempt_id}", headers=student_headers)
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["is_finished"] is False
    assert body["answers_revealed"] is False

    task = next(t for t in body["tasks"] if t["task_id"] == t1)
    assert task["user_answer"] == "42"
    assert task["key"] is None
    assert task["reference_answer"] is None
    assert task["solve_text"] is None
