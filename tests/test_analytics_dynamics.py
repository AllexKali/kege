"""Тесты динамики аналитики (ТЗ №3, этап 2): GET /api/v1/analytics/dynamics."""
import uuid
from datetime import date, datetime, time, timedelta

from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.models.models import Assignment, StudentAnswer, Task, TestTemplate
from app.models.models import TestAttempt as AttemptRow
from tests.conftest import (
    FAKE_TASKS,
    create_assignment,
    create_group,
    get_group_invite_code,
    get_user_id,
)

DYNAMICS_URL = "/api/v1/analytics/dynamics"


async def _finish(client, headers, assignment_id, answers):
    """Проходит и сдаёт попытку; возвращает (attempt_id, задачи попытки)."""
    started = (
        await client.post(
            "/api/v1/attempts/start",
            json={"assignment_id": assignment_id},
            headers=headers,
        )
    ).json()
    payload = [
        {
            "task_id": task["task_id"],
            "user_answer": answers[index] if index < len(answers) else "",
        }
        for index, task in enumerate(started["tasks"])
    ]
    resp = await client.post(
        f"/api/v1/attempts/{started['attempt_id']}/submit",
        json={"answers": payload},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return started["attempt_id"], started["tasks"]


async def _dynamics(client, headers, **params):
    params.setdefault("subject", "informatics")
    resp = await client.get(DYNAMICS_URL, params=params, headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _individual_assignment(client, headers, template_id, student_id):
    resp = await client.post(
        "/api/v1/assignments/",
        json={"test_template_id": template_id, "student_id": student_id},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def _join_group(client, headers, invite_code):
    resp = await client.post(
        "/api/v1/groups/join", json={"invite_code": invite_code}, headers=headers
    )
    assert resp.status_code == 200, resp.text


async def _create_student(client, admin_headers, auth_headers, username):
    created = await client.post(
        "/api/v1/users/",
        json={"username": username, "password": "pupilpass", "role": "student"},
        headers=admin_headers,
    )
    assert created.status_code == 201, created.text
    return created.json()["id"], await auth_headers(username, "pupilpass")


async def _set_answer(attempt_id, task_id, **values):
    async with AsyncSessionLocal() as session:
        answer = (
            await session.execute(
                select(StudentAnswer).where(
                    StudentAnswer.attempt_id == attempt_id,
                    StudentAnswer.task_id == task_id,
                )
            )
        ).scalar_one()
        for field, value in values.items():
            setattr(answer, field, value)
        await session.commit()


async def test_dynamics_retake_series_across_assignments(
    client, teacher_headers, student_headers, enrolled_assignment
):
    """Пересдача того же варианта через другое назначение — одна серия."""
    template_id = enrolled_assignment["test_template_id"]
    student_id = await get_user_id("student")
    individual_id = await _individual_assignment(
        client, teacher_headers, template_id, student_id
    )

    first_id, _ = await _finish(
        client, student_headers, enrolled_assignment["assignment_id"], ["42", "ABC"]
    )
    second_id, _ = await _finish(
        client, student_headers, individual_id, ["wrong", "ABC"]
    )

    body = await _dynamics(client, teacher_headers, student_id=student_id)
    assert body["context"]["attempt_rule"] == "all"
    assert body["context"]["mode"] == "control"
    assert body["denominator"]["attempts_count"] == 2
    assert body["denominator"]["selected_attempts_count"] == 2
    # Один вариант одного ученика = одна серия, несмотря на два назначения.
    assert body["denominator"]["series_count"] == 1

    points = body["attempts"]
    assert [point["attempt_id"] for point in points] == [first_id, second_id]
    assert {point["assignment_id"] for point in points} == {
        enrolled_assignment["assignment_id"],
        individual_id,
    }
    assert len({point["series_key"] for point in points}) == 1
    assert all(point["selected_by_rule"] for point in points)
    assert points[0]["score"] == 2.0
    assert points[1]["score"] == 1.0
    assert points[0]["max_score"] == 2
    assert points[0]["raw_score_percent"] == 100.0
    assert points[1]["raw_score_percent"] == 50.0

    # Правило выбора применяется к серии: точки остаются реальными попытками,
    # но в метрики попадает только выбранная.
    last = await _dynamics(
        client, teacher_headers, student_id=student_id, attempt_rule="last_finished"
    )
    assert [point["selected_by_rule"] for point in last["attempts"]] == [False, True]
    assert last["denominator"]["attempts_count"] == 2
    assert last["denominator"]["selected_attempts_count"] == 1
    assert len(last["group_series"]["series"]) == 1
    assert last["group_series"]["series"][0]["attempts_count"] == 1
    assert last["group_series"]["series"][0]["raw_score_percent"] == 50.0


    # Тепловая карта подчиняется тому же правилу: только выбранная попытка.
    heatmap = {task["number"]: task for task in last["task_heatmap"]["tasks"]}
    assert heatmap[1]["attempts_count"] == 1
    assert heatmap[1]["incorrect_count"] == 1
    assert heatmap[1]["correct_count"] == 0
    assert heatmap[1]["raw_score_percent"] == 0.0
    assert heatmap[2]["correct_count"] == 1
    assert last["task_heatmap"]["graded_observations"] == 2


async def test_dynamics_heatmap_separates_variants_with_same_number(
    client, admin_headers, teacher_headers, student_headers, enrolled_assignment, monkeypatch
):
    """Одинаковый номер задания в разных вариантах не схлопывается в одну строку."""
    async def fake_fetch_kim_data(kim_number):
        return FAKE_TASKS

    monkeypatch.setattr("app.services.kege_importer.fetch_kim_variant", fake_fetch_kim_data)
    imported = await client.post(
        "/api/v1/tasks/import/888?is_public=true", headers=admin_headers
    )
    assert imported.status_code == 201, imported.text
    second_template_id = imported.json()["test_template_id"]

    student_id = await get_user_id("student")
    second_assignment_id = await _individual_assignment(
        client, teacher_headers, second_template_id, student_id
    )

    await _finish(
        client, student_headers, enrolled_assignment["assignment_id"], ["42", "ABC"]
    )
    await _finish(client, student_headers, second_assignment_id, ["wrong", "wrong"])

    body = await _dynamics(client, teacher_headers, student_id=student_id)
    tasks = body["task_heatmap"]["tasks"]
    first_number = [task for task in tasks if task["number"] == 1]
    assert {task["test_template_id"] for task in first_number} == {
        enrolled_assignment["test_template_id"],
        second_template_id,
    }
    assert len(first_number) == 2
    assert all(task["position"] is not None for task in first_number)

    by_template = {task["test_template_id"]: task for task in first_number}
    assert by_template[enrolled_assignment["test_template_id"]]["earned_points"] == 1.0
    assert by_template[enrolled_assignment["test_template_id"]]["raw_score_percent"] == 100.0
    assert by_template[second_template_id]["earned_points"] == 0.0
    assert by_template[second_template_id]["raw_score_percent"] == 0.0
    # Тепловая карта знает ключ ячейки и суммарные знаменатели.
    assert body["task_heatmap"]["key_format"] == "subject:test_template_id:task_id:position"
    assert body["task_heatmap"]["graded_observations"] == body["denominator"]["graded_observations"]


async def test_dynamics_group_series_aggregates_student_metrics(
    client, admin_headers, teacher_headers, student_headers, auth_headers, enrolled_assignment
):
    """Групповая серия считается по показателям учеников, а не по сырым ответам."""
    group_id = enrolled_assignment["group_id"]
    await _finish(
        client, student_headers, enrolled_assignment["assignment_id"], ["42", "wrong"]
    )  # 1 из 2 = 50%

    second_id, second_headers = await _create_student(
        client, admin_headers, auth_headers, "pupil2"
    )
    invite = await get_group_invite_code(client, teacher_headers, group_id)
    await _join_group(client, second_headers, invite)
    await _finish(
        client, second_headers, enrolled_assignment["assignment_id"], ["42", "ABC"]
    )  # 2 из 2 = 100%

    body = await _dynamics(client, teacher_headers, group_id=group_id)
    assert body["denominator"]["students_count"] == 2
    assert body["group_series"]["key"] == f"group:{group_id}"
    assert body["group_series"]["metric"] == "avg_student_raw_score_percent"
    series = body["group_series"]["series"]
    assert len(series) == 1
    bucket = series[0]
    assert bucket["students_count"] == 2
    assert bucket["attempts_count"] == 2
    assert bucket["earned_points"] == 3.0
    assert bucket["max_points_total"] == 4.0
    assert bucket["raw_score_percent"] == 75.0
    # Каждый ученик весит одинаково: (50 + 100) / 2.
    assert bucket["avg_student_raw_score_percent"] == 75.0
    percents = {student["raw_score_percent"] for student in bucket["students"]}
    assert percents == {50.0, 100.0}
    assert {student["username"] for student in bucket["students"]} == {
        "student",
        "pupil2",
    }
    assert body["group_series"]["students_count"] == 2
    assert second_id  # ученик учтён через группу, а не через назначение


async def test_dynamics_modes_and_date_period(
    client, teacher_headers, student_headers, enrolled_assignment
):
    """Контроль по умолчанию, trainer только явно; период — день включительно."""
    template_id = enrolled_assignment["test_template_id"]
    exam_attempt_id, _ = await _finish(
        client, student_headers, enrolled_assignment["assignment_id"], ["42", "ABC"]
    )
    # Фиксируем дату попытки: «вчера, 12:00 UTC» — безопасно для границ суток.
    yesterday_noon = datetime.combine(
        date.today() - timedelta(days=1), time(hour=12)
    )
    async with AsyncSessionLocal() as session:
        attempt = (
            await session.execute(
                select(AttemptRow).where(AttemptRow.id == exam_attempt_id)
            )
        ).scalar_one()
        attempt.started_at = yesterday_noon - timedelta(minutes=10)
        attempt.finished_at = yesterday_noon
        await session.commit()

    trainer_resp = await client.post(
        "/api/v1/assignments/",
        json={
            "test_template_id": template_id,
            "group_id": enrolled_assignment["group_id"],
            "mode": "trainer",
        },
        headers=teacher_headers,
    )
    assert trainer_resp.status_code == 201, trainer_resp.text
    trainer_assignment_id = trainer_resp.json()["id"]
    await _finish(client, student_headers, trainer_assignment_id, ["wrong", "ABC"])
    # Индивидуальное контрольное назначение того же ученика (без попытки).
    student_id = await get_user_id("student")
    await _individual_assignment(client, teacher_headers, template_id, student_id)

    control = await _dynamics(client, teacher_headers)
    assert control["context"]["modes"] == ["exam", "simulation"]
    assert control["denominator"]["attempts_count"] == 1
    assert all(point["mode"] == "exam" for point in control["attempts"])

    trainer = await _dynamics(client, teacher_headers, mode="trainer")
    assert trainer["denominator"]["attempts_count"] == 1
    assert {point["mode"] for point in trainer["attempts"]} == {"trainer"}

    every_mode = await _dynamics(client, teacher_headers, mode="all")
    assert every_mode["denominator"]["attempts_count"] == 2

    # День окончания включён в период (naive UTC, полуинтервал).
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    exact_day = await _dynamics(
        client, teacher_headers, date_from=yesterday, date_to=yesterday
    )
    assert exact_day["denominator"]["attempts_count"] == 1
    assert exact_day["attempts"][0]["attempt_id"] == exam_attempt_id
    assert exact_day["context"]["date_from"] == yesterday
    assert exact_day["context"]["date_to"] == yesterday

    before = await _dynamics(
        client,
        teacher_headers,
        date_from=(date.today() - timedelta(days=5)).isoformat(),
        date_to=(date.today() - timedelta(days=2)).isoformat(),
    )
    assert before["denominator"]["attempts_count"] == 0
    assert before["attempts"] == []

    future = await _dynamics(
        client, teacher_headers, date_from=(date.today() + timedelta(days=1)).isoformat()
    )
    assert future["denominator"]["attempts_count"] == 0


async def test_dynamics_group_time_series_day_and_completion_rate(
    client, teacher_headers, student_headers, enrolled_assignment
):
    """Day time-series: UTC-дни, пустые периоды, completion_rate=completed/started."""
    finished_id, _ = await _finish(
        client, student_headers, enrolled_assignment["assignment_id"], ["42", "ABC"]
    )
    # Второй попытка начата и не сдана — попадает в started, не в completed.
    in_progress = (
        await client.post(
            "/api/v1/attempts/start",
            json={"assignment_id": enrolled_assignment["assignment_id"]},
            headers=student_headers,
        )
    ).json()
    in_progress_id = in_progress["attempt_id"]

    async with AsyncSessionLocal() as session:
        finished = (
            await session.execute(
                select(AttemptRow).where(AttemptRow.id == finished_id)
            )
        ).scalar_one()
        finished.started_at = datetime(2026, 3, 10, 9, 0)
        finished.finished_at = datetime(2026, 3, 10, 10, 0)
        pending_attempt = (
            await session.execute(
                select(AttemptRow).where(AttemptRow.id == in_progress_id)
            )
        ).scalar_one()
        pending_attempt.started_at = datetime(2026, 3, 10, 11, 0)
        await session.commit()

    body = await _dynamics(
        client,
        teacher_headers,
        period_granularity="day",
        date_from="2026-03-09",
        date_to="2026-03-12",
    )
    assert body["period_granularity"] == "day"
    assert body["context"]["period_granularity"] == "day"
    assert body["denominator"]["periods_count"] == 4
    series = body["group_time_series"]
    assert [row["period_start"] for row in series] == [
        "2026-03-09",
        "2026-03-10",
        "2026-03-11",
        "2026-03-12",
    ]
    assert [row["period_end"] for row in series] == [
        "2026-03-10",
        "2026-03-11",
        "2026-03-12",
        "2026-03-13",
    ]
    empty_day = series[0]
    assert empty_day["started"] == 0
    assert empty_day["completed"] == 0
    assert empty_day["completion_rate"] is None
    assert empty_day["attempts"] == 0
    assert empty_day["scored_attempts"] == 0
    assert empty_day["students_count"] == 0
    assert empty_day["participants_count"] == 0
    assert empty_day["avg_score"] is None

    day = series[1]
    assert day["started"] == 2
    assert day["completed"] == 1
    assert day["completion_rate"] == 50.0
    # В метрики попала только завершённая (selected) попытка.
    assert day["attempts"] == 1
    assert day["scored_attempts"] == 1
    assert day["students_count"] == 1
    assert day["participants_count"] == 1
    assert day["avg_score"] == 100.0

    assert all(row["started"] == 0 for row in series[2:])
    assert all(row["avg_score"] is None for row in series[2:])


async def test_dynamics_date_cohort_by_started_at(
    client, teacher_headers, student_headers, enrolled_assignment
):
    """Период — когорта по started_at (день включительно, naive UTC).

    Начатая до периода и завершённая внутри — исключается; начатая в периоде и
    завершённая после date_to — входит в точки/баллы и в completed; начатая в
    периоде и не завершённая — только в started периода, без точки и баллов.
    """
    student_id = await get_user_id("student")
    template_id = enrolled_assignment["test_template_id"]
    second_assignment_id = await _individual_assignment(
        client, teacher_headers, template_id, student_id
    )
    third_assignment_id = await _individual_assignment(
        client, teacher_headers, template_id, student_id
    )

    before_id, _ = await _finish(
        client, student_headers, enrolled_assignment["assignment_id"], ["42", "ABC"]
    )
    in_range_id, _ = await _finish(
        client, student_headers, second_assignment_id, ["42", "ABC"]
    )
    started_resp = await client.post(
        "/api/v1/attempts/start",
        json={"assignment_id": third_assignment_id},
        headers=student_headers,
    )
    assert started_resp.status_code in (200, 201), started_resp.text
    in_progress_id = started_resp.json()["attempt_id"]

    async with AsyncSessionLocal() as session:
        before = (
            await session.execute(select(AttemptRow).where(AttemptRow.id == before_id))
        ).scalar_one()
        # Начата до периода, завершена внутри периода — не входит в когорту.
        before.started_at = datetime(2026, 3, 9, 23, 50)
        before.finished_at = datetime(2026, 3, 10, 9, 0)
        in_range = (
            await session.execute(select(AttemptRow).where(AttemptRow.id == in_range_id))
        ).scalar_one()
        # Начата в периоде, завершена после date_to — входит в когорту целиком.
        in_range.started_at = datetime(2026, 3, 10, 22, 0)
        in_range.finished_at = datetime(2026, 3, 12, 8, 0)
        in_progress = (
            await session.execute(
                select(AttemptRow).where(AttemptRow.id == in_progress_id)
            )
        ).scalar_one()
        # Начата в периоде, не завершена.
        in_progress.started_at = datetime(2026, 3, 11, 10, 0)
        in_progress.finished_at = None
        await session.commit()

    body = await _dynamics(
        client,
        teacher_headers,
        student_id=student_id,
        date_from="2026-03-10",
        date_to="2026-03-11",
    )

    # Точки и баллы — только завершённая попытка когорты (in_range_id).
    assert body["denominator"]["attempts_count"] == 1
    points = body["attempts"]
    assert [point["attempt_id"] for point in points] == [in_range_id]
    assert points[0]["score"] == 2.0
    assert points[0]["raw_score_percent"] == 100.0
    assert body["group_series"]["attempts_count"] == 1

    # Тепловая карта и graded-наблюдения не содержат before и in_progress.
    heatmap = {task["number"]: task for task in body["task_heatmap"]["tasks"]}
    assert body["denominator"]["graded_observations"] == 2
    assert heatmap[1]["attempts_count"] == 1
    assert heatmap[2]["attempts_count"] == 1
    assert heatmap[1]["correct_count"] == 1
    assert heatmap[2]["correct_count"] == 1

    # Тот же стартовый срез в group_time_series, корзины по started_at.
    series = body["group_time_series"]
    assert [row["period_start"] for row in series] == ["2026-03-10", "2026-03-11"]
    day_one, day_two = series
    # Попытка before (старт 03-09) и завершённая после даты in_range учитываются
    # только по дате старта: 03-10 = in_range (1 started / 1 completed).
    assert day_one["started"] == 1
    assert day_one["completed"] == 1
    assert day_one["completion_rate"] == 100.0
    assert day_one["attempts"] == 1
    assert day_one["scored_attempts"] == 1
    assert day_one["students_count"] == 1
    assert day_one["avg_score"] == 100.0
    # in_progress начата 03-11: только started, без completed и баллов.
    assert day_two["started"] == 1
    assert day_two["completed"] == 0
    assert day_two["completion_rate"] == 0.0
    assert day_two["attempts"] == 0
    assert day_two["scored_attempts"] == 0
    assert day_two["students_count"] == 0
    assert day_two["avg_score"] is None


async def test_dynamics_group_time_series_week_utc_and_group_isolation(
    client, admin_headers, teacher_headers, student_headers, auth_headers, enrolled_assignment
):
    """Week time-series: неделя с понедельника UTC и изоляция групп."""
    group_one = enrolled_assignment["group_id"]
    student_one_id = await get_user_id("student")
    first_id, _ = await _finish(
        client, student_headers, enrolled_assignment["assignment_id"], ["42", "ABC"]
    )

    # Вторая группа того же учителя с другим учеником.
    group_two = await create_group(client, teacher_headers, name="вторая группа")
    assignment_two = await create_assignment(
        client, teacher_headers, enrolled_assignment["test_template_id"], group_two
    )
    _, second_headers = await _create_student(
        client, admin_headers, auth_headers, "pupil_week"
    )
    invite_two = await get_group_invite_code(client, teacher_headers, group_two)
    await _join_group(client, second_headers, invite_two)
    second_id, _ = await _finish(
        client, second_headers, assignment_two, ["wrong", "wrong"]
    )

    async with AsyncSessionLocal() as session:
        first = (
            await session.execute(select(AttemptRow).where(AttemptRow.id == first_id))
        ).scalar_one()
        # Воскресенье 23:30 UTC → ISO-неделя с понедельника 2026-03-09.
        first.started_at = datetime(2026, 3, 15, 23, 30)
        first.finished_at = datetime(2026, 3, 15, 23, 45)
        second = (
            await session.execute(select(AttemptRow).where(AttemptRow.id == second_id))
        ).scalar_one()
        # Понедельник 00:10 UTC → следующая неделя.
        second.started_at = datetime(2026, 3, 16, 0, 10)
        second.finished_at = datetime(2026, 3, 16, 0, 20)
        await session.commit()

    params = {
        "period_granularity": "week",
        "date_from": "2026-03-09",
        "date_to": "2026-03-22",
    }
    first_group = await _dynamics(client, teacher_headers, group_id=group_one, **params)
    assert first_group["group_time_series"] and len(first_group["group_time_series"]) == 2
    week_one, week_two = first_group["group_time_series"]
    assert week_one["period_start"] == "2026-03-09"
    assert week_one["period_end"] == "2026-03-16"
    assert week_one["started"] == 1
    assert week_one["completed"] == 1
    assert week_one["completion_rate"] == 100.0
    assert week_one["attempts"] == 1
    assert week_one["students_count"] == 1
    assert week_one["avg_score"] == 100.0
    # Чужой ученик второй группы не протекает в срез первой группы.
    assert week_two["period_start"] == "2026-03-16"
    assert week_two["started"] == 0
    assert week_two["attempts"] == 0
    assert week_two["students_count"] == 0
    assert week_two["avg_score"] is None

    second_group = await _dynamics(client, teacher_headers, group_id=group_two, **params)
    second_weeks = second_group["group_time_series"]
    assert second_weeks[0]["started"] == 0
    assert second_weeks[0]["students_count"] == 0
    assert second_weeks[1]["started"] == 1
    assert second_weeks[1]["attempts"] == 1
    assert second_weeks[1]["avg_score"] == 0.0

    # В student-срезе только попытки выбранного ученика.
    student_one = await _dynamics(
        client, teacher_headers, student_id=student_one_id, **params
    )
    assert student_one["group_time_series"][0]["attempts"] == 1
    assert student_one["group_time_series"][1]["started"] == 0


async def test_dynamics_time_series_validation_and_limit(
    client, teacher_headers, student_headers, enrolled_assignment, monkeypatch
):
    """Неверная гранулярность и слишком длинный период → 422."""
    await _finish(
        client, student_headers, enrolled_assignment["assignment_id"], ["42", "ABC"]
    )
    bad = await client.get(
        DYNAMICS_URL,
        params={"subject": "informatics", "period_granularity": "month"},
        headers=teacher_headers,
    )
    assert bad.status_code == 422

    month = await _dynamics(
        client, teacher_headers, date_from="2026-03-01", date_to="2026-03-31"
    )
    assert month["period_granularity"] == "day"
    assert len(month["group_time_series"]) == 31

    monkeypatch.setattr("app.services.analytics.MAX_TIME_SERIES_PERIODS", 2)
    too_long = await client.get(
        DYNAMICS_URL,
        params={
            "subject": "informatics",
            "date_from": "2026-03-01",
            "date_to": "2026-03-10",
        },
        headers=teacher_headers,
    )
    assert too_long.status_code == 422
    assert "периодов" in too_long.json()["detail"]


async def test_dynamics_pending_partial_and_graded_denominator(
    client, teacher_headers, student_headers, enrolled_assignment
):
    """pending вне graded-знаменателя; partial и raw/mastery считаются раздельно."""
    attempt_id, tasks = await _finish(
        client, student_headers, enrolled_assignment["assignment_id"], ["42", "ABC"]
    )
    first_task_id = tasks[0]["task_id"]
    second_task_id = tasks[1]["task_id"]
    # 0.5 из 1 — частичный балл; второй ответ уходит на проверку.
    await _set_answer(attempt_id, first_task_id, status="partial", points=0.5)
    await _set_answer(attempt_id, second_task_id, status="на_проверке", points=0.0)

    body = await _dynamics(client, teacher_headers)
    points = body["attempts"]
    assert len(points) == 1
    point = points[0]
    assert point["score"] == 0.5
    assert point["graded_max_score"] == 1.0
    assert point["max_score"] == 2
    assert point["raw_score_percent"] == 50.0
    assert point["pending_count"] == 1
    assert point["graded_count"] == 1

    heatmap = {task["number"]: task for task in body["task_heatmap"]["tasks"]}
    assert heatmap[1]["partial_count"] == 1
    assert heatmap[1]["earned_points"] == 0.5
    assert heatmap[1]["max_points_total"] == 1.0
    assert heatmap[1]["raw_score_percent"] == 50.0
    assert heatmap[1]["pending_count"] == 0
    assert heatmap[1]["mastery_percent"] is not None

    # Pending не становится неверным ответом и не даёт raw-процент.
    assert heatmap[2]["pending_count"] == 1
    assert heatmap[2]["graded_count"] == 0
    assert heatmap[2]["earned_points"] == 0
    assert heatmap[2]["max_points_total"] == 0
    assert heatmap[2]["raw_score_percent"] is None
    assert heatmap[2]["mastery_percent"] is None
    assert heatmap[2]["incorrect_count"] == 0
    # Знаменатели: pending отдельно от graded-наблюдений.
    assert body["denominator"]["graded_observations"] == 1
    assert body["denominator"]["pending_observations"] == 1


async def test_dynamics_access_and_params_isolation(
    client, admin_headers, teacher_headers, student_headers, make_user, auth_headers,
    enrolled_assignment,
):
    """IDOR, предметная изоляция и валидация параметров."""
    student_id = await get_user_id("student")
    group_id = enrolled_assignment["group_id"]
    template_id = enrolled_assignment["test_template_id"]

    # Чужой ученик по прямому student_id → 403.
    await make_user("outsider", "outsiderpass", "student")
    outsider_id = await get_user_id("outsider")
    forbidden = await client.get(
        DYNAMICS_URL,
        params={"subject": "informatics", "student_id": outsider_id},
        headers=teacher_headers,
    )
    assert forbidden.status_code == 403

    # Чужая группа → 403.
    foreign_group = await create_group(client, admin_headers, name="чужая группа")
    assert (
        await client.get(
            DYNAMICS_URL,
            params={"subject": "informatics", "group_id": foreign_group},
            headers=teacher_headers,
        )
    ).status_code in (403, 404)

    # Предметная изоляция: админ видит любой предмет, но вариант другого
    # предмета по запросу informatics-среза не раскрывается.
    cross_subject = await client.get(
        DYNAMICS_URL,
        params={"subject": "history", "test_template_id": template_id},
        headers=admin_headers,
    )
    assert cross_subject.status_code == 404

    cross_assignment = await client.get(
        DYNAMICS_URL,
        params={
            "subject": "history",
            "assignment_id": enrolled_assignment["assignment_id"],
        },
        headers=admin_headers,
    )
    assert cross_assignment.status_code == 404

    # Параметры.
    both = await client.get(
        DYNAMICS_URL,
        params={
            "subject": "informatics",
            "student_id": student_id,
            "group_id": group_id,
        },
        headers=teacher_headers,
    )
    assert both.status_code == 422

    bad_rule = await client.get(
        DYNAMICS_URL,
        params={"subject": "informatics", "attempt_rule": "latest"},
        headers=teacher_headers,
    )
    assert bad_rule.status_code == 422

    bad_mode = await client.get(
        DYNAMICS_URL,
        params={"subject": "informatics", "mode": "unknown"},
        headers=teacher_headers,
    )
    assert bad_mode.status_code == 422

    bad_range = await client.get(
        DYNAMICS_URL,
        params={
            "subject": "informatics",
            "date_from": "2026-05-10",
            "date_to": "2026-05-01",
        },
        headers=teacher_headers,
    )
    assert bad_range.status_code == 422

    # Чужое назначение по прямому id → 403 (назначение чужого учителя).
    teacher2_headers = await auth_headers(
        *await make_user("teacher_x", "teachpass", "teacher")
    )
    foreign_assignment_resp = await client.post(
        "/api/v1/assignments/",
        json={"test_template_id": template_id, "student_id": student_id},
        headers=teacher2_headers,
    )
    # teacher_x не имеет прав на ученика; назначение либо запрещено, либо
    # создаётся, но срез динамики по нему недоступен первому учителю.
    if foreign_assignment_resp.status_code == 201:
        foreign_assignment_id = foreign_assignment_resp.json()["id"]
        denied = await client.get(
            DYNAMICS_URL,
            params={"subject": "informatics", "assignment_id": foreign_assignment_id},
            headers=teacher_headers,
        )
        assert denied.status_code == 403

    # Чужой учитель не видит попытки ученика первого учителя.
    await _finish(
        client, student_headers, enrolled_assignment["assignment_id"], ["42", "ABC"]
    )
    foreign_view = await _dynamics(client, teacher2_headers)
    assert foreign_view["denominator"]["attempts_count"] == 0


async def test_dynamics_heatmap_limit(
    client, teacher_headers, student_headers, enrolled_assignment, monkeypatch
):
    """Превышение лимита ячеек тепловой карты — 422, без молчаливого усечения."""
    await _finish(
        client, student_headers, enrolled_assignment["assignment_id"], ["42", "ABC"]
    )
    monkeypatch.setattr("app.services.analytics.MAX_HEATMAP_ROWS", 1)
    resp = await client.get(
        DYNAMICS_URL,
        params={"subject": "informatics"},
        headers=teacher_headers,
    )
    assert resp.status_code == 422
    assert "тепловой карты" in resp.json()["detail"]


async def test_dynamics_heatmap_limit_raises_before_cell_accumulation(
    client, teacher_headers, student_headers, enrolled_assignment, monkeypatch
):
    """Лимит ячеек проверяется при создании новой ячейки, а не после всего цикла."""
    await _finish(
        client, student_headers, enrolled_assignment["assignment_id"], ["42", "ABC"]
    )
    monkeypatch.setattr("app.services.analytics.MAX_HEATMAP_ROWS", 1)
    import app.services.analytics as analytics_module

    original = analytics_module.observation_value
    calls = 0

    def counting_observation_value(*args, **kwargs):
        nonlocal calls
        calls += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(
        analytics_module, "observation_value", counting_observation_value
    )
    resp = await client.get(
        DYNAMICS_URL,
        params={"subject": "informatics"},
        headers=teacher_headers,
    )
    assert resp.status_code == 422
    assert "тепловой карты" in resp.json()["detail"]
    # 2 вызова из baseline + 1 из первой ячейки; вторая уникальная ячейка
    # отклонена сразу при создании (без неё было бы 4 вызова).
    assert calls == 3


async def test_dynamics_loads_template_tasks_in_bulk(
    client, admin_headers, teacher_headers, student_headers, enrolled_assignment, monkeypatch
):
    """Задания всех вариантов среза загружаются одним запросом, не по варианту."""
    async def fake_fetch_kim_data(kim_number):
        return FAKE_TASKS

    monkeypatch.setattr("app.services.kege_importer.fetch_kim_variant", fake_fetch_kim_data)
    imported = await client.post(
        "/api/v1/tasks/import/889?is_public=true", headers=admin_headers
    )
    assert imported.status_code == 201, imported.text
    second_template_id = imported.json()["test_template_id"]

    student_id = await get_user_id("student")
    second_assignment_id = await _individual_assignment(
        client, teacher_headers, second_template_id, student_id
    )
    await _finish(
        client, student_headers, enrolled_assignment["assignment_id"], ["42", "ABC"]
    )
    await _finish(client, student_headers, second_assignment_id, ["wrong", "wrong"])

    import app.services.analytics as analytics_module

    def forbidden_single_loader(*args, **kwargs):
        raise AssertionError("N+1: задания вариантов должны грузиться одним запросом")

    monkeypatch.setattr(
        analytics_module, "load_task_rows", forbidden_single_loader
    )
    body = await _dynamics(client, teacher_headers, student_id=student_id)
    assert {
        item["test_template_id"] for item in body["task_heatmap"]["tasks"]
    } == {enrolled_assignment["test_template_id"], second_template_id}


async def test_dynamics_finalizes_only_accessible_scope(
    client, make_user, teacher_headers, student_headers, enrolled_assignment
):
    """Динамика закрывает просроченные попытки только доступного среза."""
    template_id = enrolled_assignment["test_template_id"]
    group_id = enrolled_assignment["group_id"]
    assignment_id = enrolled_assignment["assignment_id"]
    student_id = uuid.UUID(await get_user_id("student"))
    teacher_id = uuid.UUID(await get_user_id("teacher"))

    await make_user("teacher2scope", "teachpass", "teacher")
    await make_user("student2scope", "pupilpass", "student")
    await make_user("student3scope", "pupilpass", "student")
    teacher2_id = uuid.UUID(await get_user_id("teacher2scope"))
    student2_id = uuid.UUID(await get_user_id("student2scope"))
    student3_id = uuid.UUID(await get_user_id("student3scope"))

    now = datetime.utcnow()
    past = now - timedelta(minutes=10)
    async with AsyncSessionLocal() as session:
        history_template = TestTemplate(
            title="History finalize guard", subject="history", is_public=False
        )
        session.add(history_template)
        await session.flush()

        foreign_assignment = Assignment(
            test_template_id=template_id,
            student_id=student2_id,
            assigned_by=teacher2_id,
            deadline=past,
        )
        other_student_assignment = Assignment(
            test_template_id=template_id,
            student_id=student3_id,
            assigned_by=teacher_id,
            deadline=past,
        )
        history_assignment = Assignment(
            test_template_id=history_template.id,
            student_id=student_id,
            assigned_by=teacher_id,
            deadline=past,
        )
        session.add_all(
            [foreign_assignment, other_student_assignment, history_assignment]
        )
        scoped_assignment = (
            await session.execute(
                select(Assignment).where(Assignment.id == assignment_id)
            )
        ).scalar_one()
        scoped_assignment.deadline = past
        await session.flush()

        attempts = {
            "scoped": AttemptRow(
                assignment_id=assignment_id,
                test_template_id=template_id,
                student_id=student_id,
                started_at=now - timedelta(hours=1),
            ),
            "foreign": AttemptRow(
                assignment_id=foreign_assignment.id,
                test_template_id=template_id,
                student_id=student2_id,
                started_at=now - timedelta(hours=1),
            ),
            "other_student": AttemptRow(
                assignment_id=other_student_assignment.id,
                test_template_id=template_id,
                student_id=student3_id,
                started_at=now - timedelta(hours=1),
            ),
            "other_subject": AttemptRow(
                assignment_id=history_assignment.id,
                test_template_id=history_template.id,
                student_id=student_id,
                started_at=now - timedelta(hours=1),
            ),
        }
        session.add_all(list(attempts.values()))
        await session.flush()
        attempt_ids = {key: value.id for key, value in attempts.items()}
        await session.commit()

    async def finished_flags():
        async with AsyncSessionLocal() as session:
            rows = (
                await session.execute(
                    select(AttemptRow.id, AttemptRow.finished_at).where(
                        AttemptRow.id.in_(attempt_ids.values())
                    )
                )
            ).all()
        return {attempt_id: finished_at is not None for attempt_id, finished_at in rows}

    # Срез «вариант + ученик»: закрывается только попытка этого ученика.
    await _dynamics(
        client,
        teacher_headers,
        test_template_id=template_id,
        student_id=student_id,
    )
    flags = await finished_flags()
    assert flags[attempt_ids["scoped"]] is True
    assert flags[attempt_ids["foreign"]] is False
    assert flags[attempt_ids["other_student"]] is False
    assert flags[attempt_ids["other_subject"]] is False

    # Срез «группа» по информатике не трогает просроченную попытку по истории,
    # несмотря на то что ученик состоит в этой группе.
    await _dynamics(client, teacher_headers, group_id=group_id)
    flags = await finished_flags()
    assert flags[attempt_ids["other_subject"]] is False
    assert flags[attempt_ids["foreign"]] is False
    assert flags[attempt_ids["other_student"]] is False


async def test_dynamics_week_date_from_without_date_to_partial_week(
    client, teacher_headers, student_headers, enrolled_assignment
):
    """week + date_from без date_to: неполная неделя не теряется."""
    student_id = await get_user_id("student")
    attempt_id, _ = await _finish(
        client, student_headers, enrolled_assignment["assignment_id"], ["42", "ABC"]
    )
    async with AsyncSessionLocal() as session:
        attempt = (
            await session.execute(select(AttemptRow).where(AttemptRow.id == attempt_id))
        ).scalar_one()
        # Среда 2026-03-11 → неделя с понедельника 2026-03-09.
        attempt.started_at = datetime(2026, 3, 11, 10, 0)
        attempt.finished_at = datetime(2026, 3, 11, 11, 0)
        await session.commit()

    body = await _dynamics(
        client,
        teacher_headers,
        student_id=student_id,
        period_granularity="week",
        date_from="2026-03-11",
    )
    series = body["group_time_series"]
    assert len(series) == 1
    assert series[0]["period_start"] == "2026-03-09"
    assert series[0]["period_end"] == "2026-03-16"
    assert series[0]["started"] == 1
    assert series[0]["attempts"] == 1


async def test_dynamics_baseline_attempt_rule_uses_series_across_assignments(
    client, teacher_headers, student_headers, enrolled_assignment
):
    """Baseline mastery динамики выбирает попытки по серии варианта, не назначения."""
    template_id = enrolled_assignment["test_template_id"]
    student_id = await get_user_id("student")
    individual_id = await _individual_assignment(
        client, teacher_headers, template_id, student_id
    )
    first_id, _ = await _finish(
        client, student_headers, enrolled_assignment["assignment_id"], ["wrong", "wrong"]
    )
    second_id, _ = await _finish(
        client, student_headers, individual_id, ["42", "ABC"]
    )
    async with AsyncSessionLocal() as session:
        first = (
            await session.execute(select(AttemptRow).where(AttemptRow.id == first_id))
        ).scalar_one()
        first.started_at = datetime(2026, 3, 10, 9, 0)
        first.finished_at = datetime(2026, 3, 10, 9, 30)
        second = (
            await session.execute(select(AttemptRow).where(AttemptRow.id == second_id))
        ).scalar_one()
        second.started_at = datetime(2026, 3, 10, 10, 0)
        second.finished_at = datetime(2026, 3, 10, 10, 30)
        await session.commit()

    body = await _dynamics(
        client,
        teacher_headers,
        student_id=student_id,
        attempt_rule="last_finished",
    )
    heatmap = {task["number"]: task for task in body["task_heatmap"]["tasks"]}
    # last_finished по серии выбирает вторую попытку; baseline тоже только по ней,
    # иначе в baseline попал бы неверный ответ первой попытки и mastery < 100.
    assert heatmap[1]["correct_count"] == 1
    assert heatmap[1]["mastery_percent"] == 100.0


async def test_dynamics_group_series_students_count_excludes_pending_only(
    client, admin_headers, teacher_headers, student_headers, auth_headers, enrolled_assignment
):
    """students_count — знаменатель avg (graded); participants_count — все ученики."""
    group_id = enrolled_assignment["group_id"]
    first_attempt_id, _ = await _finish(
        client, student_headers, enrolled_assignment["assignment_id"], ["42", "ABC"]
    )
    _, second_headers = await _create_student(
        client, admin_headers, auth_headers, "pupil_pending"
    )
    invite = await get_group_invite_code(client, teacher_headers, group_id)
    await _join_group(client, second_headers, invite)
    second_attempt_id, _ = await _finish(
        client, second_headers, enrolled_assignment["assignment_id"], ["42", "ABC"]
    )
    async with AsyncSessionLocal() as session:
        answers = (
            await session.execute(
                select(StudentAnswer).where(
                    StudentAnswer.attempt_id == uuid.UUID(second_attempt_id)
                )
            )
        ).scalars().all()
        assert answers
        for answer in answers:
            answer.status = "на_проверке"
            answer.points = 0.0
            answer.is_correct = False
        first_attempt = (
            await session.execute(
                select(AttemptRow).where(AttemptRow.id == uuid.UUID(first_attempt_id))
            )
        ).scalar_one()
        first_attempt.started_at = datetime(2026, 3, 10, 9, 0)
        first_attempt.finished_at = datetime(2026, 3, 10, 10, 0)
        second_attempt = (
            await session.execute(
                select(AttemptRow).where(AttemptRow.id == uuid.UUID(second_attempt_id))
            )
        ).scalar_one()
        second_attempt.started_at = datetime(2026, 3, 11, 9, 0)
        second_attempt.finished_at = datetime(2026, 3, 11, 10, 0)
        await session.commit()

    body = await _dynamics(client, teacher_headers, group_id=group_id)
    assert body["group_series"]["students_count"] == 1
    assert body["group_series"]["participants_count"] == 2
    bucket = body["group_series"]["series"][0]
    assert bucket["students_count"] == 1
    assert bucket["participants_count"] == 2
    assert len(bucket["students"]) == 2
    assert bucket["avg_student_raw_score_percent"] == 100.0

    # group_time_series: период только с pending-учеником сохраняет его в
    # participants_count, но не в students_count; пустой период даёт оба 0.
    series_body = await _dynamics(
        client,
        teacher_headers,
        group_id=group_id,
        date_from="2026-03-10",
        date_to="2026-03-12",
    )
    graded_day, pending_day, empty_day = series_body["group_time_series"]
    assert graded_day["attempts"] == 1
    assert graded_day["students_count"] == 1
    assert graded_day["participants_count"] == 1
    assert graded_day["avg_score"] == 100.0
    assert pending_day["attempts"] == 1
    assert pending_day["scored_attempts"] == 0
    assert pending_day["students_count"] == 0
    assert pending_day["participants_count"] == 1
    assert pending_day["avg_score"] is None
    assert empty_day["attempts"] == 0
    assert empty_day["students_count"] == 0
    assert empty_day["participants_count"] == 0
    assert empty_day["avg_score"] is None


async def test_dynamics_task_number_uses_exam_number(
    client, teacher_headers, student_headers, enrolled_assignment
):
    """Номер задания — exam_number, иначе Task.number; task_id сохраняется."""
    async with AsyncSessionLocal() as session:
        task = (
            await session.execute(select(Task).where(Task.number == 1))
        ).scalars().first()
        task.exam_number = 11
        task_id = str(task.id)
        await session.commit()

    await _finish(
        client, student_headers, enrolled_assignment["assignment_id"], ["42", "ABC"]
    )
    body = await _dynamics(client, teacher_headers)
    cell = next(
        task for task in body["task_heatmap"]["tasks"] if str(task["task_id"]) == task_id
    )
    assert cell["number"] == 11
    assert cell["task_id"] == task_id
    # Другие номера остались своими.
    assert {task["number"] for task in body["task_heatmap"]["tasks"]} == {2, 11}

async def test_dynamics_trainer_draft_counts_as_stat_eligible(
    client, teacher_headers, student_headers, enrolled_assignment
):
    """trainer-черновик — точка/баллы динамики, exam-черновик — только live."""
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
    for task, answer in zip(started["tasks"], ["42", "ABC"]):
        checked = await client.post(
            f"/api/v1/attempts/{attempt_id}/check",
            json={"task_id": task["task_id"], "user_answer": answer},
            headers=student_headers,
        )
        assert checked.status_code == 200, checked.text

    body = await _dynamics(client, teacher_headers, mode="trainer")
    assert body["denominator"]["attempts_count"] == 1
    assert body["denominator"]["finished_count"] == 0
    assert body["denominator"]["draft_count"] == 1
    assert body["denominator"]["stat_eligible_count"] == 1
    point = body["attempts"][0]
    assert point["attempt_id"] == attempt_id
    assert point["is_finished"] is False
    assert point["is_draft"] is True
    assert point["stat_eligible"] is True
    assert point["score"] == 2.0
    assert point["execution_time_minutes"] is None
    assert point["selected_by_rule"] is True
    series = body["group_time_series"][0]
    assert series["started"] == 1
    assert series["completed"] == 0
    assert series["trainer_drafts"] == 1
    assert series["live"] == 0
    assert series["attempts"] == 1
    assert series["avg_score"] == 100.0

    # Контрольный черновик того же варианта остаётся live-only.
    exam_assignment_id = await create_assignment(
        client, teacher_headers, template_id, group_id
    )
    exam_started = await client.post(
        "/api/v1/attempts/start",
        json={"assignment_id": exam_assignment_id},
        headers=student_headers,
    )
    assert exam_started.status_code in (200, 201), exam_started.text
    control = await _dynamics(client, teacher_headers, mode="control")
    assert control["denominator"]["attempts_count"] == 0
    assert control["denominator"]["live_count"] == 1
    assert control["group_time_series"][0]["live"] == 1


async def test_dynamics_trainer_draft_and_finished_attempt_sort_without_none_error(
    client, teacher_headers, student_headers, enrolled_assignment
):
    """trainer-черновик (finished_at=None) и завершённая попытка в одном срезе."""
    template_id = enrolled_assignment["test_template_id"]
    group_id = enrolled_assignment["group_id"]
    trainer = await client.post(
        "/api/v1/assignments/",
        json={"test_template_id": template_id, "group_id": group_id, "mode": "trainer"},
        headers=teacher_headers,
    )
    assert trainer.status_code == 201, trainer.text
    assignment_id = trainer.json()["id"]

    finished_id, _ = await _finish(
        client, student_headers, assignment_id, ["42", "ABC"]
    )
    draft = (
        await client.post(
            "/api/v1/attempts/start",
            json={"assignment_id": assignment_id},
            headers=student_headers,
        )
    ).json()
    assert draft.get("attempt_id"), draft
    draft_id = draft["attempt_id"]

    body = await _dynamics(client, teacher_headers, mode="trainer")
    points = body["attempts"]
    assert {point["attempt_id"] for point in points} == {finished_id, draft_id}
    finished_point = next(p for p in points if p["attempt_id"] == finished_id)
    draft_point = next(p for p in points if p["attempt_id"] == draft_id)
    assert finished_point["is_finished"] is True
    assert draft_point["is_draft"] is True
    assert draft_point["is_finished"] is False
