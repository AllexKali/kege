"""Тесты аналитики: /api/v1/analytics/*"""
from datetime import datetime, timedelta
from types import SimpleNamespace
import uuid

from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.models.models import (
    Assignment,
    Role,
    StudentAnswer,
    Task,
    TestAttempt,
    TestTemplate,
    TestTemplateTask,
    User,
    group_students,
)
from app.services.analytics import answer_has_content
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


async def test_legacy_variant_analytics_returns_all_rows_over_50(
    client, teacher_headers, enrolled_assignment
):
    """Legacy /analytics/variants/{id} не теряет строки после 50-й."""
    template_id = enrolled_assignment["test_template_id"]
    group_id = enrolled_assignment["group_id"]
    async with AsyncSessionLocal() as session:
        role = (
            await session.execute(select(Role).where(Role.name == "student"))
        ).scalar_one()
        for index in range(55):
            user = User(
                username=f"legacy_student_{index}",
                password_hash="x",
                is_active=True,
            )
            user.roles.append(role)
            session.add(user)
            await session.flush()
            await session.execute(
                group_students.insert().values(
                    group_id=group_id,
                    student_id=user.id,
                    joined_at=datetime.utcnow(),
                )
            )
        await session.commit()

    legacy = await client.get(
        f"/api/v1/analytics/variants/{template_id}", headers=teacher_headers
    )
    assert legacy.status_code == 200, legacy.text
    body = legacy.json()
    assert body["assigned_count"] == 56
    assert len(body["submissions"]) == 56
    assert "pagination" not in body

    overview = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        headers=teacher_headers,
    )
    assert overview.status_code == 200, overview.text
    overview_body = overview.json()
    assert overview_body["pagination"]["total_rows"] == 56
    assert overview_body["pagination"]["page_size"] == 50
    assert len(overview_body["submissions"]) == 50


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


# ------------------------------------------------------- ТЗ №3, этап 1 (analytics)


async def _individual_assignment(client, headers, template_id, student_id: str) -> int:
    resp = await client.post(
        "/api/v1/assignments/",
        json={"test_template_id": template_id, "student_id": student_id},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def _two_finished_attempts(client, headers, assignment_id, tasks):
    scores = []
    for answers in (["42", "ABC"], ["no", "ABC"]):
        started = (
            await client.post(
                "/api/v1/attempts/start",
                json={"assignment_id": assignment_id},
                headers=headers,
            )
        ).json()
        payload = [
            {"task_id": t["task_id"], "user_answer": answers[i]}
            for i, t in enumerate(started["tasks"][:2])
        ]
        resp = await client.post(
            f"/api/v1/attempts/{started['attempt_id']}/submit",
            json={"answers": payload},
            headers=headers,
        )
        assert resp.status_code == 200, resp.text
        scores.append((started["attempt_id"], started["tasks"]))
    return scores


async def test_variant_overview_contract_and_filters(
    client, teacher_headers, admin_headers, make_user, auth_headers, enrolled_assignment
):
    """Новый контракт: контекст, KPI, матрица, сложность, распределение, пагинация."""
    template_id = enrolled_assignment["test_template_id"]
    student_id = await get_user_id("student")

    # Индивидуальное назначение тому же ученику, который состоит в группе.
    individual_id = await _individual_assignment(
        client, teacher_headers, template_id, student_id
    )

    resp = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        params={"assignment_id": individual_id},
        headers=teacher_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["context"]["assignment_id"] == individual_id
    assert body["context"]["variant_title"]
    assert body["attempt_rule"] == "last_finished"
    assert body["best_by_task"] is False
    assert body["denominator"]["students_count"] == 1
    assert body["funnel"]["assigned"]["count"] == 1
    assert body["funnel"]["assigned"]["total"] == 1
    assert body["funnel"]["started"]["total"] == 1
    assert body["funnel"]["finished"]["count"] == 0
    assert body["matrix"]["tasks"][0]["number"] == 1
    assert body["matrix"]["tasks"][0]["correct_answer"] == body["tasks"][0]["correct_answer"]
    assert len(body["matrix"]["students"]) == 1
    assert body["matrix"]["students"][0]["total_tasks_count"] == len(body["matrix"]["tasks"])
    answered_cells = sum(
        1
        for cell in body["matrix"]["cells"][body["matrix"]["students"][0]["key"]].values()
        if cell["status"] != "no_answer"
    )
    assert body["matrix"]["students"][0]["solved_count"] == answered_cells
    assert len(body["matrix"]["cells"]) == 1
    assert body["distribution"]["total_finished"] == 0
    assert body["pagination"] == {
        "page": 1,
        "page_size": 50,
        "total_rows": 1,
        "total_pages": 1,
    }
    assert set(body["tasks"][0]) >= {
        "order", "number", "max_points", "earned_points", "max_points_total",
        "raw_score_percent", "correct_count", "partial_count", "incorrect_count",
        "no_answer_count", "pending_count", "mastery_percent",
    }
    assert body["tasks"][0]["raw_score_percent"] is None
    assert body["tasks"][0]["mastery_percent"] is None

    # "Без группы": индивидуальное назначение включается, хотя ученик в группе.
    no_group = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        params={"without_group": "true"},
        headers=teacher_headers,
    )
    assert no_group.status_code == 200, no_group.text
    assert no_group.json()["denominator"]["students_count"] == 1
    assert no_group.json()["submissions"][0]["assignment_id"] == individual_id

    # Групповое назначение по-прежнему отделяется от индивидуального.
    in_group = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        params={"group_id": enrolled_assignment["group_id"]},
        headers=teacher_headers,
    )
    assert in_group.json()["submissions"][0]["assignment_id"] == enrolled_assignment["assignment_id"]

    # Выбранные ученики + лимиты.
    selected = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        params={"student_ids": student_id},
        headers=teacher_headers,
    )
    assert selected.status_code == 200, selected.text
    assert selected.json()["context"]["student_ids"] == [student_id]
    assert selected.json()["denominator"]["students_count"] == 2  # обе цели одного ученика

    too_big = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        params={"page_size": 201},
        headers=teacher_headers,
    )
    assert too_big.status_code == 422

    paged = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        params={"page": 2, "page_size": 1},
        headers=teacher_headers,
    )
    assert paged.json()["pagination"]["total_pages"] == 2
    assert len(paged.json()["students"]) == 1


async def test_variant_overview_attempt_rules_best_by_task_and_pending(
    client, student_headers, teacher_headers, enrolled_assignment
):
    """Все правила выбора попыток, best_by_task без attempt_id и pending вне знаменателя."""
    assignment_id = enrolled_assignment["assignment_id"]
    template_id = enrolled_assignment["test_template_id"]
    attempts = await _two_finished_attempts(
        client, student_headers, assignment_id, enrolled_assignment["tasks"]
    )
    first_id, second_id = attempts[0][0], attempts[1][0]

    async def overview(params):
        resp = await client.get(
            f"/api/v1/analytics/variants/{template_id}/overview",
            params=params,
            headers=teacher_headers,
        )
        assert resp.status_code == 200, resp.text
        return resp.json()

    last = await overview({"attempt_rule": "last_finished"})
    assert last["submissions"][0]["attempt_id"] == str(second_id)
    assert last["submissions"][0]["score"] == 1.0
    assert last["submissions"][0]["attempts_count"] == 2
    assert last["submissions"][0]["period_attempts_count"] == 2
    assert last["submissions"][0]["selected_attempts_count"] == 1
    assert last["denominator"]["attempts_count"] == 2
    assert last["denominator"]["period_attempts_count"] == 2
    assert last["denominator"]["selected_attempts_count"] == 1

    first = await overview({"attempt_rule": "first_finished"})
    assert first["submissions"][0]["attempt_id"] == str(first_id)
    assert first["submissions"][0]["score"] == 2.0

    best = await overview({"attempt_rule": "best_finished"})
    assert best["submissions"][0]["attempt_id"] == str(first_id)
    assert best["submissions"][0]["score"] == 2.0

    all_rows = await overview({"attempt_rule": "all"})
    assert all_rows["pagination"]["total_rows"] == 2
    assert {r["attempt_id"] for r in all_rows["students"]} == {str(first_id), str(second_id)}
    assert all_rows["distribution"]["total_finished"] == 2
    assert all(r["attempts_count"] == 1 for r in all_rows["students"])
    assert all(r["period_attempts_count"] == 2 for r in all_rows["students"])
    assert all(r["selected_attempts_count"] == 1 for r in all_rows["students"])
    assert all(r["all_time_attempts_count"] == 2 for r in all_rows["students"])
    assert all_rows["denominator"]["attempts_count"] == 2
    assert all_rows["denominator"]["period_attempts_count"] == 2
    assert all_rows["denominator"]["selected_attempts_count"] == 2
    assert all_rows["denominator"]["attempts_all_time_count"] == 2

    best_tasks = await overview({"best_by_task": "true"})
    assert best_tasks["best_by_task"] is True
    assert best_tasks["submissions"][0]["attempt_id"] is None
    assert best_tasks["submissions"][0]["period_attempts_count"] == 2
    assert best_tasks["submissions"][0]["selected_attempts_count"] == 2
    assert best_tasks["denominator"]["selected_attempts_count"] == 2
    assert best_tasks["pagination"]["total_rows"] == 1
    cells = best_tasks["matrix"]["cells"]
    row_key = next(iter(cells))
    assert cells[row_key]["1"]["points"] == 1.0
    assert cells[row_key]["2"]["points"] == 1.0
    assert cells[row_key]["1"]["attempt_id"] is None

    # Pending-ответ второй попытки по заданию 1 не попадает в graded-знаменатель.
    async with AsyncSessionLocal() as session:
        task_id = attempts[0][1][0]["task_id"]
        result = await session.execute(
            select(StudentAnswer).where(
                StudentAnswer.attempt_id == second_id,
                StudentAnswer.task_id == task_id,
            )
        )
        answer = result.scalar_one()
        answer.status = "на_проверке"
        answer.points = 0
        await session.commit()

    pending = await overview({"attempt_rule": "last_finished"})
    assert pending["submissions"][0]["status"] == "pending_review"
    task_one = next(t for t in pending["tasks"] if t["number"] == 1)
    assert task_one["pending_count"] == 1
    # Оценённым осталось только задание 2 первой/второй попытки (1 баланс).
    assert task_one["earned_points"] == 0
    assert task_one["max_points_total"] == 0
    assert task_one["raw_score_percent"] is None
    task_two = next(t for t in pending["tasks"] if t["number"] == 2)
    assert task_two["max_points_total"] == 1
    assert task_two["raw_score_percent"] == 100.0


async def test_variant_overview_selected_students_idor_and_status_filter(
    client, teacher_headers, admin_headers, make_user, enrolled_assignment
):
    """Чужой ученик по student_ids → 403; админ видит; status-фильтр работает."""
    template_id = enrolled_assignment["test_template_id"]
    await make_user("outsider", "outsiderpass", "student")
    outsider_id = await get_user_id("outsider")

    forbidden = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        params={"student_ids": outsider_id},
        headers=teacher_headers,
    )
    assert forbidden.status_code == 403

    as_admin = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        params={"student_ids": outsider_id},
        headers=admin_headers,
    )
    assert as_admin.status_code == 200, as_admin.text
    assert as_admin.json()["denominator"]["students_count"] == 0

    not_started = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        params={"status": "not_started"},
        headers=teacher_headers,
    )
    assert not_started.status_code == 200
    assert not_started.json()["denominator"]["students_count"] == 1

    finished_only = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        params={"status": "finished", "date_from": "2020-01-01", "date_to": "2030-01-01"},
        headers=teacher_headers,
    )
    assert finished_only.status_code == 200
    assert finished_only.json()["pagination"]["total_rows"] == 0
    assert finished_only.json()["context"]["date_from"] == "2020-01-01"


async def test_legacy_group_tasks_stats_compatible_with_new_params(
    client, student_headers, teacher_headers, enrolled_assignment
):
    """Legacy-форма ответа сохранена, новые параметры опциональны."""
    assigned = await client.get(
        f"/api/v1/analytics/groups/{enrolled_assignment['group_id']}/tasks-stats",
        headers=teacher_headers,
    )
    assert assigned.status_code == 200
    body = assigned.json()
    assert body["group_id"] == enrolled_assignment["group_id"]
    assert body["tasks_statistics"] == []

    started = (
        await client.post(
            "/api/v1/attempts/start",
            json={"assignment_id": enrolled_assignment["assignment_id"]},
            headers=student_headers,
        )
    ).json()
    answers_map = {
        str(started["tasks"][0]["task_id"]): "42",
        str(started["tasks"][1]["task_id"]): "no",
    }
    submitted = await client.post(
        f"/api/v1/attempts/{started['attempt_id']}/submit",
        json={
            "answers": [
                {
                    "task_id": t["task_id"],
                    "user_answer": answers_map.get(str(t["task_id"]), ""),
                }
                for t in started["tasks"]
            ]
        },
        headers=student_headers,
    )
    assert submitted.status_code == 200, submitted.text

    legacy = await client.get(
        f"/api/v1/analytics/groups/{enrolled_assignment['group_id']}/tasks-stats",
        headers=teacher_headers,
    )
    stats = {s["task_number"]: s for s in legacy.json()["tasks_statistics"]}
    assert stats[1]["success_rate_percent"] == 100.0
    assert stats[2]["success_rate_percent"] == 0.0
    assert set(stats[1]) >= {
        "subject", "task_number", "total_answers", "correct_answers",
        "success_rate_percent", "points_earned", "points_max", "score_ratio_percent",
    }

    with_rule = await client.get(
        f"/api/v1/analytics/groups/{enrolled_assignment['group_id']}/tasks-stats",
        params={
            "attempt_rule": "last_finished",
            "date_from": "2020-01-01",
            "date_to": "2030-01-01",
        },
        headers=teacher_headers,
    )
    assert with_rule.status_code == 200, with_rule.text
    assert with_rule.json()["attempt_rule"] == "last_finished"
    assert with_rule.json()["tasks_statistics"]

    invalid = await client.get(
        f"/api/v1/analytics/groups/{enrolled_assignment['group_id']}/tasks-stats",
        params={"attempt_rule": "unknown"},
        headers=teacher_headers,
    )
    assert invalid.status_code == 422


async def _update_answer(attempt_id: str, task_id: str, **values) -> None:
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(StudentAnswer).where(
                StudentAnswer.attempt_id == attempt_id,
                StudentAnswer.task_id == task_id,
            )
        )
        answer = result.scalar_one()
        for key, value in values.items():
            setattr(answer, key, value)
        await session.commit()


def test_answer_has_content_variants():
    """file/code/comment/payload/attachments/баллы считаются ответом, пустой payload — нет."""
    blank = SimpleNamespace(
        user_answer="", code=None, comment=None, payload={},
        points=0.0, is_correct=False, status="incorrect",
    )
    assert answer_has_content(blank) is False
    assert answer_has_content(SimpleNamespace(**{**vars(blank), "payload": {"selected": []}})) is False
    assert answer_has_content(blank, has_attachments=True) is True
    assert answer_has_content(SimpleNamespace(**{**vars(blank), "code": "print(1)"})) is True
    assert answer_has_content(SimpleNamespace(**{**vars(blank), "comment": "см. фото"})) is True
    assert answer_has_content(SimpleNamespace(**{**vars(blank), "payload": {"selected": ["A"]}})) is True
    assert answer_has_content(SimpleNamespace(**{**vars(blank), "points": 1.0})) is True
    assert answer_has_content(SimpleNamespace(**{**vars(blank), "is_correct": True})) is True


async def test_variant_overview_code_comment_only_not_no_answer(
    client, student_headers, teacher_headers, enrolled_assignment
):
    """Ответ только кодом/комментарием не превращается в no_answer."""
    assignment_id = enrolled_assignment["assignment_id"]
    template_id = enrolled_assignment["test_template_id"]
    started = (
        await client.post(
            "/api/v1/attempts/start",
            json={"assignment_id": assignment_id},
            headers=student_headers,
        )
    ).json()
    attempt_id = started["attempt_id"]
    t1, t2 = started["tasks"][0]["task_id"], started["tasks"][1]["task_id"]
    submit = await client.post(
        f"/api/v1/attempts/{attempt_id}/submit",
        json={
            "answers": [
                {"task_id": t1, "user_answer": "wrong"},
                {"task_id": t2, "user_answer": "wrong"},
            ]
        },
        headers=student_headers,
    )
    assert submit.status_code == 200, submit.text

    await _update_answer(attempt_id, t1, user_answer="", code="print(42)")
    await _update_answer(attempt_id, t2, user_answer="", payload={}, comment="см. фото")

    resp = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        headers=teacher_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    cells = body["submissions"][0]["cells"]
    assert cells["1"]["status"] == "incorrect"
    assert cells["2"]["status"] == "incorrect"
    assert all(t["no_answer_count"] == 0 for t in body["tasks"])


async def test_variant_overview_pending_best_by_task_denominator(
    client, student_headers, teacher_headers, enrolled_assignment
):
    """best_by_task: pending вне graded-знаменателя, raw и distribution по graded."""
    assignment_id = enrolled_assignment["assignment_id"]
    template_id = enrolled_assignment["test_template_id"]
    started = (
        await client.post(
            "/api/v1/attempts/start",
            json={"assignment_id": assignment_id},
            headers=student_headers,
        )
    ).json()
    attempt_id = started["attempt_id"]
    t1, t2 = started["tasks"][0]["task_id"], started["tasks"][1]["task_id"]
    submit = await client.post(
        f"/api/v1/attempts/{attempt_id}/submit",
        json={
            "answers": [
                {"task_id": t1, "user_answer": "42"},
                {"task_id": t2, "user_answer": "ABC"},
            ]
        },
        headers=student_headers,
    )
    assert submit.status_code == 200, submit.text

    await _update_answer(
        attempt_id, t1, status="на_проверке", points=0.0, is_correct=False,
    )

    async with AsyncSessionLocal() as session:
        before_attempts = len((await session.execute(select(TestAttempt.id))).scalars().all())

    resp = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        params={"best_by_task": "true"},
        headers=teacher_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    submission = body["submissions"][0]
    assert submission["attempt_id"] is None
    assert submission["score"] == 1.0
    assert submission["graded_max_score"] == 1.0
    assert submission["raw_score_percent"] == 100.0
    task1 = next(t for t in body["tasks"] if t["number"] == 1)
    task2 = next(t for t in body["tasks"] if t["number"] == 2)
    assert task1["pending_count"] == 1
    assert task1["max_points_total"] == 0
    assert task1["raw_score_percent"] is None
    assert task2["max_points_total"] == 1
    assert task2["raw_score_percent"] == 100.0
    assert body["distribution"]["total_finished"] == 1
    assert body["distribution"]["primary"] == [{"bucket": "1", "count": 1, "total": 1}]

    async with AsyncSessionLocal() as session:
        after_attempts = len((await session.execute(select(TestAttempt.id))).scalars().all())
    assert after_attempts == before_attempts


async def test_variant_overview_counts_respect_period(
    client, student_headers, teacher_headers, enrolled_assignment
):
    """attempts_count/has_attempt/submissions_count согласованы с периодом; all_time отдельно."""
    assignment_id = enrolled_assignment["assignment_id"]
    template_id = enrolled_assignment["test_template_id"]
    started = (
        await client.post(
            "/api/v1/attempts/start",
            json={"assignment_id": assignment_id},
            headers=student_headers,
        )
    ).json()
    submit = await client.post(
        f"/api/v1/attempts/{started['attempt_id']}/submit",
        json={"answers": [{"task_id": started["tasks"][0]["task_id"], "user_answer": "42"}]},
        headers=student_headers,
    )
    assert submit.status_code == 200, submit.text

    outside = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        params={"date_from": "2099-01-01", "date_to": "2099-12-31"},
        headers=teacher_headers,
    )
    assert outside.status_code == 200, outside.text
    row = outside.json()["submissions"][0]
    assert row["status"] == "not_started"
    assert row["has_attempt"] is False
    assert row["attempts_count"] == 0
    assert row["period_attempts_count"] == 0
    assert row["selected_attempts_count"] == 0
    assert row["all_time_attempts_count"] == 1
    assert outside.json()["submissions_count"] == 0
    assert outside.json()["denominator"]["period_attempts_count"] == 0
    assert outside.json()["denominator"]["selected_attempts_count"] == 0

    inside = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        headers=teacher_headers,
    )
    assert inside.status_code == 200, inside.text
    row = inside.json()["submissions"][0]
    assert row["has_attempt"] is True
    assert row["attempts_count"] == 1
    assert row["period_attempts_count"] == 1
    assert row["selected_attempts_count"] == 1
    assert row["all_time_attempts_count"] == 1
    assert inside.json()["submissions_count"] == 1
    assert inside.json()["denominator"]["period_attempts_count"] == 1
    assert inside.json()["denominator"]["selected_attempts_count"] == 1


async def test_variant_legacy_default_mode_all_and_overview_control(
    client, teacher_headers, enrolled_assignment
):
    """Legacy /variants/{id} без mode видит trainer; /overview по умолчанию control."""
    template_id = enrolled_assignment["test_template_id"]
    trainer = await client.post(
        "/api/v1/assignments/",
        json={
            "test_template_id": template_id,
            "group_id": enrolled_assignment["group_id"],
            "mode": "trainer",
        },
        headers=teacher_headers,
    )
    assert trainer.status_code == 201, trainer.text

    legacy = await client.get(
        f"/api/v1/analytics/variants/{template_id}",
        headers=teacher_headers,
    )
    assert legacy.status_code == 200, legacy.text
    legacy_modes = {row["mode"] for row in legacy.json()["submissions"]}
    assert "trainer" in legacy_modes
    assert "exam" in legacy_modes

    overview = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        headers=teacher_headers,
    )
    assert overview.status_code == 200, overview.text
    overview_modes = {row["mode"] for row in overview.json()["submissions"]}
    assert overview_modes == {"exam"}


async def test_empty_pending_and_whitespace_payload_ignored_everywhere(
    client, student_headers, teacher_headers, enrolled_assignment
):
    """Пустой pending/пробельный payload не считается содержимым ни в одном endpoint."""
    assignment_id = enrolled_assignment["assignment_id"]
    template_id = enrolled_assignment["test_template_id"]
    started = (
        await client.post(
            "/api/v1/attempts/start",
            json={"assignment_id": assignment_id},
            headers=student_headers,
        )
    ).json()
    attempt_id = started["attempt_id"]
    task_id = started["tasks"][0]["task_id"]
    submit = await client.post(
        f"/api/v1/attempts/{attempt_id}/submit",
        json={"answers": [{"task_id": task_id, "user_answer": "42"}]},
        headers=student_headers,
    )
    assert submit.status_code == 200, submit.text
    await _update_answer(
        attempt_id,
        task_id,
        user_answer="",
        code=None,
        comment=None,
        payload={"selected": ["   "]},
        status="на_проверке",
        points=0.0,
        is_correct=False,
    )

    overview = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        headers=teacher_headers,
    )
    assert overview.status_code == 200, overview.text
    body = overview.json()
    assert body["students"][0]["status"] != "pending_review"
    assert body["students"][0]["pending_count"] == 0
    task_meta = next(t for t in body["tasks"] if t["number"] == 1)
    assert task_meta["pending_count"] == 0
    assert task_meta["no_answer_count"] == 1

    stats = await client.get(
        f"/api/v1/analytics/groups/{enrolled_assignment['group_id']}/tasks-stats",
        headers=teacher_headers,
    )
    assert stats.status_code == 200, stats.text
    assert stats.json()["tasks_statistics"] == []

    student_id = await get_user_id("student")
    mastery = await client.get(
        "/api/v1/analytics/task-mastery",
        params={"subject": "informatics", "scope": "student", "student_id": student_id},
        headers=teacher_headers,
    )
    assert mastery.status_code == 200, mastery.text
    assert mastery.json()["numbers"] == []


async def test_group_tasks_stats_pending_only_not_zero(
    client, student_headers, teacher_headers, enrolled_assignment
):
    """Pending-only tasks-stats не показывает 0%, отдаёт pending_count отдельно."""
    started = (
        await client.post(
            "/api/v1/attempts/start",
            json={"assignment_id": enrolled_assignment["assignment_id"]},
            headers=student_headers,
        )
    ).json()
    t1 = started["tasks"][0]["task_id"]
    submit = await client.post(
        f"/api/v1/attempts/{started['attempt_id']}/submit",
        json={"answers": [{"task_id": t1, "user_answer": "42"}]},
        headers=student_headers,
    )
    assert submit.status_code == 200, submit.text
    await _update_answer(
        started["attempt_id"], t1, status="на_проверке", points=0.0, is_correct=False,
    )

    resp = await client.get(
        f"/api/v1/analytics/groups/{enrolled_assignment['group_id']}/tasks-stats",
        headers=teacher_headers,
    )
    assert resp.status_code == 200, resp.text
    stats = {item["task_number"]: item for item in resp.json()["tasks_statistics"]}
    assert stats[1]["total_answers"] == 0
    assert stats[1]["pending_count"] == 1
    assert stats[1]["success_rate_percent"] is None
    assert stats[1]["score_ratio_percent"] is None


async def test_variant_overview_variant_access_and_date_validation(
    client, admin_headers, teacher_headers, teacher2_headers, seeded_variant, enrolled_assignment
):
    """Доступ к варианту проверяется до выдачи correct_answer; date_from <= date_to."""
    private_import = await client.post("/api/v1/tasks/import/999", headers=admin_headers)
    assert private_import.status_code == 201, private_import.text
    private_template_id = private_import.json()["test_template_id"]

    forbidden = await client.get(
        f"/api/v1/analytics/variants/{private_template_id}/overview",
        headers=teacher2_headers,
    )
    assert forbidden.status_code == 403

    as_admin = await client.get(
        f"/api/v1/analytics/variants/{private_template_id}/overview",
        headers=admin_headers,
    )
    assert as_admin.status_code == 200, as_admin.text

    bad_overview = await client.get(
        f"/api/v1/analytics/variants/{private_template_id}/overview",
        params={"date_from": "2026-02-01", "date_to": "2026-01-01"},
        headers=admin_headers,
    )
    assert bad_overview.status_code == 422

    bad_legacy = await client.get(
        f"/api/v1/analytics/groups/{enrolled_assignment['group_id']}/tasks-stats",
        params={"date_from": "2026-02-01", "date_to": "2026-01-01"},
        headers=teacher_headers,
    )
    assert bad_legacy.status_code == 422


async def test_variant_overview_normal_row_graded_denominator_excludes_pending(
    client, student_headers, teacher_headers, enrolled_assignment
):
    """Обычная строка: raw/graded_max/distribution по graded-ячейкам, pending отдельно."""
    assignment_id = enrolled_assignment["assignment_id"]
    template_id = enrolled_assignment["test_template_id"]
    started = (
        await client.post(
            "/api/v1/attempts/start",
            json={"assignment_id": assignment_id},
            headers=student_headers,
        )
    ).json()
    attempt_id = started["attempt_id"]
    t1, t2 = started["tasks"][0]["task_id"], started["tasks"][1]["task_id"]
    submit = await client.post(
        f"/api/v1/attempts/{attempt_id}/submit",
        json={
            "answers": [
                {"task_id": t1, "user_answer": "42"},
                {"task_id": t2, "user_answer": "ABC"},
            ]
        },
        headers=student_headers,
    )
    assert submit.status_code == 200, submit.text
    await _update_answer(attempt_id, t1, status="на_проверке", points=0.0, is_correct=False)

    resp = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        headers=teacher_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    row = body["students"][0]
    assert row["status"] == "pending_review"
    assert row["score"] == 1.0
    assert row["graded_max_score"] == 1.0
    assert row["raw_score_percent"] == 100.0
    assert row["pending_count"] == 1
    assert row["max_score"] == 2
    assert body["distribution"]["total_finished"] == 1
    assert body["distribution"]["primary"] == [{"bucket": "1", "count": 1, "total": 1}]
    assert body["funnel"]["pending_review"] == {"count": 1, "total": 1}
    assert body["funnel"]["reviewed"] == {"count": 0, "total": 1}

    await _update_answer(attempt_id, t2, status="на_проверке", points=0.0, is_correct=False)
    all_pending = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        headers=teacher_headers,
    )
    assert all_pending.status_code == 200, all_pending.text
    body = all_pending.json()
    row = body["students"][0]
    assert row["score"] is None
    assert row["graded_max_score"] is None
    assert row["raw_score_percent"] is None
    assert row["status"] == "pending_review"
    assert body["distribution"]["total_finished"] == 0
    assert body["funnel"]["pending_review"] == {"count": 1, "total": 1}
    assert body["funnel"]["reviewed"] == {"count": 0, "total": 1}


async def test_variant_overview_funnel_all_and_best_by_task_pending_in_other_attempt(
    client, student_headers, teacher_headers, enrolled_assignment
):
    """Pending в другой завершённой попытке учитывается в funnel для all/best_by_task."""
    assignment_id = enrolled_assignment["assignment_id"]
    template_id = enrolled_assignment["test_template_id"]
    first = (
        await client.post(
            "/api/v1/attempts/start",
            json={"assignment_id": assignment_id},
            headers=student_headers,
        )
    ).json()
    first_id = first["attempt_id"]
    t1, t2 = first["tasks"][0]["task_id"], first["tasks"][1]["task_id"]
    assert (
        await client.post(
            f"/api/v1/attempts/{first_id}/submit",
            json={
                "answers": [
                    {"task_id": t1, "user_answer": "42"},
                    {"task_id": t2, "user_answer": "ABC"},
                ]
            },
            headers=student_headers,
        )
    ).status_code == 200
    second = (
        await client.post(
            "/api/v1/attempts/start",
            json={"assignment_id": assignment_id},
            headers=student_headers,
        )
    ).json()
    second_id = second["attempt_id"]
    assert (
        await client.post(
            f"/api/v1/attempts/{second_id}/submit",
            json={"answers": [{"task_id": t2, "user_answer": "ABC"}]},
            headers=student_headers,
        )
    ).status_code == 200
    await _update_answer(first_id, t1, status="на_проверке", points=0.0, is_correct=False)

    async def overview(params):
        resp = await client.get(
            f"/api/v1/analytics/variants/{template_id}/overview",
            params=params,
            headers=teacher_headers,
        )
        assert resp.status_code == 200, resp.text
        return resp.json()

    all_rows = await overview({"attempt_rule": "all"})
    assert all_rows["funnel"]["pending_review"] == {"count": 1, "total": 2}
    assert all_rows["funnel"]["reviewed"] == {"count": 1, "total": 2}
    assert all_rows["funnel"]["finished"] == {"count": 1, "total": 1}

    best = await overview({"best_by_task": "true"})
    assert best["students"][0]["status"] == "pending_review"
    assert best["funnel"]["pending_review"] == {"count": 1, "total": 1}
    assert best["funnel"]["reviewed"] == {"count": 0, "total": 1}


async def test_variant_overview_best_by_task_pending_separate_from_graded(
    client, student_headers, teacher_headers, enrolled_assignment
):
    """best_by_task: pending из другой попытки не теряется при наличии graded."""
    assignment_id = enrolled_assignment["assignment_id"]
    template_id = enrolled_assignment["test_template_id"]
    first = (
        await client.post(
            "/api/v1/attempts/start",
            json={"assignment_id": assignment_id},
            headers=student_headers,
        )
    ).json()
    first_id = first["attempt_id"]
    t1, t2 = first["tasks"][0]["task_id"], first["tasks"][1]["task_id"]
    assert (
        await client.post(
            f"/api/v1/attempts/{first_id}/submit",
            json={
                "answers": [
                    {"task_id": t1, "user_answer": "42"},
                    {"task_id": t2, "user_answer": "ABC"},
                ]
            },
            headers=student_headers,
        )
    ).status_code == 200
    second = (
        await client.post(
            "/api/v1/attempts/start",
            json={"assignment_id": assignment_id},
            headers=student_headers,
        )
    ).json()
    second_id = second["attempt_id"]
    assert (
        await client.post(
            f"/api/v1/attempts/{second_id}/submit",
            json={"answers": [{"task_id": t1, "user_answer": "42"}]},
            headers=student_headers,
        )
    ).status_code == 200
    await _update_answer(second_id, t1, status="на_проверке", points=0.0, is_correct=False)

    resp = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        params={"best_by_task": "true"},
        headers=teacher_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    row = body["students"][0]
    assert row["status"] == "pending_review"
    assert row["result_status"] == "pending_review"
    assert row["pending_count"] == 1
    assert body["funnel"]["pending_review"] == {"count": 1, "total": 1}
    assert body["funnel"]["reviewed"] == {"count": 0, "total": 1}
    task_one = next(t for t in body["tasks"] if t["number"] == 1)
    assert task_one["pending_count"] == 1
    assert task_one["correct_count"] == 1
    assert task_one["max_points_total"] == 1
    assert task_one["raw_score_percent"] == 100.0
    cell = next(iter(body["matrix"]["cells"].values()))["1"]
    assert cell["status"] == "correct"
    assert cell["points"] == 1.0


async def test_variant_overview_finished_then_in_progress_separates_result_and_live(
    client, student_headers, teacher_headers, enrolled_assignment
):
    """Старая завершённая + новая in_progress: live in_progress, результат по завершённой."""
    assignment_id = enrolled_assignment["assignment_id"]
    template_id = enrolled_assignment["test_template_id"]
    finished = (
        await client.post(
            "/api/v1/attempts/start",
            json={"assignment_id": assignment_id},
            headers=student_headers,
        )
    ).json()
    finished_id = finished["attempt_id"]
    t1, t2 = finished["tasks"][0]["task_id"], finished["tasks"][1]["task_id"]
    assert (
        await client.post(
            f"/api/v1/attempts/{finished_id}/submit",
            json={
                "answers": [
                    {"task_id": t1, "user_answer": "42"},
                    {"task_id": t2, "user_answer": "ABC"},
                ]
            },
            headers=student_headers,
        )
    ).status_code == 200
    live = (
        await client.post(
            "/api/v1/attempts/start",
            json={"assignment_id": assignment_id},
            headers=student_headers,
        )
    ).json()
    live_id = live["attempt_id"]

    resp = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        headers=teacher_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    row = body["students"][0]
    assert row["status"] == "in_progress"
    assert row["live_status"] == "in_progress"
    assert row["result_status"] == "finished"
    assert row["attempt_id"] == finished_id
    assert row["live_attempt_id"] == live_id
    assert row["score"] == 2.0
    assert row["raw_score_percent"] == 100.0
    assert body["submissions"][0]["cells"]["1"]["status"] == "correct"
    assert body["submissions"][0]["is_finished"] is True
    assert body["funnel"]["in_progress"] == {"count": 1, "total": 1}
    assert body["funnel"]["started"] == {"count": 1, "total": 1}
    assert body["funnel"]["finished"] == {"count": 1, "total": 1}
    # Live-черновик не добавляет строку в расчёт метрик: учитывается выбранная завершённая попытка.
    assert body["denominator"]["rows_count"] == 1
    assert body["denominator"]["metrics_rows_count"] == 1

    in_progress = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        params={"status": "in_progress"},
        headers=teacher_headers,
    )
    assert in_progress.status_code == 200, in_progress.text
    assert in_progress.json()["pagination"]["total_rows"] == 1
    assert in_progress.json()["students"][0]["attempt_id"] == finished_id


async def test_variant_overview_in_progress_only_draft_does_not_affect_metrics(
    client, student_headers, teacher_headers, enrolled_assignment
):
    """Черновик без завершённых попыток: live-ячейки/статусы есть, метрики пусты."""
    assignment_id = enrolled_assignment["assignment_id"]
    template_id = enrolled_assignment["test_template_id"]
    started = (
        await client.post(
            "/api/v1/attempts/start",
            json={"assignment_id": assignment_id},
            headers=student_headers,
        )
    ).json()
    draft_id = started["attempt_id"]
    t1 = started["tasks"][0]["task_id"]
    save = await client.put(
        f"/api/v1/attempts/{draft_id}/answers",
        json={"answers": [{"task_id": t1, "user_answer": "42"}]},
        headers=student_headers,
    )
    assert save.status_code == 200, save.text

    resp = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        headers=teacher_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    row = body["students"][0]
    assert row["status"] == "in_progress"
    assert row["result_status"] == "in_progress"
    assert row["live_status"] == "in_progress"
    assert row["attempt_id"] == draft_id
    assert row["live_attempt_id"] == draft_id
    assert row["latest_attempt_mode"] == "exam"
    assert row["latest_is_finished"] is False
    assert row["latest_is_draft"] is True
    assert row["latest_is_live_only"] is True
    assert row["latest_stat_eligible"] is False
    assert row["score"] is None
    assert row["pending_count"] == 0
    assert body["submissions"][0]["is_finished"] is False
    assert body["submissions"][0]["latest_is_live_only"] is True
    assert body["submissions"][0]["latest_stat_eligible"] is False
    assert body["matrix"]["students"][0]["latest_is_live_only"] is True
    assert body["matrix"]["students"][0]["latest_stat_eligible"] is False

    # Live-ячейка черновика сохраняется для просмотра учителем.
    cell = body["matrix"]["cells"][row["row_key"]]["1"]
    assert cell["status"] == "correct"
    assert cell["points"] == 1.0
    assert cell["answer"] == "42"
    assert cell["attempt_id"] == draft_id

    # Метрики задач/raw/mastery не искажаются черновиком.
    for task in body["tasks"]:
        assert task["earned_points"] == 0.0
        assert task["max_points_total"] == 0.0
        assert task["raw_score_percent"] is None
        assert task["correct_count"] == 0
        assert task["partial_count"] == 0
        assert task["incorrect_count"] == 0
        assert task["no_answer_count"] == 0
        assert task["pending_count"] == 0
        assert task["mastery_percent"] is None
    assert body["distribution"]["total_finished"] == 0
    assert body["distribution"]["primary"] == []
    assert body["funnel"]["started"] == {"count": 1, "total": 1}
    assert body["funnel"]["in_progress"] == {"count": 1, "total": 1}
    assert body["funnel"]["finished"] == {"count": 0, "total": 1}
    assert body["funnel"]["pending_review"] == {"count": 0, "total": 0}
    assert body["funnel"]["reviewed"] == {"count": 0, "total": 0}
    # Live-строка остаётся в матрице/воронке, но не входит в строки расчёта метрик.
    assert body["denominator"]["rows_count"] == 1
    assert body["denominator"]["metrics_rows_count"] == 0
    assert body["pagination"]["total_rows"] == 1

    filtered = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        params={"status": "in_progress"},
        headers=teacher_headers,
    )
    assert filtered.status_code == 200, filtered.text
    filtered_body = filtered.json()
    assert filtered_body["pagination"]["total_rows"] == 1
    assert filtered_body["students"][0]["attempt_id"] == draft_id
    assert filtered_body["denominator"]["metrics_rows_count"] == 0
    assert all(t["max_points_total"] == 0.0 for t in filtered_body["tasks"])
    assert all(t["mastery_percent"] is None for t in filtered_body["tasks"])


async def test_variant_overview_draft_student_does_not_increase_metrics_rows(
    client, student_headers, teacher_headers, make_user, auth_headers, enrolled_assignment
):
    """Завершённая строка + live-черновик другого ученика: метрики считают только 1 строку."""
    assignment_id = enrolled_assignment["assignment_id"]
    template_id = enrolled_assignment["test_template_id"]
    started = (
        await client.post(
            "/api/v1/attempts/start",
            json={"assignment_id": assignment_id},
            headers=student_headers,
        )
    ).json()
    t1 = started["tasks"][0]["task_id"]
    submitted = await client.post(
        f"/api/v1/attempts/{started['attempt_id']}/submit",
        json={"answers": [{"task_id": t1, "user_answer": "42"}]},
        headers=student_headers,
    )
    assert submitted.status_code == 200, submitted.text

    before = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        headers=teacher_headers,
    )
    assert before.status_code == 200, before.text
    before_body = before.json()
    assert before_body["denominator"]["metrics_rows_count"] == 1

    draft_username, draft_password = await make_user("draft_student", "draftpass", "student")
    draft_headers = await auth_headers(draft_username, draft_password)
    code = await get_group_invite_code(client, teacher_headers, enrolled_assignment["group_id"])
    joined = await client.post(
        "/api/v1/groups/join", json={"invite_code": code}, headers=draft_headers
    )
    assert joined.status_code == 200, joined.text
    draft = (
        await client.post(
            "/api/v1/attempts/start",
            json={"assignment_id": assignment_id},
            headers=draft_headers,
        )
    ).json()
    draft_t1 = draft["tasks"][0]["task_id"]
    saved = await client.put(
        f"/api/v1/attempts/{draft['attempt_id']}/answers",
        json={"answers": [{"task_id": draft_t1, "user_answer": "42"}]},
        headers=draft_headers,
    )
    assert saved.status_code == 200, saved.text

    after = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        headers=teacher_headers,
    )
    assert after.status_code == 200, after.text
    body = after.json()
    # Draft остаётся live-строкой в матрице и воронке, но не входит в расчёт метрик.
    assert body["denominator"]["rows_count"] == 2
    assert body["denominator"]["metrics_rows_count"] == 1
    assert body["funnel"]["started"] == {"count": 2, "total": 2}
    assert body["funnel"]["in_progress"] == {"count": 1, "total": 2}
    assert body["funnel"]["finished"] == {"count": 1, "total": 2}
    assert len(body["matrix"]["students"]) == 2
    draft_row = next(r for r in body["students"] if r["username"] == "draft_student")
    assert draft_row["status"] == "in_progress"
    assert draft_row["attempt_id"] == draft["attempt_id"]
    draft_cell = body["matrix"]["cells"][draft_row["row_key"]]["1"]
    assert draft_cell["status"] == "correct"
    assert draft_cell["answer"] == "42"
    task_one = next(t for t in body["tasks"] if t["number"] == 1)
    assert task_one["correct_count"] == 1
    assert task_one["max_points_total"] == 1.0


async def test_without_group_hides_assignment_group_membership(
    client, teacher_headers, auth_headers, make_user, enrolled_assignment
):
    """В «без группы» ученик с попыткой по групп. назначению не показывается участником."""
    outsider_username, outsider_password = await make_user(
        "outside_group", "outsidepass", "student"
    )
    outsider_id = await get_user_id(outsider_username)
    template_id = enrolled_assignment["test_template_id"]
    group_id = enrolled_assignment["group_id"]
    # Делаем ученика доступным учителю через другую его группу (created_by/группа).
    other_group_id = await create_group(client, teacher_headers, "Другая группа")
    code = await get_group_invite_code(client, teacher_headers, other_group_id)
    outsider_headers = await auth_headers(outsider_username, outsider_password)
    joined = await client.post(
        "/api/v1/groups/join", json={"invite_code": code}, headers=outsider_headers
    )
    assert joined.status_code == 200, joined.text
    # Гарантируем, что assignment_id != group_id, чтобы проверка assignment_group_id
    # не проходила случайно на совпавших числах из разных последовательностей.
    assignment_id = enrolled_assignment["assignment_id"]
    while assignment_id == group_id:
        assignment_id = await create_assignment(client, teacher_headers, template_id, group_id)
    assert assignment_id != group_id
    async with AsyncSessionLocal() as session:
        now = datetime.utcnow()
        session.add(
            TestAttempt(
                test_template_id=template_id,
                student_id=uuid.UUID(outsider_id),
                assignment_id=assignment_id,
                started_at=now - timedelta(minutes=10),
                finished_at=now,
                score=0.0,
            )
        )
        await session.commit()

    resp = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        params={"without_group": "true"},
        headers=teacher_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    rows = [r for r in body["students"] if str(r["student_id"]) == outsider_id]
    assert len(rows) == 1
    assert rows[0]["group_id"] is None
    assert rows[0]["group_name"] is None
    assert rows[0]["assignment_group_id"] == group_id
    assert rows[0]["assignment_id"] == assignment_id
    matrix_rows = [r for r in body["matrix"]["students"] if str(r["student_id"]) == outsider_id]
    assert len(matrix_rows) == 1
    assert matrix_rows[0]["group_id"] is None
    assert matrix_rows[0]["assignment_group_id"] == group_id
    assert matrix_rows[0]["assignment_id"] == assignment_id


async def test_without_group_excludes_foreign_student_outside_teacher_scope(
    client, teacher_headers, admin_headers, make_user, enrolled_assignment
):
    """Чужой ученик с попыткой по назначению не попадает в срез «без группы» учителя."""
    outsider_username, _ = await make_user("foreign_group_student", "foreignpass", "student")
    outsider_id = await get_user_id(outsider_username)
    template_id = enrolled_assignment["test_template_id"]
    assignment_id = enrolled_assignment["assignment_id"]
    async with AsyncSessionLocal() as session:
        now = datetime.utcnow()
        session.add(
            TestAttempt(
                test_template_id=template_id,
                student_id=uuid.UUID(outsider_id),
                assignment_id=assignment_id,
                started_at=now - timedelta(minutes=10),
                finished_at=now,
                score=0.0,
            )
        )
        await session.commit()

    resp = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        params={"without_group": "true"},
        headers=teacher_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert not [
        r for r in body["students"] if str(r["student_id"]) == outsider_id
    ]
    assert not [
        r for r in body["matrix"]["students"] if str(r["student_id"]) == outsider_id
    ]

    # Админ видит всех учеников, включая чужого для учителя.
    as_admin = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        params={"without_group": "true"},
        headers=admin_headers,
    )
    assert as_admin.status_code == 200, as_admin.text
    assert any(
        str(r["student_id"]) == outsider_id
        for r in as_admin.json()["students"]
    )


async def test_tasks_stats_attempt_rule_groups_null_assignment_by_template(
    client, teacher_headers, enrolled_assignment
):
    """assignment_id=NULL: last_finished выбирает попытку отдельно по каждому варианту."""
    student_id = uuid.UUID(await get_user_id("student"))
    now = datetime.utcnow()
    async with AsyncSessionLocal() as session:
        template_a = TestTemplate(
            title="Null assignment A", subject="informatics", is_public=True,
        )
        template_b = TestTemplate(
            title="Null assignment B", subject="informatics", is_public=True,
        )
        session.add_all([template_a, template_b])
        await session.flush()
        task_a = Task(
            subject="informatics", number=1, exam_number=1,
            text="<p>A</p>", key="1", max_score=1,
        )
        task_b = Task(
            subject="informatics", number=1, exam_number=1,
            text="<p>B</p>", key="1", max_score=1,
        )
        session.add_all([task_a, task_b])
        await session.flush()
        attempt_a = TestAttempt(
            test_template_id=template_a.id,
            assignment_id=None,
            student_id=student_id,
            started_at=now - timedelta(hours=2),
            finished_at=now - timedelta(hours=1),
            score=1.0,
        )
        attempt_b = TestAttempt(
            test_template_id=template_b.id,
            assignment_id=None,
            student_id=student_id,
            started_at=now - timedelta(minutes=30),
            finished_at=now,
            score=0.0,
        )
        session.add_all([attempt_a, attempt_b])
        await session.flush()
        session.add_all([
            StudentAnswer(
                attempt_id=attempt_a.id,
                task_id=task_a.id,
                user_answer="1",
                is_correct=True,
                status="correct",
                points=1.0,
                answered_at=now - timedelta(hours=1),
            ),
            StudentAnswer(
                attempt_id=attempt_b.id,
                task_id=task_b.id,
                user_answer="0",
                is_correct=False,
                status="incorrect",
                points=0.0,
                answered_at=now,
            ),
        ])
        await session.commit()

    resp = await client.get(
        f"/api/v1/analytics/groups/{enrolled_assignment['group_id']}/tasks-stats",
        params={"subject": "informatics", "attempt_rule": "last_finished"},
        headers=teacher_headers,
    )
    assert resp.status_code == 200, resp.text
    stats = {item["task_number"]: item for item in resp.json()["tasks_statistics"]}
    assert stats[1]["total_answers"] == 2
    assert stats[1]["correct_answers"] == 1
    assert stats[1]["success_rate_percent"] == 50.0


async def test_tasks_stats_attempt_rule_uses_finished_attempt_without_answers(
    client, student_headers, teacher_headers, enrolled_assignment
):
    """last_finished выбирает пустую завершённую попытку, а не предыдущую с ответами."""
    assignment_id = enrolled_assignment["assignment_id"]
    template_id = enrolled_assignment["test_template_id"]
    started = (
        await client.post(
            "/api/v1/attempts/start",
            json={"assignment_id": assignment_id},
            headers=student_headers,
        )
    ).json()
    t1, t2 = started["tasks"][0]["task_id"], started["tasks"][1]["task_id"]
    assert (
        await client.post(
            f"/api/v1/attempts/{started['attempt_id']}/submit",
            json={
                "answers": [
                    {"task_id": t1, "user_answer": "42"},
                    {"task_id": t2, "user_answer": "ABC"},
                ]
            },
            headers=student_headers,
        )
    ).status_code == 200
    student_id = await get_user_id("student")
    async with AsyncSessionLocal() as session:
        now = datetime.utcnow()
        empty_attempt = TestAttempt(
            test_template_id=template_id,
            student_id=student_id,
            assignment_id=assignment_id,
            started_at=now - timedelta(minutes=1),
            finished_at=now,
            score=None,
        )
        session.add(empty_attempt)
        await session.commit()
        empty_attempt_id = str(empty_attempt.id)

    last = await client.get(
        f"/api/v1/analytics/groups/{enrolled_assignment['group_id']}/tasks-stats",
        params={"attempt_rule": "last_finished"},
        headers=teacher_headers,
    )
    assert last.status_code == 200, last.text
    assert last.json()["tasks_statistics"] == []

    first = await client.get(
        f"/api/v1/analytics/groups/{enrolled_assignment['group_id']}/tasks-stats",
        params={"attempt_rule": "first_finished"},
        headers=teacher_headers,
    )
    assert first.status_code == 200, first.text
    first_stats = {s["task_number"]: s for s in first.json()["tasks_statistics"]}
    assert first_stats[1]["success_rate_percent"] == 100.0

    overview = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        headers=teacher_headers,
    )
    assert overview.status_code == 200, overview.text
    row = overview.json()["students"][0]
    assert row["attempt_id"] == empty_attempt_id
    assert row["score"] is None


async def test_variant_overview_matrix_limit_uses_actual_page(
    client, teacher_headers, enrolled_assignment, monkeypatch
):
    """Лимит ячеек считается по фактической странице, а не page_size * tasks."""
    import app.services.analytics as analytics_service

    monkeypatch.setattr(analytics_service, "MAX_MATRIX_CELLS", 2)
    resp = await client.get(
        f"/api/v1/analytics/variants/{enrolled_assignment['test_template_id']}/overview",
        params={"page_size": 200},
        headers=teacher_headers,
    )
    assert resp.status_code == 200, resp.text

    monkeypatch.setattr(analytics_service, "MAX_MATRIX_CELLS", 1)
    too_big = await client.get(
        f"/api/v1/analytics/variants/{enrolled_assignment['test_template_id']}/overview",
        params={"page_size": 200},
        headers=teacher_headers,
    )
    assert too_big.status_code == 422


async def test_legacy_variant_analytics_matrix_limit(
    client, teacher_headers, enrolled_assignment, monkeypatch
):
    """Legacy без пагинации тоже ограничен MAX_MATRIX_CELLS (422)."""
    import app.services.analytics as analytics_service

    template_id = enrolled_assignment["test_template_id"]
    monkeypatch.setattr(analytics_service, "MAX_MATRIX_CELLS", 1)
    too_big = await client.get(
        f"/api/v1/analytics/variants/{template_id}",
        headers=teacher_headers,
    )
    assert too_big.status_code == 422, too_big.text

    monkeypatch.setattr(analytics_service, "MAX_MATRIX_CELLS", 2)
    legacy = await client.get(
        f"/api/v1/analytics/variants/{template_id}",
        headers=teacher_headers,
    )
    assert legacy.status_code == 200, legacy.text
    body = legacy.json()
    assert "pagination" not in body
    assert len(body["submissions"]) == 1
    assert body["assigned_count"] == 1

async def test_variant_overview_trainer_draft_is_stat_eligible_across_attempt_rules(
    client, student_headers, teacher_headers, enrolled_assignment
):
    """trainer-черновик входит в raw/mastery/distribution, pending отдельно."""
    template_id = enrolled_assignment["test_template_id"]
    group_id = enrolled_assignment["group_id"]
    trainer = await client.post(
        "/api/v1/assignments/",
        json={"test_template_id": template_id, "group_id": group_id, "mode": "trainer"},
        headers=teacher_headers,
    )
    assert trainer.status_code == 201, trainer.text
    trainer_assignment_id = trainer.json()["id"]

    started = (
        await client.post(
            "/api/v1/attempts/start",
            json={"assignment_id": trainer_assignment_id},
            headers=student_headers,
        )
    ).json()
    attempt_id = started["attempt_id"]
    t1, t2 = started["tasks"][0]["task_id"], started["tasks"][1]["task_id"]
    checked = await client.post(
        f"/api/v1/attempts/{attempt_id}/check",
        json={"task_id": t1, "user_answer": "42"},
        headers=student_headers,
    )
    assert checked.status_code == 200, checked.text

    # Второй ответ оставляем на ручной проверке: он не graded, но виден отдельно.
    async with AsyncSessionLocal() as session:
        answer = StudentAnswer(
            attempt_id=uuid.UUID(attempt_id),
            task_id=uuid.UUID(t2),
            user_answer="пишу решение",
            is_correct=False,
            status="на_проверке",
            points=0.0,
            answered_at=datetime.utcnow(),
        )
        session.add(answer)
        await session.commit()

    for rule in ("last_finished", "best_finished", "first_finished", "all"):
        resp = await client.get(
            f"/api/v1/analytics/variants/{template_id}/overview",
            params={"mode": "trainer", "attempt_rule": rule},
            headers=teacher_headers,
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        row = body["students"][0]
        assert row["attempt_id"] == attempt_id
        assert row["status"] == "in_progress"
        assert row["result_status"] == "pending_review"
        assert row["live_status"] == "in_progress"
        assert row["physical_status"] == "in_progress"
        assert row["pending_count"] == 1
        assert row["is_finished"] is False
        assert row["is_draft"] is True
        assert row["stat_eligible"] is True
        assert row["latest_attempt_mode"] == "trainer"
        assert row["latest_is_finished"] is False
        assert row["latest_is_draft"] is True
        assert row["latest_is_live_only"] is False
        assert row["latest_stat_eligible"] is True
        assert row["draft_count"] == 1
        assert row["finished_count"] == 0
        assert row["stat_eligible_count"] == 1
        assert row["execution_time_minutes"] is None
        matrix_student = body["matrix"]["students"][0]
        assert matrix_student["latest_attempt_mode"] == "trainer"
        assert matrix_student["latest_is_draft"] is True
        assert matrix_student["latest_is_live_only"] is False
        assert matrix_student["latest_stat_eligible"] is True
        submission = body["submissions"][0]
        assert submission["latest_attempt_mode"] == "trainer"
        assert submission["latest_is_draft"] is True
        assert submission["latest_is_live_only"] is False
        assert submission["latest_stat_eligible"] is True
        task_one = next(t for t in body["tasks"] if t["number"] == 1)
        assert task_one["correct_count"] == 1
        assert task_one["max_points_total"] == 1.0
        assert task_one["earned_points"] == 1.0
        assert task_one["mastery_percent"] is not None
        assert body["distribution"]["total_finished"] == 1
        pending_task = next(t for t in body["tasks"] if t["number"] == 2)
        assert pending_task["pending_count"] == 1
        assert pending_task["max_points_total"] == 0.0
        assert body["funnel"]["trainer_drafts"]["count"] == 1
        assert body["funnel"]["live"]["count"] == 0
        assert body["denominator"]["stat_eligible_attempts_count"] == 1
        assert body["denominator"]["live_attempts_count"] == 0

    # Статус-фильтр pending_review включает trainer-черновик с pending-ответом,
    # сохраняя физический draft-статус в status/physical_status.
    pending_filtered = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        params={"mode": "trainer", "status": "pending_review"},
        headers=teacher_headers,
    )
    assert pending_filtered.status_code == 200, pending_filtered.text
    pending_body = pending_filtered.json()
    assert pending_body["pagination"]["total_rows"] == 1
    pending_row = pending_body["students"][0]
    assert pending_row["attempt_id"] == attempt_id
    assert pending_row["status"] == "in_progress"
    assert pending_row["physical_status"] == "in_progress"
    assert pending_row["result_status"] == "pending_review"
    assert pending_row["is_finished"] is False
    assert pending_row["is_draft"] is True
    assert pending_row["stat_eligible"] is True
    assert pending_row["pending_count"] == 1

    # best_by_task: pending trainer-черновик остаётся draft+pending, не finished.
    best_resp = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        params={"mode": "trainer", "best_by_task": "true"},
        headers=teacher_headers,
    )
    assert best_resp.status_code == 200, best_resp.text
    best_body = best_resp.json()
    best_row = best_body["students"][0]
    assert best_row["is_finished"] is False
    assert best_row["status"] == "in_progress"
    assert best_row["result_status"] == "pending_review"
    assert best_body["funnel"]["finished"]["count"] == 0
    assert best_body["funnel"]["pending_review"] == {"count": 1, "total": 1}
    assert best_body["funnel"]["trainer_drafts"]["count"] == 1
    assert best_body["denominator"]["finished_attempts_count"] == 0


async def test_trainer_pending_only_draft_is_pending_not_graded(
    client, student_headers, teacher_headers, enrolled_assignment
):
    """Pending trainer-черновик: pending_review отдельно, без graded/raw/балла."""
    template_id = enrolled_assignment["test_template_id"]
    group_id = enrolled_assignment["group_id"]
    trainer = await client.post(
        "/api/v1/assignments/",
        json={"test_template_id": template_id, "group_id": group_id, "mode": "trainer"},
        headers=teacher_headers,
    )
    assert trainer.status_code == 201, trainer.text
    assignment_id = trainer.json()["id"]
    started = (
        await client.post(
            "/api/v1/attempts/start",
            json={"assignment_id": assignment_id},
            headers=student_headers,
        )
    ).json()
    attempt_id = started["attempt_id"]
    t1 = started["tasks"][0]["task_id"]
    async with AsyncSessionLocal() as session:
        session.add(StudentAnswer(
            attempt_id=uuid.UUID(attempt_id),
            task_id=uuid.UUID(t1),
            user_answer="пишу решение",
            is_correct=False,
            status="на_проверке",
            points=0.0,
            answered_at=datetime.utcnow(),
        ))
        await session.commit()

    resp = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        params={"mode": "trainer"},
        headers=teacher_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    row = body["students"][0]
    assert row["attempt_id"] == attempt_id
    assert row["status"] == "in_progress"
    assert row["physical_status"] == "in_progress"
    assert row["result_status"] == "pending_review"
    assert row["is_finished"] is False
    assert row["is_draft"] is True
    assert row["stat_eligible"] is True
    assert row["pending_count"] == 1
    assert row["score"] is None
    assert row["graded_max_score"] is None
    assert row["raw_score_percent"] is None
    task_one = next(t for t in body["tasks"] if t["number"] == 1)
    assert task_one["pending_count"] == 1
    assert task_one["max_points_total"] == 0.0
    assert task_one["earned_points"] == 0.0
    assert task_one["raw_score_percent"] is None
    assert body["funnel"]["pending_review"] == {"count": 1, "total": 1}
    assert body["funnel"]["reviewed"] == {"count": 0, "total": 1}
    assert body["distribution"]["total_finished"] == 0

    # Статус-фильтр pending_review включает trainer-черновик в метрики:
    # tasks/pending_count/metrics_rows_count, без graded-утечки.
    filtered = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        params={"mode": "trainer", "status": "pending_review"},
        headers=teacher_headers,
    )
    assert filtered.status_code == 200, filtered.text
    filtered_body = filtered.json()
    assert filtered_body["denominator"]["rows_count"] == 1
    assert filtered_body["denominator"]["metrics_rows_count"] == 1
    filtered_row = filtered_body["students"][0]
    assert filtered_row["status"] == "in_progress"
    assert filtered_row["result_status"] == "pending_review"
    assert filtered_row["is_finished"] is False
    assert filtered_row["is_draft"] is True
    assert filtered_row["stat_eligible"] is True
    filtered_task = next(t for t in filtered_body["tasks"] if t["number"] == 1)
    assert filtered_task["pending_count"] == 1
    assert filtered_task["max_points_total"] == 0.0
    assert filtered_task["earned_points"] == 0.0
    assert filtered_task["raw_score_percent"] is None
    assert filtered_body["distribution"]["total_finished"] == 0
    assert filtered_body["distribution"]["primary"] == []


async def test_trainer_best_finished_uses_graded_answer_points_not_stale_score(
    client, teacher_headers, enrolled_assignment
):
    """best_finished выбирает trainer-черновик по graded StudentAnswer.points."""
    template_id = enrolled_assignment["test_template_id"]
    group_id = enrolled_assignment["group_id"]
    student_id = uuid.UUID(await get_user_id("student"))
    trainer = await client.post(
        "/api/v1/assignments/",
        json={"test_template_id": template_id, "group_id": group_id, "mode": "trainer"},
        headers=teacher_headers,
    )
    assert trainer.status_code == 201, trainer.text
    assignment_id = trainer.json()["id"]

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
        assert len(task_ids) >= 1
        older = TestAttempt(
            test_template_id=template_id,
            student_id=student_id,
            assignment_id=assignment_id,
            started_at=now - timedelta(hours=2),
            finished_at=None,
            score=0.0,  # устаревший: реально graded-ответов на 1.0
        )
        newer = TestAttempt(
            test_template_id=template_id,
            student_id=student_id,
            assignment_id=assignment_id,
            started_at=now - timedelta(hours=1),
            finished_at=None,
            score=1.0,  # устаревший: реально graded-ответов на 0.0
        )
        session.add_all([older, newer])
        await session.flush()
        session.add_all([
            StudentAnswer(
                attempt_id=older.id,
                task_id=task_ids[0],
                user_answer="42",
                is_correct=True,
                status="correct",
                points=1.0,
                answered_at=now - timedelta(hours=2),
            ),
            StudentAnswer(
                attempt_id=newer.id,
                task_id=task_ids[0],
                user_answer="ABC",
                is_correct=False,
                status="incorrect",
                points=0.0,
                answered_at=now - timedelta(hours=1),
            ),
        ])
        await session.commit()
        older_id, newer_id = str(older.id), str(newer.id)

    best_resp = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        params={"mode": "trainer", "attempt_rule": "best_finished"},
        headers=teacher_headers,
    )
    assert best_resp.status_code == 200, best_resp.text
    best_body = best_resp.json()
    best_row = best_body["students"][0]
    assert best_row["attempt_id"] == older_id
    assert best_row["score"] == 1.0
    assert best_row["graded_max_score"] == 1.0
    assert best_row["raw_score_percent"] == 100.0
    task_one = next(t for t in best_body["tasks"] if t["number"] == 1)
    assert task_one["correct_count"] == 1
    assert task_one["earned_points"] == 1.0

    last_resp = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        params={"mode": "trainer", "attempt_rule": "last_finished"},
        headers=teacher_headers,
    )
    assert last_resp.status_code == 200, last_resp.text
    last_row = last_resp.json()["students"][0]
    assert last_row["attempt_id"] == newer_id
    assert last_row["score"] == 0.0

    dynamics = await client.get(
        "/api/v1/analytics/dynamics",
        params={
            "subject": "informatics",
            "mode": "trainer",
            "attempt_rule": "best_finished",
            "student_id": str(student_id),
        },
        headers=teacher_headers,
    )
    assert dynamics.status_code == 200, dynamics.text
    points = {p["attempt_id"]: p for p in dynamics.json()["attempts"]}
    assert points[older_id]["selected_by_rule"] is True
    assert points[newer_id]["selected_by_rule"] is False
    assert points[older_id]["score"] == 1.0

    mastery = await client.get(
        "/api/v1/analytics/task-mastery",
        params={
            "subject": "informatics",
            "scope": "student",
            "student_id": str(student_id),
            "modes": "trainer",
            "attempt_rule": "best_finished",
        },
        headers=teacher_headers,
    )
    assert mastery.status_code == 200, mastery.text
    item = next(n for n in mastery.json()["numbers"] if n["task_number"] == 1)
    assert item["samples"] == 1
    assert item["correct"] == 1
    assert item["incorrect"] == 0

    stats = await client.get(
        f"/api/v1/analytics/groups/{group_id}/tasks-stats",
        params={"subject": "informatics", "attempt_rule": "best_finished"},
        headers=teacher_headers,
    )
    assert stats.status_code == 200, stats.text
    stat_one = next(
        s for s in stats.json()["tasks_statistics"] if s["task_number"] == 1
    )
    assert stat_one["total_answers"] == 1
    assert stat_one["correct_answers"] == 1


async def test_exam_draft_is_live_only_while_trainer_draft_survives_deadline(
    client, student_headers, teacher_headers, enrolled_assignment
):
    """trainer-черновик не финализируется по дедлайну, exam — финализируется."""
    from app.services.attempt_finalizer import finalize_expired_attempts

    template_id = enrolled_assignment["test_template_id"]
    group_id = enrolled_assignment["group_id"]
    past = datetime.utcnow() - timedelta(minutes=5)

    trainer = await client.post(
        "/api/v1/assignments/",
        json={
            "test_template_id": template_id,
            "group_id": group_id,
            "mode": "trainer",
        },
        headers=teacher_headers,
    )
    assert trainer.status_code == 201, trainer.text
    trainer_assignment_id = trainer.json()["id"]
    trainer_attempt = (
        await client.post(
            "/api/v1/attempts/start",
            json={"assignment_id": trainer_assignment_id},
            headers=student_headers,
        )
    ).json()["attempt_id"]
    patched_trainer = await client.patch(
        f"/api/v1/assignments/{trainer_assignment_id}",
        json={"deadline": past.isoformat()},
        headers=teacher_headers,
    )
    assert patched_trainer.status_code == 200, patched_trainer.text
    # Обращение к аналитике запускает finalize_expired_attempts, но trainer
    # не должен закрываться.
    trainer_overview = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        params={"mode": "trainer"},
        headers=teacher_headers,
    )
    assert trainer_overview.status_code == 200, trainer_overview.text
    row = trainer_overview.json()["students"][0]
    assert row["attempt_id"] == trainer_attempt
    assert row["stat_eligible"] is True
    async with AsyncSessionLocal() as session:
        attempt = await session.get(TestAttempt, uuid.UUID(trainer_attempt))
        assert attempt is not None and attempt.finished_at is None

    # Контрольный черновик финализируется существующим механизмом и входит в итог.
    exam_assignment_id = await create_assignment(
        client, teacher_headers, template_id, group_id
    )
    exam_attempt = (
        await client.post(
            "/api/v1/attempts/start",
            json={"assignment_id": exam_assignment_id},
            headers=student_headers,
        )
    ).json()["attempt_id"]
    patched = await client.patch(
        f"/api/v1/assignments/{exam_assignment_id}",
        json={"deadline": past.isoformat()},
        headers=teacher_headers,
    )
    assert patched.status_code == 200, patched.text
    async with AsyncSessionLocal() as session:
        finalized = await finalize_expired_attempts(
            session, assignment_ids=[exam_assignment_id]
        )
        assert finalized == 1
        attempt = await session.get(TestAttempt, uuid.UUID(exam_attempt))
        assert attempt is not None and attempt.finished_at is not None


async def test_student_tasks_analytics_ignores_empty_draft_and_pending_only(
    client, student_headers, teacher_headers, enrolled_assignment
):
    """Пустые ответы черновика не считаются; pending вне graded-знаменателя."""
    template_id = enrolled_assignment["test_template_id"]
    group_id = enrolled_assignment["group_id"]
    trainer = await client.post(
        "/api/v1/assignments/",
        json={"test_template_id": template_id, "group_id": group_id, "mode": "trainer"},
        headers=teacher_headers,
    )
    assert trainer.status_code == 201, trainer.text
    assignment_id = trainer.json()["id"]

    started = (
        await client.post(
            "/api/v1/attempts/start",
            json={"assignment_id": assignment_id},
            headers=student_headers,
        )
    ).json()
    attempt_id = started["attempt_id"]
    t1 = started["tasks"][0]["task_id"]
    t2 = started["tasks"][1]["task_id"]
    saved = await client.put(
        f"/api/v1/attempts/{attempt_id}/answers",
        json={
            "answers": [
                {"task_id": t1, "user_answer": "42"},
                {"task_id": t2, "user_answer": ""},
            ]
        },
        headers=student_headers,
    )
    assert saved.status_code == 200, saved.text

    student_id = await get_user_id("student")
    first = await client.get(
        f"/api/v1/analytics/students/{student_id}/tasks",
        headers=teacher_headers,
    )
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["total_answers"] == 1
    assert body["correct_answers"] == 1
    assert body["incorrect_answers"] == 0
    assert body["pending_answers"] == 0
    tasks = {item["task_number"]: item for item in body["tasks"]}
    assert set(tasks) == {1}
    assert tasks[1]["total_answers"] == 1
    assert tasks[1]["points_earned"] == 1.0

    # Тот же ответ становится pending с содержимым: учитывается отдельно,
    # не в total/success/points_max и не как ошибка.
    await _update_answer(
        attempt_id, t2,
        user_answer="пишу решение",
        status="на_проверке",
        points=0.0,
        is_correct=False,
    )
    second = await client.get(
        f"/api/v1/analytics/students/{student_id}/tasks",
        headers=teacher_headers,
    )
    assert second.status_code == 200, second.text
    body = second.json()
    assert body["total_answers"] == 1
    assert body["pending_answers"] == 1
    assert body["incorrect_answers"] == 0
    tasks = {item["task_number"]: item for item in body["tasks"]}
    assert tasks[2]["total_answers"] == 0
    assert tasks[2]["pending_answers"] == 1
    assert tasks[2]["incorrect_answers"] == 0
    assert tasks[2]["points_earned"] == 0.0
    assert tasks[2]["points_max"] == 0.0
    assert tasks[2]["success_rate_percent"] == 0.0
    assert tasks[2]["score_ratio_percent"] == 0.0


async def test_students_average_uses_trainer_draft_answers_score(
    client, student_headers, teacher_headers, enrolled_assignment
):
    """Средний/последний балл trainer-черновика — из graded StudentAnswer.points."""
    template_id = enrolled_assignment["test_template_id"]
    group_id = enrolled_assignment["group_id"]
    trainer = await client.post(
        "/api/v1/assignments/",
        json={"test_template_id": template_id, "group_id": group_id, "mode": "trainer"},
        headers=teacher_headers,
    )
    assert trainer.status_code == 201, trainer.text
    assignment_id = trainer.json()["id"]

    started = (
        await client.post(
            "/api/v1/attempts/start",
            json={"assignment_id": assignment_id},
            headers=student_headers,
        )
    ).json()
    attempt_id = started["attempt_id"]
    t1 = started["tasks"][0]["task_id"]
    saved = await client.put(
        f"/api/v1/attempts/{attempt_id}/answers",
        json={"answers": [{"task_id": t1, "user_answer": "42"}]},
        headers=student_headers,
    )
    assert saved.status_code == 200, saved.text
    async with AsyncSessionLocal() as session:
        attempt = await session.get(TestAttempt, uuid.UUID(attempt_id))
        assert attempt is not None
        assert attempt.finished_at is None
        assert attempt.score is None

    student_id = await get_user_id("student")
    detail = await client.get(
        f"/api/v1/analytics/students/{student_id}", headers=teacher_headers
    )
    assert detail.status_code == 200, detail.text
    detail_body = detail.json()
    assert detail_body["average_score"] == 1.0
    assert detail_body["finished_attempts"] == 0
    assert detail_body["draft_attempts_count"] == 1
    attempt_row = next(
        item for item in detail_body["attempts"] if item["attempt_id"] == attempt_id
    )
    assert attempt_row["score"] == 1.0
    assert attempt_row["is_finished"] is False
    assert attempt_row["execution_time_minutes"] is None

    listed = await client.get("/api/v1/analytics/students", headers=teacher_headers)
    assert listed.status_code == 200, listed.text
    row = listed.json()["students"][0]
    assert row["average_score"] == 1.0
    assert row["last_score"] == 1.0
    assert row["draft_attempts_count"] == 1
    assert row["stat_eligible_attempts_count"] == 1
