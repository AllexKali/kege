"""API-тесты отчётов ученика: хэш-only токен и содержимое ответов в журнале."""
from datetime import date, datetime, timedelta
import uuid

from sqlalchemy import select

from app.api.student_reports import hash_report_token
from app.core.database import AsyncSessionLocal
from app.models.models import (
    AnswerAttachment,
    CalendarEvent,
    CalendarHomework,
    MediaAsset,
    StudentAnswer,
    StudentReport,
    StudentReportSnapshot,
    Task,
    TestAttempt,
    TestTemplateTask,
)
from tests.conftest import get_user_id


async def test_report_snapshot_periods_are_equal_inclusive_without_overlap(
    client, teacher_headers, enrolled_assignment
):
    """30 включительных дней: сравнение тоже 30 дней и заканчивается до начала."""
    student_id = await get_user_id("student")
    created = await client.post(
        f"/api/v1/students/{student_id}/reports",
        json={
            "period_from": "2026-01-01",
            "period_to": "2026-01-30",
            "sections_visibility": {"results": True},
        },
        headers=teacher_headers,
    )
    assert created.status_code == 200, created.text
    report_id = uuid.UUID(created.json()["id"])
    async with AsyncSessionLocal() as session:
        snapshot = await session.get(StudentReportSnapshot, report_id)
        assert snapshot is not None
        payload = snapshot.payload
    assert payload["period"] == {"from": "2026-01-01", "to": "2026-01-30"}
    assert payload["comparison_period"] == {"from": "2025-12-02", "to": "2025-12-31"}
    current_from = date.fromisoformat(payload["period"]["from"])
    current_to = date.fromisoformat(payload["period"]["to"])
    prev_from = date.fromisoformat(payload["comparison_period"]["from"])
    prev_to = date.fromisoformat(payload["comparison_period"]["to"])
    assert (current_to - current_from).days + 1 == 30
    assert (prev_to - prev_from).days + 1 == 30
    assert prev_to < current_from
    assert (current_from - prev_to).days == 1

    # Однодневный включительный период допустим: сравнение — предыдущий день.
    one_day = await client.post(
        f"/api/v1/students/{student_id}/reports",
        json={
            "period_from": "2026-02-10",
            "period_to": "2026-02-10",
            "sections_visibility": {},
        },
        headers=teacher_headers,
    )
    assert one_day.status_code == 200, one_day.text
    async with AsyncSessionLocal() as session:
        snapshot = await session.get(
            StudentReportSnapshot, uuid.UUID(one_day.json()["id"])
        )
        assert snapshot is not None
        assert snapshot.payload["comparison_period"] == {
            "from": "2026-02-09", "to": "2026-02-09",
        }


async def test_report_default_period_is_30_inclusive_days(
    client, teacher_headers, enrolled_assignment
):
    """Default отчёт/журнал: последние 30 календарных дат включая сегодня."""
    student_id = await get_user_id("student")
    today = datetime.utcnow().date()
    created = await client.post(
        f"/api/v1/students/{student_id}/reports",
        json={},
        headers=teacher_headers,
    )
    assert created.status_code == 200, created.text
    report_id = uuid.UUID(created.json()["id"])
    async with AsyncSessionLocal() as session:
        report = await session.get(StudentReport, report_id)
        snapshot = await session.get(StudentReportSnapshot, report_id)
        assert report is not None and snapshot is not None
        assert report.period_to == today
        assert report.period_from == today - timedelta(days=29)
        assert (report.period_to - report.period_from).days + 1 == 30
        payload = snapshot.payload
        current_from = date.fromisoformat(payload["period"]["from"])
        current_to = date.fromisoformat(payload["period"]["to"])
        prev_from = date.fromisoformat(payload["comparison_period"]["from"])
        prev_to = date.fromisoformat(payload["comparison_period"]["to"])
        assert (current_to - current_from).days + 1 == 30
        assert (prev_to - prev_from).days + 1 == 30
        assert prev_to == current_from - timedelta(days=1)

    # Журнал без параметров также использует 30 включительных дней (сегодня входит).
    journal = await client.get(
        f"/api/v1/students/{student_id}/journal",
        headers=teacher_headers,
    )
    assert journal.status_code == 200, journal.text


async def test_report_token_hash_only_and_list_has_no_raw_token(
    client, teacher_headers, enrolled_assignment
):
    student_id = await get_user_id("student")
    created = await client.post(
        f"/api/v1/students/{student_id}/reports",
        json={},
        headers=teacher_headers,
    )
    assert created.status_code == 200, created.text
    created_body = created.json()
    token = created_body["token"]
    report_id = uuid.UUID(created_body["id"])
    assert token

    async with AsyncSessionLocal() as session:
        report = await session.get(StudentReport, report_id)
        assert report is not None
        assert report.token_hash == hash_report_token(token)
        assert report.token_hash != token
        assert not hasattr(report, "public_token")

    listed = await client.get(
        f"/api/v1/students/{student_id}/reports", headers=teacher_headers
    )
    assert listed.status_code == 200, listed.text
    rows = listed.json()
    assert len(rows) == 1
    row = rows[0]
    assert row["id"] == created_body["id"]
    assert row["created_at"]
    assert "public_token" not in row
    assert "token" not in row
    assert "public_url" not in row
    assert token not in listed.text

    public = await client.get(f"/api/v1/public/reports/{token}")
    assert public.status_code == 200, public.text
    hashed = await client.get(f"/api/v1/public/reports/{hash_report_token(token)}")
    assert hashed.status_code == 404


async def test_journal_homework_counts_code_and_file_only_answers(
    client, teacher_headers, enrolled_assignment
):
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
        attempt = TestAttempt(
            test_template_id=template_id,
            student_id=student_id,
            assignment_id=assignment_id,
            started_at=now - timedelta(hours=1),
            finished_at=now - timedelta(minutes=30),
            score=0.0,
        )
        session.add(attempt)
        await session.flush()
        code_answer = StudentAnswer(
            attempt_id=attempt.id,
            task_id=task_ids[0],
            user_answer="",
            is_correct=False,
            status="incorrect",
            points=0.0,
            code="print(1)",
            answered_at=now - timedelta(minutes=45),
        )
        file_answer = StudentAnswer(
            attempt_id=attempt.id,
            task_id=task_ids[1],
            user_answer="",
            is_correct=False,
            status="incorrect",
            points=0.0,
            answered_at=now - timedelta(minutes=40),
        )
        session.add_all([code_answer, file_answer])
        await session.flush()
        asset = MediaAsset(
            filename="solution.png",
            content_type="image/png",
            size=10,
            storage_path="test/journal-solution.png",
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
        f"/api/v1/students/{student_id}/journal",
        params={
            "date_from": (now - timedelta(days=1)).date().isoformat(),
            "date_to": (now + timedelta(days=1)).date().isoformat(),
        },
        headers=teacher_headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["homework"]) == 1
    homework = body["homework"][0]
    assert homework["total_tasks"] == 2
    assert homework["solved_tasks"] == 2
    assert homework["submitted"] is True
    assert sum(item["solved"] for item in body["task_numbers"]) == 2


async def test_journal_homework_uses_latest_finished_attempt_not_new_draft(
    client, teacher_headers, enrolled_assignment
):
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
            score=1.0,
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
        session.add_all([
            StudentAnswer(
                attempt_id=finished.id,
                task_id=task_ids[0],
                user_answer="42",
                is_correct=True,
                status="correct",
                points=1.0,
                answered_at=now - timedelta(minutes=40),
            ),
            StudentAnswer(
                attempt_id=draft.id,
                task_id=task_ids[1],
                user_answer="ABC",
                is_correct=True,
                status="correct",
                points=1.0,
                answered_at=now - timedelta(minutes=5),
            ),
        ])
        await session.commit()

    response = await client.get(
        f"/api/v1/students/{student_id}/journal",
        params={
            "date_from": (now - timedelta(days=1)).date().isoformat(),
            "date_to": (now + timedelta(days=1)).date().isoformat(),
        },
        headers=teacher_headers,
    )
    assert response.status_code == 200, response.text
    homework = response.json()["homework"][0]
    assert homework["total_tasks"] == 2
    assert homework["solved_tasks"] == 1
    assert homework["submitted"] is False
    assert homework["score"] == 1.0


async def test_journal_homework_ignores_draft_and_matches_group_journal(
    client, teacher_headers, enrolled_assignment
):
    """Черновик не засчитывает ДЗ решённым; журнал ученика согласован с группой."""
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
            title="Занятие с ДЗ и черновиком",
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
        session.add_all([
            StudentAnswer(
                attempt_id=draft.id,
                task_id=task_id,
                user_answer="42",
                is_correct=True,
                status="correct",
                points=1.0,
                answered_at=now - timedelta(minutes=5),
            )
            for task_id in task_ids
        ])
        await session.commit()

    params = {
        "date_from": (now - timedelta(days=1)).date().isoformat(),
        "date_to": (now + timedelta(days=1)).date().isoformat(),
    }
    student_resp = await client.get(
        f"/api/v1/students/{student_id}/journal",
        params=params,
        headers=teacher_headers,
    )
    assert student_resp.status_code == 200, student_resp.text
    homework = student_resp.json()["homework"][0]
    assert homework["solved_tasks"] == 0
    assert homework["submitted"] is False
    assert homework["on_time"] is False
    assert homework["score"] == 0.0

    group_resp = await client.get(
        f"/api/v1/groups/{group_id}/journal",
        params=params,
        headers=teacher_headers,
    )
    assert group_resp.status_code == 200, group_resp.text
    statuses = group_resp.json()["homework_status"]
    assert len(statuses) == 1
    group_row = statuses[0]
    assert group_row["solved_tasks"] == homework["solved_tasks"] == 0
    assert group_row["submitted"] is homework["submitted"] is False

async def test_journal_trainer_draft_counts_for_progress_and_matches_group(
    client, teacher_headers, enrolled_assignment
):
    """trainer-черновик с ответами считается сданным в ДЗ, но finished=false."""
    group_id = enrolled_assignment["group_id"]
    template_id = enrolled_assignment["test_template_id"]
    student_id = uuid.UUID(await get_user_id("student"))
    teacher_id = uuid.UUID(await get_user_id("teacher"))
    now = datetime.utcnow().replace(microsecond=0)

    trainer = await client.post(
        "/api/v1/assignments/",
        json={"test_template_id": template_id, "group_id": group_id, "mode": "trainer"},
        headers=teacher_headers,
    )
    assert trainer.status_code == 201, trainer.text
    assignment_id = trainer.json()["id"]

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
        event = CalendarEvent(
            created_by=teacher_id,
            group_id=group_id,
            title="Занятие с тренировочным ДЗ",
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
                title="ДЗ trainer",
            )
        )
        draft = TestAttempt(
            test_template_id=template_id,
            student_id=student_id,
            assignment_id=assignment_id,
            started_at=now - timedelta(minutes=10),
            finished_at=None,
            score=None,
        )
        session.add(draft)
        await session.flush()
        session.add_all([
            StudentAnswer(
                attempt_id=draft.id,
                task_id=task_id,
                user_answer="42",
                is_correct=True,
                status="correct",
                points=1.0,
                answered_at=now - timedelta(minutes=5),
            )
            for task_id in task_ids
        ])
        await session.commit()

    params = {
        "date_from": (now - timedelta(days=1)).date().isoformat(),
        "date_to": (now + timedelta(days=1)).date().isoformat(),
    }
    student_resp = await client.get(
        f"/api/v1/students/{student_id}/journal",
        params=params,
        headers=teacher_headers,
    )
    assert student_resp.status_code == 200, student_resp.text
    body = student_resp.json()
    homework = body["homework"][0]
    assert homework["total_tasks"] == 2
    assert homework["solved_tasks"] == 2
    assert homework["submitted"] is True
    assert homework["finished"] is False
    assert homework["status"] in {"draft", "in_progress"}
    assert homework["stat_eligible"] is True
    assert homework["mode"] == "trainer"
    assert body["durations"] == []
    result = next(item for item in body["results"] if item["assignment_id"] == assignment_id)
    assert result["finished"] is False
    assert result["stat_eligible"] is True
    assert result["is_live_only"] is False
    assert body["dynamics"][-1]["finished"] is False

    group_resp = await client.get(
        f"/api/v1/groups/{group_id}/journal",
        params=params,
        headers=teacher_headers,
    )
    assert group_resp.status_code == 200, group_resp.text
    statuses = group_resp.json()["homework_status"]
    assert len(statuses) == 1
    group_row = statuses[0]
    assert group_row["solved_tasks"] == homework["solved_tasks"] == 2
    assert group_row["submitted"] is homework["submitted"] is True
    assert group_row["finished"] is homework["finished"] is False
    assert group_row["status"] == homework["status"]
    assert group_row["stat_eligible"] is True
    # Балл trainer-черновика берётся из graded StudentAnswer.points (attempt.score=None).
    assert homework["score"] == 2.0
    assert result["score"] == 2.0
    assert body["dynamics"][-1]["score"] == 2.0
    assert group_row["score"] == 2.0


async def test_journal_trainer_draft_uses_answers_score_after_put_answers(
    client, student_headers, teacher_headers, enrolled_assignment
):
    """PUT /answers не синхронизирует attempt.score; журнал/динамика считают graded points."""
    group_id = enrolled_assignment["group_id"]
    template_id = enrolled_assignment["test_template_id"]
    student_id = await get_user_id("student")
    now = datetime.utcnow().replace(microsecond=0)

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

    response = await client.get(
        f"/api/v1/students/{student_id}/journal",
        params={
            "date_from": (now - timedelta(days=1)).date().isoformat(),
            "date_to": (now + timedelta(days=1)).date().isoformat(),
        },
        headers=teacher_headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    result = next(item for item in body["results"] if item["assignment_id"] == assignment_id)
    assert result["score"] == 1.0
    assert result["finished"] is False
    assert result["is_finished"] is False
    assert result["stat_eligible"] is True
    dynamic = next(item for item in body["dynamics"] if item["attempt_id"] == attempt_id)
    assert dynamic["score"] == 1.0
    assert dynamic["finished"] is False
    assert body["durations"] == []


async def test_journal_task_numbers_excludes_pending_from_graded_denominator(
    client, teacher_headers, enrolled_assignment
):
    """task_numbers/task_activity: pending отдельно, не в graded total/correct_share."""
    assignment_id = enrolled_assignment["assignment_id"]
    template_id = enrolled_assignment["test_template_id"]
    student_id = uuid.UUID(await get_user_id("student"))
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
        attempt = TestAttempt(
            test_template_id=template_id,
            student_id=student_id,
            assignment_id=assignment_id,
            started_at=now - timedelta(hours=1),
            finished_at=now - timedelta(minutes=30),
            score=1.0,
        )
        session.add(attempt)
        await session.flush()
        session.add_all([
            StudentAnswer(
                attempt_id=attempt.id,
                task_id=task_ids[0],
                user_answer="42",
                is_correct=True,
                status="correct",
                points=1.0,
                answered_at=now - timedelta(minutes=50),
            ),
            StudentAnswer(
                attempt_id=attempt.id,
                task_id=task_ids[1],
                user_answer="пишу решение",
                is_correct=False,
                status="на_проверке",
                points=0.0,
                answered_at=now - timedelta(minutes=45),
            ),
        ])
        await session.commit()

    response = await client.get(
        f"/api/v1/students/{student_id}/journal",
        params={
            "date_from": (now - timedelta(days=1)).date().isoformat(),
            "date_to": (now + timedelta(days=1)).date().isoformat(),
        },
        headers=teacher_headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    numbers = {row["number"]: row for row in body["task_numbers"]}
    assert numbers[1]["total"] == 1
    assert numbers[1]["correct"] == 1
    assert numbers[1]["solved"] == 1
    assert numbers[1]["pending_count"] == 0
    assert numbers[1]["correct_share"] == 1.0
    assert numbers[2]["total"] == 0
    assert numbers[2]["correct"] == 0
    assert numbers[2]["solved"] == 0
    assert numbers[2]["pending_count"] == 1
    assert numbers[2]["correct_share"] == 0

    activity = {row["number"]: row for row in body["task_activity"]}
    assert activity[1]["total"] == 1
    assert activity[1]["correct"] == 1
    assert activity[1]["solved"] == 1
    assert activity[1]["pending_count"] == 0
    assert activity[2]["total"] == 0
    assert activity[2]["correct"] == 0
    assert activity[2]["solved"] == 0
    assert activity[2]["pending_count"] == 1


async def test_journal_empty_pending_answer_not_counted_in_pending(
    client, teacher_headers, enrolled_assignment
):
    """Пустой StudentAnswer(status='на_проверке') не попадает в pending_count."""
    assignment_id = enrolled_assignment["assignment_id"]
    template_id = enrolled_assignment["test_template_id"]
    student_id = uuid.UUID(await get_user_id("student"))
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
        attempt = TestAttempt(
            test_template_id=template_id,
            student_id=student_id,
            assignment_id=assignment_id,
            started_at=now - timedelta(hours=1),
            finished_at=now - timedelta(minutes=30),
            score=0.0,
        )
        session.add(attempt)
        await session.flush()
        session.add(StudentAnswer(
            attempt_id=attempt.id,
            task_id=task_ids[0],
            user_answer="   ",
            is_correct=False,
            status="на_проверке",
            points=0.0,
            answered_at=now - timedelta(minutes=45),
        ))
        await session.commit()

    response = await client.get(
        f"/api/v1/students/{student_id}/journal",
        params={
            "date_from": (now - timedelta(days=1)).date().isoformat(),
            "date_to": (now + timedelta(days=1)).date().isoformat(),
        },
        headers=teacher_headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    for row in body["task_numbers"]:
        assert row["pending_count"] == 0
        assert row["total"] == 0
        assert row["solved"] == 0
    for row in body["task_activity"]:
        assert row["pending_count"] == 0
        assert row["total"] == 0
        assert row["solved"] == 0


async def test_journal_homework_live_only_exam_shows_in_progress_not_not_started(
    client, teacher_headers, enrolled_assignment
):
    """Live-only exam/simulation: статус из последней физической, прогресс из stat-eligible."""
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
        event = CalendarEvent(
            created_by=teacher_id,
            group_id=group_id,
            title="Занятие с live-only ДЗ",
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
                title="ДЗ exam live",
            )
        )
        live_attempt = TestAttempt(
            test_template_id=template_id,
            student_id=student_id,
            assignment_id=assignment_id,
            started_at=now - timedelta(minutes=10),
            finished_at=None,
            score=None,
        )
        session.add(live_attempt)
        await session.flush()
        session.add(StudentAnswer(
            attempt_id=live_attempt.id,
            task_id=task_ids[0],
            user_answer="42",
            is_correct=True,
            status="correct",
            points=1.0,
            answered_at=now - timedelta(minutes=5),
        ))
        await session.commit()

    params = {
        "date_from": (now - timedelta(days=1)).date().isoformat(),
        "date_to": (now + timedelta(days=1)).date().isoformat(),
    }
    student_resp = await client.get(
        f"/api/v1/students/{student_id}/journal",
        params=params,
        headers=teacher_headers,
    )
    assert student_resp.status_code == 200, student_resp.text
    homework = student_resp.json()["homework"][0]
    assert homework["status"] == "in_progress"
    assert homework["mode"] == "exam"
    assert homework["finished"] is False
    assert homework["is_finished"] is False
    assert homework["is_draft"] is True
    assert homework["is_live_only"] is True
    assert homework["stat_eligible"] is False
    assert homework["submitted"] is False
    assert homework["on_time"] is False
    assert homework["solved_tasks"] == 0
    assert homework["score"] is None

    group_resp = await client.get(
        f"/api/v1/groups/{group_id}/journal",
        params=params,
        headers=teacher_headers,
    )
    assert group_resp.status_code == 200, group_resp.text
    statuses = group_resp.json()["homework_status"]
    assert len(statuses) == 1
    group_row = statuses[0]
    for field in (
        "status", "mode", "finished", "is_finished", "is_draft",
        "is_live_only", "stat_eligible", "submitted", "on_time",
        "solved_tasks", "score",
    ):
        assert group_row[field] == homework[field], field
    assert group_row["status"] == "in_progress"
    assert group_row["is_live_only"] is True
    assert group_row["stat_eligible"] is False
    assert group_row["submitted"] is False


async def test_journal_homework_without_attempt_is_not_started(
    client, teacher_headers, enrolled_assignment
):
    """ДЗ без попытки: status=not_started, finished=false, is_draft=false."""
    group_id = enrolled_assignment["group_id"]
    assignment_id = enrolled_assignment["assignment_id"]
    student_id = uuid.UUID(await get_user_id("student"))
    teacher_id = uuid.UUID(await get_user_id("teacher"))
    now = datetime.utcnow().replace(microsecond=0)

    async with AsyncSessionLocal() as session:
        event = CalendarEvent(
            created_by=teacher_id,
            group_id=group_id,
            title="Занятие без попытки",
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
                title="ДЗ без попытки",
            )
        )
        await session.commit()

    params = {
        "date_from": (now - timedelta(days=1)).date().isoformat(),
        "date_to": (now + timedelta(days=1)).date().isoformat(),
    }
    student_resp = await client.get(
        f"/api/v1/students/{student_id}/journal",
        params=params,
        headers=teacher_headers,
    )
    assert student_resp.status_code == 200, student_resp.text
    homework = student_resp.json()["homework"][0]
    assert homework["status"] == "not_started"
    assert homework["finished"] is False
    assert homework["is_finished"] is False
    assert homework["is_draft"] is False
    assert homework["stat_eligible"] is False
    assert homework["score"] is None

    group_resp = await client.get(
        f"/api/v1/groups/{group_id}/journal",
        params=params,
        headers=teacher_headers,
    )
    assert group_resp.status_code == 200, group_resp.text
    group_row = group_resp.json()["homework_status"][0]
    assert group_row["status"] == "not_started"
    assert group_row["finished"] is False
    assert group_row["is_finished"] is False
    assert group_row["is_draft"] is False
    assert group_row["stat_eligible"] is False
    assert group_row["score"] is None


async def test_journal_daily_dynamics_aggregates_all_attempts_by_utc_day(
    client, teacher_headers, enrolled_assignment
):
    # daily_dynamics: all attempts (incl unfinished/live-only) aggregated by UTC started_at day.
    assignment_id = enrolled_assignment["assignment_id"]
    template_id = enrolled_assignment["test_template_id"]
    student_id = uuid.UUID(await get_user_id("student"))
    day1 = datetime(2026, 3, 10, 10, 0, 0)
    day1_late = datetime(2026, 3, 10, 23, 30, 0)
    day2 = datetime(2026, 3, 11, 9, 0, 0)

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
        finished = TestAttempt(
            test_template_id=template_id,
            student_id=student_id,
            assignment_id=assignment_id,
            started_at=day1,
            finished_at=day1 + timedelta(hours=1),
            score=1.0,
        )
        live_only = TestAttempt(
            test_template_id=template_id,
            student_id=student_id,
            assignment_id=assignment_id,
            started_at=day1_late,
            finished_at=None,
            score=None,
        )
        another_day = TestAttempt(
            test_template_id=template_id,
            student_id=student_id,
            assignment_id=assignment_id,
            started_at=day2,
            finished_at=None,
            score=None,
        )
        session.add_all([finished, live_only, another_day])
        await session.flush()
        session.add_all([
            # day1 finished: correct + incorrect => solved 2, correct 1
            StudentAnswer(attempt_id=finished.id, task_id=task_ids[0], user_answer="42", is_correct=True, status="correct", points=1.0, answered_at=day1 + timedelta(minutes=5)),
            StudentAnswer(attempt_id=finished.id, task_id=task_ids[1], user_answer="x", is_correct=False, status="incorrect", points=0.0, answered_at=day1 + timedelta(minutes=6)),
            # day1 live-only unfinished: partial + pending-with-content => solved 2, correct 0
            StudentAnswer(attempt_id=live_only.id, task_id=task_ids[0], user_answer="1", is_correct=False, status="partial", points=0.5, answered_at=day1_late + timedelta(minutes=1)),
            StudentAnswer(attempt_id=live_only.id, task_id=task_ids[1], user_answer="essay", is_correct=False, status="на_проверке", points=0.0, answered_at=day1_late + timedelta(minutes=2)),
            # day2: empty answer should not count, correct counts
            StudentAnswer(attempt_id=another_day.id, task_id=task_ids[0], user_answer="   ", is_correct=False, status="incorrect", points=0.0, answered_at=day2 + timedelta(minutes=1)),
            StudentAnswer(attempt_id=another_day.id, task_id=task_ids[1], user_answer="ok", is_correct=True, status="correct", points=1.0, answered_at=day2 + timedelta(minutes=2)),
        ])
        await session.commit()

    response = await client.get(
        f"/api/v1/students/{student_id}/journal",
        params={"date_from": "2026-03-10", "date_to": "2026-03-11"},
        headers=teacher_headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["daily_dynamics"] == [
        {"date": "2026-03-10", "tasks_solved": 4, "tasks_correct": 1},
        {"date": "2026-03-11", "tasks_solved": 1, "tasks_correct": 1},
    ]
    # Old dynamics: only stat-eligible points (finished exam). Unfinished exam is live-only => excluded.
    assert len(body["dynamics"]) == 1
    assert body["dynamics"][0]["date"] == "2026-03-10"
    assert body["dynamics"][0]["stat_eligible"] is True
    assert body["dynamics"][0]["attempt_id"] == str(finished.id)


async def test_journal_daily_dynamics_includes_finished_exam_and_live_only_and_keeps_old_dynamics_semantics(
    client, teacher_headers, enrolled_assignment
):
    # Compatibility: dynamics keeps stat-eligible semantics; daily_dynamics includes live-only.
    assignment_id = enrolled_assignment["assignment_id"]
    template_id = enrolled_assignment["test_template_id"]
    student_id = uuid.UUID(await get_user_id("student"))
    started = datetime(2026, 4, 1, 12, 0, 0)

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
        finished_exam = TestAttempt(test_template_id=template_id, student_id=student_id, assignment_id=assignment_id,
                                    started_at=started, finished_at=started + timedelta(minutes=30), score=1.0)
        live_only_exam = TestAttempt(test_template_id=template_id, student_id=student_id, assignment_id=assignment_id,
                                     started_at=started + timedelta(hours=1), finished_at=None, score=None)
        session.add_all([finished_exam, live_only_exam])
        await session.flush()
        session.add_all([
            StudentAnswer(attempt_id=finished_exam.id, task_id=task_ids[0], user_answer="42", is_correct=True, status="correct", points=1.0, answered_at=started + timedelta(minutes=1)),
            StudentAnswer(attempt_id=live_only_exam.id, task_id=task_ids[0], user_answer="wrong", is_correct=False, status="incorrect", points=0.0, answered_at=started + timedelta(hours=1, minutes=1)),
        ])
        await session.commit()

    response = await client.get(
        f"/api/v1/students/{student_id}/journal",
        params={"date_from": "2026-04-01", "date_to": "2026-04-01"},
        headers=teacher_headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["daily_dynamics"] == [{"date": "2026-04-01", "tasks_solved": 2, "tasks_correct": 1}]
    # old dynamics only finished exam (stat-eligible)
    assert [d["attempt_id"] for d in body["dynamics"]] == [str(finished_exam.id)]
    assert all(d["stat_eligible"] is True for d in body["dynamics"])


async def test_public_snapshot_contains_daily_dynamics_when_dynamics_visible_and_old_payload_still_served(
    client, teacher_headers, enrolled_assignment
):
    # Public report: new snapshot has daily_dynamics; old payload without field still served.
    student_id = await get_user_id("student")
    created = await client.post(
        f"/api/v1/students/{student_id}/reports",
        json={"period_from": "2026-01-01", "period_to": "2026-01-30", "sections_visibility": {"dynamics": True}},
        headers=teacher_headers,
    )
    assert created.status_code == 200, created.text
    body = created.json()
    token = body["token"]
    report_id = uuid.UUID(body["id"])

    public = await client.get(f"/api/v1/public/reports/{token}")
    assert public.status_code == 200, public.text
    payload = public.json()
    assert "dynamics" in payload
    assert "daily_dynamics" in payload
    assert isinstance(payload["daily_dynamics"], list)
    assert payload["comparison"]["dynamics"] == []
    assert payload["comparison"]["daily_dynamics"] == []

    # Simulate old snapshot without daily_dynamics
    async with AsyncSessionLocal() as session:
        snapshot = await session.get(StudentReportSnapshot, report_id)
        assert snapshot is not None
        old_payload = dict(snapshot.payload)
        old_payload.pop("daily_dynamics", None)
        old_payload.get("comparison", {}).pop("daily_dynamics", None)
        snapshot.payload = old_payload
        await session.commit()

    public_old = await client.get(f"/api/v1/public/reports/{token}")
    assert public_old.status_code == 200, public_old.text
    old = public_old.json()
    assert "dynamics" in old
    assert "daily_dynamics" not in old
    assert "daily_dynamics" not in old.get("comparison", {})


async def test_public_snapshot_omits_daily_dynamics_when_dynamics_not_visible(
    client, teacher_headers, enrolled_assignment
):
    student_id = await get_user_id("student")
    created = await client.post(
        f"/api/v1/students/{student_id}/reports",
        json={"period_from": "2026-01-01", "period_to": "2026-01-30", "sections_visibility": {"results": True}},
        headers=teacher_headers,
    )
    assert created.status_code == 200, created.text
    public = await client.get(f"/api/v1/public/reports/{created.json()['token']}")
    assert public.status_code == 200, public.text
    payload = public.json()
    assert "results" in payload
    assert "dynamics" not in payload
    assert "daily_dynamics" not in payload
