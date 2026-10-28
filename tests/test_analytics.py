"""Тесты аналитики: /api/v1/analytics/*"""
from datetime import datetime, timedelta

from tests.conftest import (
    create_assignment,
    create_group,
    get_group_invite_code,
    get_user_id,
)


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
    # Ключи нужны для подсказки «правильный ответ» у квадратиков матрицы.
    assert [t["correct_answer"] for t in body["tasks"]] == ["42", "ABC"]

    sub = body["submissions"][0]
    assert sub["username"] == "student"
    assert sub["score"] == 2.0
    assert sub["is_finished"] is True
    # Оба задания решены верно — статусы доступны учителю по позициям.
    assert sub["statuses"] == {"1": "correct", "2": "correct"}
    # Баллы по позициям нужны диаграммам «средний балл по заданиям».
    assert sub["points"] == {"1": 1.0, "2": 1.0}


async def test_saved_draft_visible_and_auto_finished_for_teacher(
    client, student_headers, teacher_headers, enrolled_assignment
):
    """Сохранённый ответ виден учителю сразу, а после срока попытка закрывается."""
    aid = enrolled_assignment["assignment_id"]
    started = (
        await client.post("/api/v1/attempts/start", json={"assignment_id": aid}, headers=student_headers)
    ).json()
    attempt_id = started["attempt_id"]
    t1 = started["tasks"][0]["task_id"]

    save = await client.put(
        f"/api/v1/attempts/{attempt_id}/answers",
        json={"answers": [{"task_id": t1, "user_answer": "42"}]},
        headers=student_headers,
    )
    assert save.status_code == 200, save.text

    # Учитель видит черновик до завершения попытки.
    before = await client.get(f"/api/v1/analytics/assignments/{aid}", headers=teacher_headers)
    assert before.status_code == 200, before.text
    draft = before.json()["submissions"][0]
    assert draft["is_finished"] is False
    assert draft["answers"] == {"1": "42"}
    assert draft["statuses"] == {"1": "correct"}
    assert draft["points"] == {"1": 1.0}

    # Оценка меняется в аналитике сразу после повторного сохранения ответа.
    save_wrong = await client.put(
        f"/api/v1/attempts/{attempt_id}/answers",
        json={"answers": [{"task_id": t1, "user_answer": "неверно"}]},
        headers=student_headers,
    )
    assert save_wrong.status_code == 200, save_wrong.text
    changed = await client.get(f"/api/v1/analytics/assignments/{aid}", headers=teacher_headers)
    assert changed.json()["submissions"][0]["statuses"] == {"1": "incorrect"}

    save_correct = await client.put(
        f"/api/v1/attempts/{attempt_id}/answers",
        json={"answers": [{"task_id": t1, "user_answer": "42"}]},
        headers=student_headers,
    )
    assert save_correct.status_code == 200, save_correct.text

    # Время окончания прошло — аналитика закрывает попытку и проверяет ответ.
    deadline = datetime.utcnow() - timedelta(minutes=1)
    patched = await client.patch(
        f"/api/v1/assignments/{aid}",
        json={"deadline": deadline.isoformat()},
        headers=teacher_headers,
    )
    assert patched.status_code == 200, patched.text

    after = await client.get(f"/api/v1/analytics/assignments/{aid}", headers=teacher_headers)
    assert after.status_code == 200, after.text
    finished = after.json()["submissions"][0]
    assert finished["is_finished"] is True
    assert finished["score"] == 1.0
    assert finished["statuses"] == {"1": "correct"}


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
    # Новые поля страницы ученика: максимум варианта и время решения.
    attempt = body["attempts"][0]
    assert attempt["max_score"] == 2
    assert attempt["execution_time_minutes"] is not None
    assert body["groups"]
    assert body["groups"][0]["name"] == "11 класс Информатика"
    assert body["average_test_score"] is None  # шкала перевода не задана


async def test_students_analytics_list(client, student_headers, teacher_headers, enrolled_assignment):
    """Сводка по ученикам: попытки, средние баллы, группы и последняя активность."""
    started = (
        await client.post(
            "/api/v1/attempts/start",
            json={"assignment_id": enrolled_assignment["assignment_id"]},
            headers=student_headers,
        )
    ).json()
    t1, t2 = started["tasks"][0]["task_id"], started["tasks"][1]["task_id"]
    submit = await client.post(
        f"/api/v1/attempts/{started['attempt_id']}/submit",
        json={"answers": [{"task_id": t1, "user_answer": "42"}, {"task_id": t2, "user_answer": "ABC"}]},
        headers=student_headers,
    )
    assert submit.status_code == 200, submit.text

    resp = await client.get("/api/v1/analytics/students", headers=teacher_headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["students_count"] == 1
    row = body["students"][0]
    assert row["username"] == "student"
    assert row["attempts_count"] == 1
    assert row["finished_attempts"] == 1
    assert row["variants_count"] == 1
    assert row["average_score"] == 2.0
    assert row["last_score"] == 2.0
    assert row["last_activity"]
    assert row["groups"][0]["id"] == enrolled_assignment["group_id"]

    # Фильтр по своей группе возвращает того же ученика, по чужой — 403.
    own = await client.get(
        f"/api/v1/analytics/students?group_id={enrolled_assignment['group_id']}",
        headers=teacher_headers,
    )
    assert own.status_code == 200, own.text
    assert own.json()["students_count"] == 1

    # Срез по предмету и поиску.
    filtered = await client.get(
        "/api/v1/analytics/students?subject=informatics&search=stud",
        headers=teacher_headers,
    )
    assert filtered.status_code == 200, filtered.text
    assert filtered.json()["students_count"] == 1
    assert filtered.json()["students"][0]["subjects"] == ["informatics"]


async def test_students_analytics_list_isolated_for_other_teacher(
    client, teacher2_headers, enrolled_assignment
):
    """Чужой учитель не видит учеников из чужой группы в сводке."""
    resp = await client.get("/api/v1/analytics/students", headers=teacher2_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["students_count"] == 0

    foreign_group = await client.get(
        f"/api/v1/analytics/students?group_id={enrolled_assignment['group_id']}",
        headers=teacher2_headers,
    )
    assert foreign_group.status_code == 403


async def test_student_tasks_analytics(client, student_headers, teacher_headers, enrolled_assignment):
    """Срез по заданиям ученика: статусы, баллы и доля от максимума."""
    started = (
        await client.post(
            "/api/v1/attempts/start",
            json={"assignment_id": enrolled_assignment["assignment_id"]},
            headers=student_headers,
        )
    ).json()
    t1, t2 = started["tasks"][0]["task_id"], started["tasks"][1]["task_id"]
    submit = await client.post(
        f"/api/v1/attempts/{started['attempt_id']}/submit",
        json={"answers": [{"task_id": t1, "user_answer": "42"}, {"task_id": t2, "user_answer": "wrong"}]},
        headers=student_headers,
    )
    assert submit.status_code == 200, submit.text

    student_id = await get_user_id("student")
    resp = await client.get(
        f"/api/v1/analytics/students/{student_id}/tasks", headers=teacher_headers
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total_answers"] == 2
    assert body["correct_answers"] == 1
    assert body["incorrect_answers"] == 1

    tasks = {item["task_number"]: item for item in body["tasks"]}
    assert tasks[1]["success_rate_percent"] == 100.0
    assert tasks[1]["score_ratio_percent"] == 100.0
    assert tasks[2]["success_rate_percent"] == 0.0
    assert tasks[2]["score_ratio_percent"] == 0.0
    assert tasks[1]["points_max"] == 1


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


async def test_variant_analytics_lists_all_assigned_students(
    client, teacher_headers, enrolled_assignment
):
    """Ученик, который ещё не приступал, всё равно попадает в аналитику по варианту."""
    resp = await client.get(
        f"/api/v1/analytics/variants/{enrolled_assignment['test_template_id']}",
        headers=teacher_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["assigned_count"] == 1
    assert body["submissions_count"] == 0

    sub = body["submissions"][0]
    assert sub["username"] == "student"
    assert sub["has_attempt"] is False
    assert sub["attempt_id"] is None
    assert sub["score"] is None
    assert sub["is_finished"] is False
    assert sub["group_name"]
    assert sub["statuses"] == {}


async def test_variant_analytics_keeps_only_last_attempt(
    client, student_headers, teacher_headers, enrolled_assignment
):
    """Показывается только последняя попытка ученика, а не все."""
    assignment_id = enrolled_assignment["assignment_id"]

    first = (
        await client.post(
            "/api/v1/attempts/start",
            json={"assignment_id": assignment_id},
            headers=student_headers,
        )
    ).json()
    await client.post(
        f"/api/v1/attempts/{first['attempt_id']}/submit",
        json={
            "answers": [
                {"task_id": task["task_id"], "user_answer": "42"}
                for task in first["tasks"]
            ]
        },
        headers=student_headers,
    )

    second = (
        await client.post(
            "/api/v1/attempts/start",
            json={"assignment_id": assignment_id},
            headers=student_headers,
        )
    ).json()
    second_tasks = second["tasks"]
    await client.post(
        f"/api/v1/attempts/{second['attempt_id']}/submit",
        json={
            "answers": [
                {"task_id": second_tasks[0]["task_id"], "user_answer": "42"},
                {"task_id": second_tasks[1]["task_id"], "user_answer": "no"},
            ]
        },
        headers=student_headers,
    )

    resp = await client.get(
        f"/api/v1/analytics/variants/{enrolled_assignment['test_template_id']}",
        headers=teacher_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["submissions_count"] == 1

    sub = body["submissions"][0]
    assert sub["attempts_count"] == 2
    assert sub["attempt_id"] == second["attempt_id"]
    # Балл берётся из последней попытки (1 из 2), а не из первой (2 из 2).
    assert sub["score"] == 1.0


async def test_variant_analytics_filter_by_group(
    client, teacher_headers, auth_headers, make_user, enrolled_assignment
):
    """Фильтр `group_id` оставляет только учеников выбранной группы."""
    second_group = await create_group(client, teacher_headers, name="Вторая группа")
    await create_assignment(
        client, teacher_headers, enrolled_assignment["test_template_id"], second_group
    )

    username, password = await make_user("student2", "studentpass", "student")
    second_headers = await auth_headers(username, password)
    invite = await get_group_invite_code(client, teacher_headers, second_group)
    join = await client.post(
        "/api/v1/groups/join", json={"invite_code": invite}, headers=second_headers
    )
    assert join.status_code == 200, join.text

    all_resp = await client.get(
        f"/api/v1/analytics/variants/{enrolled_assignment['test_template_id']}",
        headers=teacher_headers,
    )
    assert all_resp.json()["assigned_count"] == 2

    filtered = await client.get(
        f"/api/v1/analytics/variants/{enrolled_assignment['test_template_id']}",
        params={"group_id": enrolled_assignment["group_id"]},
        headers=teacher_headers,
    )
    body = filtered.json()
    assert body["assigned_count"] == 1
    assert body["submissions"][0]["group_id"] == enrolled_assignment["group_id"]
    assert body["submissions"][0]["username"] == "student"


async def test_variant_analytics_isolated_for_other_teacher(
    client, teacher2_headers, enrolled_assignment
):
    """Чужой учитель не видит учеников этого варианта."""
    resp = await client.get(
        f"/api/v1/analytics/variants/{enrolled_assignment['test_template_id']}",
        headers=teacher2_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["assigned_count"] == 0


# ------------------------------------------------- доступ к данным ученика
# Правило для учителя: «создал ученика ИЛИ он в моей группе»; админ — любой.


async def _setup_foreign_teacher_attempt(client, teacher2_headers, student_headers, seeded_variant):
    """teacher2 создаёт группу+назначение, ученик вступает и сдаёт попытку."""
    group_id = await create_group(client, teacher2_headers, name="Группа учителя 2")
    assignment_id = await create_assignment(
        client, teacher2_headers, seeded_variant["test_template_id"], group_id
    )
    invite = await get_group_invite_code(client, teacher2_headers, group_id)
    join = await client.post(
        "/api/v1/groups/join", json={"invite_code": invite}, headers=student_headers
    )
    assert join.status_code == 200, join.text
    attempt_id, _ = await _start_and_submit(client, student_headers, assignment_id, None, {})
    return {"group_id": group_id, "assignment_id": assignment_id, "attempt_id": attempt_id}


async def test_teacher_sees_created_student_but_not_foreign(client, teacher_headers, teacher2_headers):
    """Учитель видит созданного им ученика; чужой учитель — нет."""
    created = await client.post(
        "/api/v1/users/",
        json={"username": "own_pupil", "password": "pupilpass", "role": "student"},
        headers=teacher_headers,
    )
    assert created.status_code == 201, created.text
    pupil_id = created.json()["id"]

    mine = await client.get(f"/api/v1/analytics/students/{pupil_id}", headers=teacher_headers)
    assert mine.status_code == 200, mine.text

    foreign = await client.get(f"/api/v1/analytics/students/{pupil_id}", headers=teacher2_headers)
    assert foreign.status_code == 403


async def test_teacher_cannot_view_foreign_student_data(
    client, teacher_headers, teacher2_headers, admin_headers, student_headers, seeded_variant
):
    """Учитель не читает аналитику и попытки чужого ученика (IDOR закрыт)."""
    setup = await _setup_foreign_teacher_attempt(
        client, teacher2_headers, student_headers, seeded_variant
    )
    student_id = await get_user_id("student")
    attempt_id = setup["attempt_id"]

    # Чужой учитель получает 403 во всех точках чтения
    assert (
        await client.get(f"/api/v1/analytics/students/{student_id}", headers=teacher_headers)
    ).status_code == 403
    assert (
        await client.get(f"/api/v1/attempts/{attempt_id}", headers=teacher_headers)
    ).status_code == 403
    assert (
        await client.get(
            f"/api/v1/analytics/attempts/{attempt_id}/details", headers=teacher_headers
        )
    ).status_code == 403

    # Учитель-владелец ученика и админ доступ имеют
    assert (
        await client.get(f"/api/v1/analytics/students/{student_id}", headers=teacher2_headers)
    ).status_code == 200
    assert (
        await client.get(f"/api/v1/attempts/{attempt_id}", headers=teacher2_headers)
    ).status_code == 200
    assert (
        await client.get(
            f"/api/v1/analytics/attempts/{attempt_id}/details", headers=teacher2_headers
        )
    ).status_code == 200
    assert (
        await client.get(f"/api/v1/attempts/{attempt_id}", headers=admin_headers)
    ).status_code == 200


async def test_teacher_sees_group_member_created_by_admin(
    client, admin_headers, teacher_headers, auth_headers
):
    """Ученик создан админом, но состоит в группе учителя — учитель его видит."""
    created = await client.post(
        "/api/v1/users/",
        json={"username": "adm_pupil", "password": "pupilpass", "role": "student"},
        headers=admin_headers,
    )
    assert created.status_code == 201, created.text
    pupil_id = created.json()["id"]
    pupil_headers = await auth_headers("adm_pupil", "pupilpass")

    group_id = await create_group(client, teacher_headers)
    invite = await get_group_invite_code(client, teacher_headers, group_id)
    join = await client.post(
        "/api/v1/groups/join", json={"invite_code": invite}, headers=pupil_headers
    )
    assert join.status_code == 200, join.text

    resp = await client.get(f"/api/v1/analytics/students/{pupil_id}", headers=teacher_headers)
    assert resp.status_code == 200, resp.text


async def test_admin_can_view_group_tasks_statistics(
    client, admin_headers, enrolled_assignment
):
    """Админ имеет доступ к срезу по заданиям любой группы."""
    resp = await client.get(
        f"/api/v1/analytics/groups/{enrolled_assignment['group_id']}/tasks-stats",
        headers=admin_headers,
    )
    assert resp.status_code == 200, resp.text
