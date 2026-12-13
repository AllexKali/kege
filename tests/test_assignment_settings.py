"""Тесты назначения варианта конкретному ученику и настроек назначения:
- group_id ИЛИ student_id (ровно один);
- start_time (доступен с), время окончания, max_attempts, show_answers;
- ученик видит персональные назначения;
- правила доступа.
"""
from tests.conftest import get_user_id, create_group, get_group_invite_code
from tests.test_management import _start, _submit_correct


async def _enroll(client, teacher_headers, student_headers, group_id):
    """Ученик вступает в группу по инвайт-коду."""
    code = await get_group_invite_code(client, teacher_headers, group_id)
    resp = await client.post(
        "/api/v1/groups/join", json={"invite_code": code}, headers=student_headers
    )
    assert resp.status_code == 200, resp.text
    return code


async def _create(client, headers, template_id, **fields):
    payload = {"test_template_id": template_id, **fields}
    return await client.post("/api/v1/assignments/", json=payload, headers=headers)


# =====================================================================
# Цель назначения: группа или конкретный ученик
# =====================================================================

async def test_assign_to_individual_student(client, teacher_headers, student_headers, seeded_variant):
    grp = await create_group(client, teacher_headers)
    await _enroll(client, teacher_headers, student_headers, grp)
    sid = await get_user_id("student")

    resp = await _create(client, teacher_headers, seeded_variant["test_template_id"], student_id=sid)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["student_id"] == sid
    assert body["group_id"] is None

    # Ученик видит персональное назначение в общем списке
    lst = await client.get("/api/v1/assignments/", headers=student_headers)
    assert any(a["id"] == body["id"] for a in lst.json())

    # И может начать попытку
    started = await _start(client, student_headers, body["id"])
    assert started["attempt_id"]


async def test_admin_can_assign_to_any_student(client, admin_headers, seeded_variant, make_user):
    await make_user("free_student", "pass1234", "student")
    sid = await get_user_id("free_student")

    resp = await client.post(
        "/api/v1/assignments/",
        json={"test_template_id": seeded_variant["test_template_id"], "student_id": sid},
        headers=admin_headers,
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["student_id"] == sid


async def test_assign_to_foreign_student_forbidden(client, teacher2_headers, seeded_variant, make_user):
    await make_user("lonely", "pass1234", "student")
    sid = await get_user_id("lonely")
    resp = await client.post(
        "/api/v1/assignments/",
        json={"test_template_id": seeded_variant["test_template_id"], "student_id": sid},
        headers=teacher2_headers,
    )
    assert resp.status_code == 403


async def test_assignment_requires_exactly_one_target(client, teacher_headers, seeded_variant, make_user):
    await make_user("target_student", "pass1234", "student")
    tid = seeded_variant["test_template_id"]
    sid = await get_user_id("target_student")

    both = await client.post(
        "/api/v1/assignments/",
        json={"test_template_id": tid, "group_id": 1, "student_id": sid},
        headers=teacher_headers,
    )
    assert both.status_code == 422

    neither = await client.post(
        "/api/v1/assignments/",
        json={"test_template_id": tid},
        headers=teacher_headers,
    )
    assert neither.status_code == 422


# =====================================================================
# Время начала доступа и время окончания
# =====================================================================

async def test_start_blocked_before_start_time(client, teacher_headers, student_headers, enrolled_assignment):
    aid = enrolled_assignment["assignment_id"]
    r = await client.patch(f"/api/v1/assignments/{aid}", json={"start_time": "2999-01-01T00:00:00"}, headers=teacher_headers)
    assert r.status_code == 200, r.text
    assert r.json()["start_time"].startswith("2999")

    started = await client.post(
        "/api/v1/attempts/start", json={"assignment_id": aid}, headers=student_headers
    )
    assert started.status_code == 400
    assert "не открыт" in started.json()["detail"]


async def test_backdated_start_time_allows_start(client, teacher_headers, student_headers, enrolled_assignment):
    aid = enrolled_assignment["assignment_id"]
    r = await client.patch(f"/api/v1/assignments/{aid}", json={"start_time": "2000-01-01T00:00:00"}, headers=teacher_headers)
    assert r.status_code == 200, r.text
    started = await _start(client, student_headers, aid)
    assert started["attempt_id"]


async def test_start_time_must_be_before_deadline(client, teacher_headers, enrolled_assignment):
    aid = enrolled_assignment["assignment_id"]
    r = await client.patch(
        f"/api/v1/assignments/{aid}",
        json={"start_time": "2999-02-01T00:00:00", "deadline": "2999-01-01T00:00:00"},
        headers=teacher_headers,
    )
    assert r.status_code == 400


async def test_duration_minutes_saved_and_cleared(client, teacher_headers, enrolled_assignment):
    """Длительность экзамена задаётся вручную и снимается без ограничения 3 ч 55 мин."""
    aid = enrolled_assignment["assignment_id"]

    saved = await client.patch(
        f"/api/v1/assignments/{aid}",
        json={"duration_minutes": 300},
        headers=teacher_headers,
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["duration_minutes"] == 300

    detail = await client.get(f"/api/v1/assignments/{aid}", headers=teacher_headers)
    assert detail.status_code == 200, detail.text
    assert detail.json()["duration_minutes"] == 300

    cleared = await client.patch(
        f"/api/v1/assignments/{aid}",
        json={"duration_minutes": None},
        headers=teacher_headers,
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["duration_minutes"] is None


async def test_duration_minutes_validation(client, teacher_headers, enrolled_assignment):
    aid = enrolled_assignment["assignment_id"]
    for value in (0, -5, 10081):
        resp = await client.patch(
            f"/api/v1/assignments/{aid}",
            json={"duration_minutes": value},
            headers=teacher_headers,
        )
        assert resp.status_code == 422, (value, resp.text)


# =====================================================================
# Количество попыток
# =====================================================================

async def test_max_attempts_enforced(client, teacher_headers, student_headers, enrolled_assignment):
    aid = enrolled_assignment["assignment_id"]
    r = await client.patch(f"/api/v1/assignments/{aid}", json={"max_attempts": 1}, headers=teacher_headers)
    assert r.status_code == 200, r.text
    assert r.json()["max_attempts"] == 1

    first = await _start(client, student_headers, aid)
    await _submit_correct(client, student_headers, first)

    second = await client.post(
        "/api/v1/attempts/start", json={"assignment_id": aid}, headers=student_headers
    )
    assert second.status_code == 400
    assert "попыток" in second.json()["detail"]


async def test_unlimited_attempts_by_default(client, teacher_headers, student_headers, enrolled_assignment):
    aid = enrolled_assignment["assignment_id"]
    for _ in range(3):
        started = await _start(client, student_headers, aid)
        await _submit_correct(client, student_headers, started)


# =====================================================================
# Показ правильных ответов
# =====================================================================

async def test_show_answers_false_hides_keys_for_student(
    client, teacher_headers, student_headers, enrolled_assignment
):
    aid = enrolled_assignment["assignment_id"]
    r = await client.patch(f"/api/v1/assignments/{aid}", json={"show_answers": False}, headers=teacher_headers)
    assert r.status_code == 200, r.text
    assert r.json()["show_answers"] is False

    started = await _start(client, student_headers, aid)
    await _submit_correct(client, student_headers, started)

    d = (await client.get(f"/api/v1/attempts/{started['attempt_id']}", headers=student_headers)).json()
    assert d["answers_revealed"] is False
    # Ключи скрыты, но где ученик ошибся, а где нет — он видит.
    assert all(t["key"] is None for t in d["tasks"])
    assert all(t["is_correct"] is not None for t in d["tasks"])
    # но собственные ответы ученик видит
    assert any(t["user_answer"] == "42" for t in d["tasks"])

    # учитель всё равно видит ключи
    staff = await client.get(f"/api/v1/attempts/{started['attempt_id']}", headers=teacher_headers)
    assert staff.status_code == 200
    assert staff.json()["answers_revealed"] is True
    assert all(t["key"] is not None for t in staff.json()["tasks"])


async def test_show_answers_default_true(client, teacher_headers, student_headers, enrolled_assignment):
    aid = enrolled_assignment["assignment_id"]
    started = await _start(client, student_headers, aid)
    await _submit_correct(client, student_headers, started)

    d = (await client.get(f"/api/v1/attempts/{started['attempt_id']}", headers=student_headers)).json()
    assert d["answers_revealed"] is True
    assert all(t["key"] is not None for t in d["tasks"])


# =====================================================================
# Показ авторского решения (отдельно от ключей)
# =====================================================================

async def test_solution_visibility_from_attempt(
    client, teacher_headers, student_headers, enrolled_assignment
):
    aid = enrolled_assignment["assignment_id"]

    # По умолчанию решение выключено.
    default = (await client.get(f"/api/v1/assignments/{aid}", headers=teacher_headers)).json()
    assert default["show_solution"] is False
    assert default["solution_from_attempt"] == 1

    r = await client.patch(
        f"/api/v1/assignments/{aid}",
        json={"show_solution": True, "solution_from_attempt": 2},
        headers=teacher_headers,
    )
    assert r.status_code == 200, r.text
    assert r.json()["show_solution"] is True
    assert r.json()["solution_from_attempt"] == 2

    first = await _start(client, student_headers, aid)
    assert first["attempt_number"] == 1
    await _submit_correct(client, student_headers, first)

    d1 = (
        await client.get(f"/api/v1/attempts/{first['attempt_id']}", headers=student_headers)
    ).json()
    assert d1["attempt_number"] == 1
    assert d1["solutions_revealed"] is False
    assert all(t["solve_text"] is None for t in d1["tasks"])

    second = await _start(client, student_headers, aid)
    assert second["attempt_number"] == 2
    await _submit_correct(client, student_headers, second)

    d2 = (
        await client.get(f"/api/v1/attempts/{second['attempt_id']}", headers=student_headers)
    ).json()
    assert d2["attempt_number"] == 2
    assert d2["solutions_revealed"] is True
    assert any(t["solve_text"] == "<p>решение 1</p>" for t in d2["tasks"])

    # Преподаватель видит решение в любой попытке.
    staff = await client.get(f"/api/v1/attempts/{first['attempt_id']}", headers=teacher_headers)
    assert staff.status_code == 200
    assert staff.json()["solutions_revealed"] is True
    assert any(t["solve_text"] for t in staff.json()["tasks"])


# =====================================================================
# Доступ: чужой ученик не может начать назначение
# =====================================================================

async def test_stranger_cannot_start_group_assignment(
    client, teacher_headers, student_headers, make_user, auth_headers, enrolled_assignment
):
    await make_user("stranger", "pass1234", "student")
    stranger_headers = await auth_headers("stranger", "pass1234")
    resp = await client.post(
        "/api/v1/attempts/start",
        json={"assignment_id": enrolled_assignment["assignment_id"]},
        headers=stranger_headers,
    )
    assert resp.status_code == 403


async def test_other_student_cannot_start_personal_assignment(
    client, teacher_headers, student_headers, make_user, auth_headers, seeded_variant
):
    grp = await create_group(client, teacher_headers)
    await _enroll(client, teacher_headers, student_headers, grp)
    target = await get_user_id("student")

    created = await client.post(
        "/api/v1/assignments/",
        json={"test_template_id": seeded_variant["test_template_id"], "student_id": target},
        headers=teacher_headers,
    )
    assert created.status_code == 201, created.text
    aid = created.json()["id"]

    await make_user("nosy", "pass1234", "student")
    other_headers = await auth_headers("nosy", "pass1234")
    resp = await client.post("/api/v1/attempts/start", json={"assignment_id": aid}, headers=other_headers)
    assert resp.status_code == 403
