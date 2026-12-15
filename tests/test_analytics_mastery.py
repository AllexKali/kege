"""Тесты отчёта «успешность по номерам заданий» (/api/v1/analytics/task-mastery)."""
from datetime import datetime, timedelta
from typing import Iterable, List, Optional
import uuid

from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.models.models import (
    AnswerAttachment,
    Assignment,
    MediaAsset,
    StudentAnswer,
    Task,
    TestAttempt,
    TestTemplateTask,
    group_students,
)
from tests.conftest import create_assignment, create_group, get_user_id

URL = "/api/v1/analytics/task-mastery?subject=informatics"


async def _student(make_user, auth_headers, username: str) -> uuid.UUID:
    user, password = await make_user(username, "studentpass", "student")
    await auth_headers(user, password)
    return uuid.UUID(await get_user_id(user))


async def _join_group(group_id: int, student_id: uuid.UUID) -> None:
    async with AsyncSessionLocal() as session:
        await session.execute(group_students.insert().values(group_id=group_id, student_id=student_id))
        await session.commit()


async def _task(number: int, *, exam_number: Optional[int] = None, max_score: Optional[float] = None) -> uuid.UUID:
    async with AsyncSessionLocal() as session:
        task = Task(
            subject="informatics",
            number=number,
            exam_number=exam_number if exam_number is not None else number,
            text="<p>Задание</p>",
            key="1",
            max_score=max_score,
        )
        session.add(task)
        await session.flush()
        await session.commit()  # иначе insert откатится при выходе из async with
        return task.id


async def _answers(
    student_id: uuid.UUID,
    template_id: int,
    task_id: uuid.UUID,
    statuses: Iterable[str],
    *,
    days_ago: int = 0,
    finished: bool = True,
    assignment_id: Optional[int] = None,
    points: Optional[float] = None,
    scores: Optional[Iterable[Optional[float]]] = None,
) -> None:
    async with AsyncSessionLocal() as session:
        at = datetime.utcnow() - timedelta(days=days_ago)
        score_values: List[Optional[float]] = list(scores) if scores is not None else []
        for index, status in enumerate(statuses):
            if scores is not None:
                finished_at = at - timedelta(minutes=(len(statuses) - 1 - index)) if finished else None
                started_at = (finished_at or at) - timedelta(minutes=10)
            else:
                finished_at = at if finished else None
                started_at = at - timedelta(minutes=index)
            attempt = TestAttempt(
                test_template_id=template_id,
                student_id=student_id,
                assignment_id=assignment_id,
                started_at=started_at,
                finished_at=finished_at,
                score=score_values[index] if index < len(score_values) else None,
            )
            session.add(attempt)
            await session.flush()
            earned = points if points is not None else (1.0 if status == "correct" else 0.0)
            session.add(
                StudentAnswer(
                    attempt_id=attempt.id,
                    task_id=task_id,
                    user_answer="1" if status != "incorrect" else "0",
                    is_correct=status == "correct",
                    status=status,
                    points=earned,
                    answered_at=at,
                )
            )
        await session.commit()


def _number(body: dict, task_number: int) -> dict:
    return next(item for item in body["numbers"] if item["task_number"] == task_number)


async def test_all_saved_answers_and_shrinkage(
    client, make_user, auth_headers, teacher_headers, seeded_variant
):
    """Черновики учитываются, 3/3 не даёт 100%, слабые номера идут по delta."""
    student_id = await _student(make_user, auth_headers, "mastery_student")
    group_id = await create_group(client, teacher_headers)
    await _join_group(group_id, student_id)
    template_id = seeded_variant["test_template_id"]
    task2 = await _task(2)
    task3 = await _task(3)
    # 50 решений №2: 25 верных, 24 неверных и один trainer-черновик.
    await _answers(student_id, template_id, task2, ["correct"] * 25 + ["incorrect"] * 24)
    teacher_id = uuid.UUID(await get_user_id("teacher"))
    async with AsyncSessionLocal() as session:
        trainer_assignment = Assignment(
            test_template_id=template_id,
            group_id=group_id,
            assigned_by=teacher_id,
            mode="trainer",
        )
        session.add(trainer_assignment)
        await session.flush()
        await session.commit()
        trainer_assignment_id = trainer_assignment.id
    await _answers(
        student_id,
        template_id,
        task2,
        ["incorrect"],
        assignment_id=trainer_assignment_id,
        finished=False,
    )
    # 3 решения №3, все верные.
    await _answers(student_id, template_id, task3, ["correct"] * 3)
    # Другой ученик задаёт базовый уровень предмета (номера не «ideal»).
    peer_id = await _student(make_user, auth_headers, "mastery_peer")
    await _join_group(group_id, peer_id)
    await _answers(peer_id, template_id, task2, ["incorrect"] * 10)
    await _answers(peer_id, template_id, task3, ["incorrect"] * 5)

    resp = await client.get(
        f"{URL}&scope=student&student_id={student_id}", headers=teacher_headers
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    item2 = _number(body, 2)
    item3 = _number(body, 3)
    assert item2["samples"] == 50
    assert item2["correct"] == 25
    assert item2["raw_success_percent"] == 50.0
    assert item2["confidence"] == "high"
    assert 45 < item2["mastery_percent"] < 51
    assert item3["samples"] == 3
    assert item3["confidence"] == "low"
    assert item3["raw_success_percent"] == 100.0
    assert item3["mastery_percent"] < 100
    assert body["totals"]["answers"] == 53
    deltas = [item["delta_percent"] for item in body["numbers"]]
    assert deltas == sorted(deltas)


async def test_pending_and_partial_credit(client, make_user, auth_headers, teacher_headers, seeded_variant):
    student_id = await _student(make_user, auth_headers, "mastery_partial")
    group_id = await create_group(client, teacher_headers)
    await _join_group(group_id, student_id)
    task26 = await _task(26, max_score=2)
    await _answers(student_id, seeded_variant["test_template_id"], task26, ["partial"], points=1)
    await _answers(student_id, seeded_variant["test_template_id"], task26, ["на_проверке"])
    await _answers(student_id, seeded_variant["test_template_id"], task26, ["incorrect"])

    resp = await client.get(
        f"{URL}&scope=student&student_id={student_id}", headers=teacher_headers
    )
    assert resp.status_code == 200, resp.text
    item = _number(resp.json(), 26)
    assert item["samples"] == 3
    assert item["pending"] == 1
    assert item["partial"] == 1
    assert item["raw_success_percent"] == 0.0  # частичный балл не «успех»
    assert item["score_ratio_percent"] == 25.0  # но балл учтён: 0.5 из 2 решений
    assert item["effective_samples"] == 2


async def test_two_variants_same_number_and_group_scope(
    client, make_user, auth_headers, teacher_headers, teacher2_headers, admin_headers, seeded_variant
):
    student_id = await _student(make_user, auth_headers, "mastery_group_student")
    group_id = await create_group(client, teacher_headers)
    await _join_group(group_id, student_id)
    template_id = seeded_variant["test_template_id"]
    # Два разных задания с одним номером из разных вариантов.
    first = await _task(1)
    second = await _task(1)
    await _answers(student_id, template_id, first, ["correct"])
    await _answers(student_id, template_id, second, ["incorrect"])

    resp = await client.get(
        f"{URL}&scope=group&group_id={group_id}", headers=teacher_headers
    )
    assert resp.status_code == 200, resp.text
    item = _number(resp.json(), 1)
    assert item["samples"] == 2
    assert item["correct"] == 1
    assert item["weak_students"][0]["student_id"] == str(student_id)

    denied = await client.get(
        f"{URL}&scope=group&group_id={group_id}", headers=teacher2_headers
    )
    assert denied.status_code == 403
    allowed = await client.get(
        f"{URL}&scope=group&group_id={group_id}", headers=admin_headers
    )
    assert allowed.status_code == 200


async def test_modes_and_drafts_filters(client, make_user, auth_headers, teacher_headers, seeded_variant):
    student_id = await _student(make_user, auth_headers, "mastery_modes")
    group_id = await create_group(client, teacher_headers)
    await _join_group(group_id, student_id)
    teacher_id = uuid.UUID(await get_user_id("teacher"))
    async with AsyncSessionLocal() as session:
        assignment = Assignment(
            test_template_id=seeded_variant["test_template_id"],
            group_id=group_id,
            assigned_by=teacher_id,
            mode="trainer",
        )
        session.add(assignment)
        await session.flush()
        await session.commit()  # иначе insert откатится при выходе из async with
        assignment_id = assignment.id
    task = await _task(4)
    await _answers(student_id, seeded_variant["test_template_id"], task, ["correct"], assignment_id=assignment_id, finished=False)
    await _answers(student_id, seeded_variant["test_template_id"], task, ["incorrect"], finished=False)

    base = f"{URL}&scope=student&student_id={student_id}"
    exam_only = await client.get(f"{base}&modes=exam", headers=teacher_headers)
    # Незавершённая exam/simulation — live-only и в mastery не входит.
    assert exam_only.json()["numbers"] == []
    trainer = await client.get(f"{base}&modes=trainer", headers=teacher_headers)
    assert _number(trainer.json(), 4)["samples"] == 1
    finished_only = await client.get(f"{base}&include_drafts=false", headers=teacher_headers)
    assert finished_only.json()["numbers"] == []


async def test_validation_and_student_forbidden(client, teacher_headers, student_headers, seeded_variant):
    assert (await client.get(f"{URL}&scope=group", headers=teacher_headers)).status_code == 400
    assert (await client.get(f"{URL}&scope=student", headers=teacher_headers)).status_code == 400
    assert (await client.get(f"{URL}&modes=wrong", headers=teacher_headers)).status_code == 400
    assert (await client.get(f"{URL}&scope=unknown", headers=teacher_headers)).status_code == 400
    assert (await client.get(f"{URL}&date_from=2026-02-01&date_to=2026-01-01", headers=teacher_headers)).status_code == 400
    assert (await client.get(URL, headers=student_headers)).status_code == 403


async def test_group_membership_without_assignment(client, make_user, auth_headers, teacher_headers, seeded_variant):
    """Попытки без назначения попадают в группу через group_students."""
    student_id = await _student(make_user, auth_headers, "mastery_no_assignment")
    group_id = await create_group(client, teacher_headers)
    await _join_group(group_id, student_id)
    task = await _task(5)
    await _answers(student_id, seeded_variant["test_template_id"], task, ["correct", "correct"])

    resp = await client.get(
        f"{URL}&scope=group&group_id={group_id}", headers=teacher_headers
    )
    assert resp.status_code == 200, resp.text
    assert _number(resp.json(), 5)["samples"] == 2



async def test_task_mastery_attempt_rule_and_separate_raw_mastery(
    client, make_user, auth_headers, teacher_headers, seeded_variant
):
    """attempt_rule совместим по умолчанию; raw и mastery — разные поля."""
    student_id = await _student(make_user, auth_headers, "mastery_rule_student")
    group_id = await create_group(client, teacher_headers)
    await _join_group(group_id, student_id)
    template_id = seeded_variant["test_template_id"]
    assignment_id = await create_assignment(client, teacher_headers, template_id, group_id)

    task = await _task(27, max_score=2)
    # Две завершённые попытки: 0 и 2 балла; вторая позже и лучше.
    await _answers(
        student_id,
        template_id,
        task,
        ["incorrect", "correct"],
        assignment_id=assignment_id,
        scores=[0.0, 2.0],
        days_ago=2,
    )

    async def number_for(rule: str) -> dict:
        resp = await client.get(
            f"{URL}&scope=student&student_id={student_id}&attempt_rule={rule}",
            headers=teacher_headers,
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["filters"]["attempt_rule"] == rule
        return _number(body, 27)

    all_rows = await number_for("all")
    assert all_rows["samples"] == 2
    assert all_rows["raw_success_percent"] == 50.0
    assert all_rows["score_ratio_percent"] == 25.0  # 1 балл из 2×2
    assert all_rows["raw_success_percent"] != all_rows["score_ratio_percent"]
    assert all_rows["mastery_percent"] is not None
    assert "baseline_percent" in all_rows

    first = await number_for("first_finished")
    best = await number_for("best_finished")
    last = await number_for("last_finished")
    assert first["samples"] == 1
    assert best["samples"] == 1
    assert last["samples"] == 1
    assert first["raw_success_percent"] == 0.0
    assert best["raw_success_percent"] == 100.0
    assert last["raw_success_percent"] == 100.0

    invalid = await client.get(
        f"{URL}&scope=student&student_id={student_id}&attempt_rule=unknown",
        headers=teacher_headers,
    )
    assert invalid.status_code == 400


async def test_group_tasks_stats_legacy_works_alongside_task_mastery(
    client, student_headers, teacher_headers, enrolled_assignment
):
    """Старый tasks-stats отвечает в прежней форме и без новых параметров."""
    started = (
        await client.post(
            "/api/v1/attempts/start",
            json={"assignment_id": enrolled_assignment["assignment_id"]},
            headers=student_headers,
        )
    ).json()
    await client.post(
        f"/api/v1/attempts/{started['attempt_id']}/submit",
        json={"answers": [{"task_id": started["tasks"][0]["task_id"], "user_answer": "42"}]},
        headers=student_headers,
    )
    resp = await client.get(
        f"/api/v1/analytics/groups/{enrolled_assignment['group_id']}/tasks-stats",
        headers=teacher_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert set(body) == {"group_id", "group_name", "subject", "tasks_statistics"}
    stats = {item["task_number"]: item for item in body["tasks_statistics"]}
    assert stats[1]["success_rate_percent"] == 100.0


async def test_task_mastery_attempt_rule_selects_finished_attempt_without_answers(
    client, make_user, auth_headers, teacher_headers, seeded_variant
):
    """Завершённая попытка без ответов участвует в last_finished и перекрывает раннюю."""
    student_id = await _student(make_user, auth_headers, "mastery_empty_last")
    group_id = await create_group(client, teacher_headers)
    await _join_group(group_id, student_id)
    template_id = seeded_variant["test_template_id"]
    task = await _task(27, max_score=2)
    await _answers(
        student_id, template_id, task, ["correct"], days_ago=2, points=2.0
    )
    async with AsyncSessionLocal() as session:
        now = datetime.utcnow()
        session.add(
            TestAttempt(
                test_template_id=template_id,
                student_id=student_id,
                started_at=now - timedelta(minutes=5),
                finished_at=now,
                score=None,
            )
        )
        await session.commit()

    base = f"{URL}&scope=student&student_id={student_id}"
    last = await client.get(f"{base}&attempt_rule=last_finished", headers=teacher_headers)
    assert last.status_code == 200, last.text
    assert _number_or_none(last.json(), 27) is None

    first = await client.get(f"{base}&attempt_rule=first_finished", headers=teacher_headers)
    assert first.status_code == 200, first.text
    assert _number(first.json(), 27)["samples"] == 1
    assert _number(first.json(), 27)["raw_success_percent"] == 100.0


async def test_task_mastery_attempt_rule_respects_date_period(
    client, make_user, auth_headers, teacher_headers, seeded_variant
):
    """last_finished выбирает попытку внутри периода, а не более позднюю вне его."""
    student_id = await _student(make_user, auth_headers, "mastery_period_rule")
    group_id = await create_group(client, teacher_headers)
    await _join_group(group_id, student_id)
    template_id = seeded_variant["test_template_id"]
    assignment_id = await create_assignment(client, teacher_headers, template_id, group_id)
    task = await _task(8)
    # Внутри периода (5 дней назад) — верно; позже, но вне периода (1 день назад) — неверно.
    await _answers(student_id, template_id, task, ["correct"], days_ago=5, assignment_id=assignment_id)
    await _answers(student_id, template_id, task, ["incorrect"], days_ago=1, assignment_id=assignment_id)

    today = datetime.utcnow().date()
    params = {
        "subject": "informatics",
        "scope": "student",
        "student_id": str(student_id),
        "date_from": (today - timedelta(days=7)).isoformat(),
        "date_to": (today - timedelta(days=2)).isoformat(),
    }
    for rule in ("last_finished", "best_finished", "first_finished"):
        resp = await client.get(
            "/api/v1/analytics/task-mastery",
            params={**params, "attempt_rule": rule},
            headers=teacher_headers,
        )
        assert resp.status_code == 200, resp.text
        item = _number(resp.json(), 8)
        assert item["samples"] == 1
        assert item["raw_success_percent"] == 100.0

    all_resp = await client.get(
        "/api/v1/analytics/task-mastery",
        params={**params, "attempt_rule": "all"},
        headers=teacher_headers,
    )
    assert all_resp.status_code == 200, all_resp.text
    assert _number(all_resp.json(), 8)["samples"] == 1


def _number_or_none(body: dict, task_number: int) -> Optional[dict]:
    for item in body["numbers"]:
        if item["task_number"] == task_number:
            return item
    return None


async def test_task_mastery_content_code_comment_and_attachment_only(
    client, make_user, auth_headers, teacher_headers, seeded_variant
):
    """Ответы только кодом/комментарием/вложением считаются, пустой черновик — нет."""
    student_id = await _student(make_user, auth_headers, "mastery_content")
    group_id = await create_group(client, teacher_headers)
    await _join_group(group_id, student_id)
    template_id = seeded_variant["test_template_id"]
    task = await _task(6)
    for days in (4, 3, 2, 1):
        await _answers(student_id, template_id, task, ["incorrect"], days_ago=days)

    async with AsyncSessionLocal() as session:
        attempts = (
            await session.execute(
                select(TestAttempt)
                .where(
                    TestAttempt.student_id == student_id,
                    TestAttempt.test_template_id == template_id,
                )
                .order_by(TestAttempt.finished_at.desc())
            )
        ).scalars().all()
        answer_rows = (
            await session.execute(
                select(StudentAnswer).where(
                    StudentAnswer.attempt_id.in_([a.id for a in attempts])
                )
            )
        ).scalars().all()
        by_attempt = {ans.attempt_id: ans for ans in answer_rows}
        ans_code = by_attempt[attempts[0].id]
        ans_comment = by_attempt[attempts[1].id]
        ans_attachment = by_attempt[attempts[2].id]
        ans_empty = by_attempt[attempts[3].id]
        for ans in (ans_code, ans_comment, ans_attachment, ans_empty):
            ans.user_answer = ""
        ans_code.code = "print(1)"
        ans_comment.comment = "см. фото"
        asset = MediaAsset(
            filename="solution.png",
            content_type="image/png",
            size=10,
            storage_path="test/solution.png",
        )
        session.add(asset)
        await session.flush()
        session.add(
            AnswerAttachment(
                answer_id=ans_attachment.id,
                media_asset_id=asset.id,
                kind="solution",
            )
        )
        await session.commit()

    resp = await client.get(
        f"{URL}&scope=student&student_id={student_id}",
        headers=teacher_headers,
    )
    assert resp.status_code == 200, resp.text
    item = _number(resp.json(), 6)
    assert item["samples"] == 3
    assert item["incorrect"] == 3


async def test_mastery_baseline_shared_between_overview_and_task_mastery(
    client, make_user, auth_headers, teacher_headers, seeded_variant
):
    """Baseline mastery в overview и /task-mastery — один и тот же по предмету."""
    target_id = await _student(make_user, auth_headers, "mastery_base_target")
    peer_id = await _student(make_user, auth_headers, "mastery_base_peer")
    group_id = await create_group(client, teacher_headers)
    await _join_group(group_id, target_id)
    await _join_group(group_id, peer_id)
    template_id = seeded_variant["test_template_id"]
    assignment_id = await create_assignment(
        client, teacher_headers, template_id, group_id
    )
    async with AsyncSessionLocal() as session:
        task = (
            await session.execute(
                select(Task)
                .join(TestTemplateTask, TestTemplateTask.task_id == Task.id)
                .where(TestTemplateTask.test_template_id == template_id)
                .order_by(TestTemplateTask.order)
            )
        ).scalars().first()
        assert task is not None
        task_id, task_number = task.id, task.number

    await _answers(
        target_id, template_id, task_id, ["correct"] * 3,
        assignment_id=assignment_id, points=1.0,
    )
    await _answers(
        peer_id, template_id, task_id, ["incorrect"] * 10,
        assignment_id=assignment_id, points=0.0,
    )

    mastery_resp = await client.get(
        f"{URL}&scope=student&student_id={target_id}&attempt_rule=all",
        headers=teacher_headers,
    )
    assert mastery_resp.status_code == 200, mastery_resp.text
    mastery_value = _number(mastery_resp.json(), task_number)["mastery_percent"]

    overview_resp = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        params={
            "assignment_id": assignment_id,
            "student_ids": str(target_id),
            "attempt_rule": "all",
        },
        headers=teacher_headers,
    )
    assert overview_resp.status_code == 200, overview_resp.text
    overview_task = next(
        t for t in overview_resp.json()["tasks"] if t["number"] == task_number
    )
    assert overview_task["mastery_percent"] == mastery_value
    # Baseline включает peer (0 из 10), поэтому это не 100% по одному срезу.
    assert mastery_value is not None and mastery_value < 90


async def test_overview_mastery_dedupes_duplicate_template_positions(
    client, make_user, auth_headers, teacher_headers, seeded_variant
):
    """Один task_id на двух позициях варианта не удваивает mastery-наблюдение."""
    target_id = await _student(make_user, auth_headers, "mastery_dup_pos")
    group_id = await create_group(client, teacher_headers)
    await _join_group(group_id, target_id)
    template_id = seeded_variant["test_template_id"]
    assignment_id = await create_assignment(
        client, teacher_headers, template_id, group_id
    )
    async with AsyncSessionLocal() as session:
        task = (
            await session.execute(
                select(Task)
                .join(TestTemplateTask, TestTemplateTask.task_id == Task.id)
                .where(TestTemplateTask.test_template_id == template_id)
                .order_by(TestTemplateTask.order)
            )
        ).scalars().first()
        assert task is not None
        orders = (
            await session.execute(
                select(TestTemplateTask.order).where(
                    TestTemplateTask.test_template_id == template_id
                )
            )
        ).scalars().all()
        session.add(
            TestTemplateTask(
                test_template_id=template_id,
                task_id=task.id,
                order=max(orders) + 10,
                subject=task.subject,
            )
        )
        await session.commit()
        task_id, task_number = task.id, task.number

    await _answers(
        target_id, template_id, task_id, ["correct"] * 3,
        assignment_id=assignment_id, points=1.0,
    )
    mastery_resp = await client.get(
        f"{URL}&scope=student&student_id={target_id}&attempt_rule=all",
        headers=teacher_headers,
    )
    assert mastery_resp.status_code == 200, mastery_resp.text
    mastery_item = _number(mastery_resp.json(), task_number)
    assert mastery_item["samples"] == 3
    mastery_value = mastery_item["mastery_percent"]

    overview_resp = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        params={
            "assignment_id": assignment_id,
            "student_ids": str(target_id),
            "attempt_rule": "all",
        },
        headers=teacher_headers,
    )
    assert overview_resp.status_code == 200, overview_resp.text
    overview_tasks = [
        t for t in overview_resp.json()["tasks"] if t["number"] == task_number
    ]
    assert len(overview_tasks) == 2
    assert all(t["mastery_percent"] == mastery_value for t in overview_tasks)


async def test_period_semantics_use_attempt_dates_not_answered_at(
    client, make_user, auth_headers, teacher_headers, seeded_variant
):
    """Период одинаково фильтрует TestAttempt в overview, /task-mastery и baseline."""
    student_id = await _student(make_user, auth_headers, "mastery_period_attempt")
    group_id = await create_group(client, teacher_headers)
    await _join_group(group_id, student_id)
    template_id = seeded_variant["test_template_id"]
    assignment_id = await create_assignment(
        client, teacher_headers, template_id, group_id
    )
    async with AsyncSessionLocal() as session:
        task = (
            await session.execute(
                select(Task)
                .join(TestTemplateTask, TestTemplateTask.task_id == Task.id)
                .where(TestTemplateTask.test_template_id == template_id)
                .order_by(TestTemplateTask.order)
            )
        ).scalars().first()
        assert task is not None
        task_id, task_number = task.id, task.number

    async with AsyncSessionLocal() as session:
        # Внутри периода (граница начала суток), но answered_at вне периода (старый).
        inside = TestAttempt(
            test_template_id=template_id,
            student_id=student_id,
            assignment_id=assignment_id,
            started_at=datetime(2026, 3, 10, 0, 0),
            finished_at=datetime(2026, 3, 10, 23, 59),
            score=1.0,
        )
        # Вне периода по попытке, но answered_at внутри периода.
        outside = TestAttempt(
            test_template_id=template_id,
            student_id=student_id,
            assignment_id=assignment_id,
            started_at=datetime(2026, 3, 9, 10, 0),
            finished_at=datetime(2026, 3, 9, 11, 0),
            score=0.0,
        )
        # Начало следующего дня после date_to — вне периода.
        next_day = TestAttempt(
            test_template_id=template_id,
            student_id=student_id,
            assignment_id=assignment_id,
            started_at=datetime(2026, 3, 11, 0, 0),
            finished_at=datetime(2026, 3, 11, 0, 10),
            score=0.0,
        )
        session.add_all([inside, outside, next_day])
        await session.flush()
        session.add_all([
            StudentAnswer(
                attempt_id=inside.id,
                task_id=task_id,
                user_answer="1",
                is_correct=True,
                status="correct",
                points=1.0,
                answered_at=datetime(2026, 1, 1, 12, 0),
            ),
            StudentAnswer(
                attempt_id=outside.id,
                task_id=task_id,
                user_answer="0",
                is_correct=False,
                status="incorrect",
                points=0.0,
                answered_at=datetime(2026, 3, 10, 12, 0),
            ),
            StudentAnswer(
                attempt_id=next_day.id,
                task_id=task_id,
                user_answer="0",
                is_correct=False,
                status="incorrect",
                points=0.0,
                answered_at=datetime(2026, 3, 10, 12, 0),
            ),
        ])
        await session.commit()

    period = {"date_from": "2026-03-10", "date_to": "2026-03-10"}
    mastery_resp = await client.get(
        f"{URL}&scope=student&student_id={student_id}&attempt_rule=all"
        "&date_from=2026-03-10&date_to=2026-03-10",
        headers=teacher_headers,
    )
    assert mastery_resp.status_code == 200, mastery_resp.text
    item = _number(mastery_resp.json(), task_number)
    assert item["samples"] == 1
    assert item["correct"] == 1
    assert item["raw_success_percent"] == 100.0
    mastery_value = item["mastery_percent"]

    overview_resp = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        params={
            "assignment_id": assignment_id,
            "student_ids": str(student_id),
            "attempt_rule": "all",
            **period,
        },
        headers=teacher_headers,
    )
    assert overview_resp.status_code == 200, overview_resp.text
    overview_task = next(
        t for t in overview_resp.json()["tasks"] if t["number"] == task_number
    )
    assert overview_task["correct_count"] == 1
    assert overview_task["incorrect_count"] == 0
    assert overview_task["earned_points"] == 1.0
    assert overview_task["max_points_total"] == 1.0
    assert overview_task["raw_score_percent"] == 100.0
    assert overview_task["mastery_percent"] == mastery_value


async def test_pending_only_task_returns_none_mastery_in_both_surfaces(
    client, make_user, auth_headers, teacher_headers, seeded_variant
):
    """Pending-only номер: mastery None в overview и /task-mastery, pending отдельно."""
    target_id = await _student(make_user, auth_headers, "mastery_pending_target")
    peer_id = await _student(make_user, auth_headers, "mastery_pending_peer")
    group_id = await create_group(client, teacher_headers)
    await _join_group(group_id, target_id)
    await _join_group(group_id, peer_id)
    template_id = seeded_variant["test_template_id"]
    assignment_id = await create_assignment(client, teacher_headers, template_id, group_id)
    async with AsyncSessionLocal() as session:
        task = (
            await session.execute(
                select(Task)
                .join(TestTemplateTask, TestTemplateTask.task_id == Task.id)
                .where(TestTemplateTask.test_template_id == template_id)
                .order_by(TestTemplateTask.order)
            )
        ).scalars().first()
        assert task is not None
        task_id, task_number = task.id, task.number
    await _answers(
        target_id, template_id, task_id, ["на_проверке"], assignment_id=assignment_id
    )
    # Peer задаёт ненулевой baseline предмета (иначе pending подменялся бы нулём).
    await _answers(
        peer_id, template_id, task_id, ["correct"], assignment_id=assignment_id
    )

    mastery_resp = await client.get(
        f"{URL}&scope=student&student_id={target_id}&attempt_rule=all",
        headers=teacher_headers,
    )
    assert mastery_resp.status_code == 200, mastery_resp.text
    item = _number(mastery_resp.json(), task_number)
    assert item["pending"] == 1
    assert item["pending_count"] == 1
    assert item["baseline_percent"] is not None
    assert item["mastery_percent"] is None
    assert item["delta_percent"] is None

    overview_resp = await client.get(
        f"/api/v1/analytics/variants/{template_id}/overview",
        params={
            "assignment_id": assignment_id,
            "student_ids": str(target_id),
            "attempt_rule": "all",
        },
        headers=teacher_headers,
    )
    assert overview_resp.status_code == 200, overview_resp.text
    overview_task = next(
        t for t in overview_resp.json()["tasks"] if t["number"] == task_number
    )
    assert overview_task["pending_count"] == 1
    assert overview_task["mastery_percent"] is None


async def test_overview_attempt_rule_all_baseline_excludes_drafts(
    client, make_user, auth_headers, teacher_headers, seeded_variant
):
    """Черновик не меняет baseline overview в режиме attempt_rule=all."""
    target_id = await _student(make_user, auth_headers, "mastery_draft_target")
    peer_id = await _student(make_user, auth_headers, "mastery_draft_peer")
    group_id = await create_group(client, teacher_headers)
    await _join_group(group_id, target_id)
    await _join_group(group_id, peer_id)
    template_id = seeded_variant["test_template_id"]
    assignment_id = await create_assignment(client, teacher_headers, template_id, group_id)
    async with AsyncSessionLocal() as session:
        task = (
            await session.execute(
                select(Task)
                .join(TestTemplateTask, TestTemplateTask.task_id == Task.id)
                .where(TestTemplateTask.test_template_id == template_id)
                .order_by(TestTemplateTask.order)
            )
        ).scalars().first()
        assert task is not None
        task_id, task_number = task.id, task.number

    await _answers(
        target_id, template_id, task_id, ["correct"] * 3,
        assignment_id=assignment_id, points=1.0,
    )
    await _answers(
        peer_id, template_id, task_id, ["incorrect"] * 10,
        assignment_id=assignment_id, points=0.0,
    )

    async def overview_mastery():
        resp = await client.get(
            f"/api/v1/analytics/variants/{template_id}/overview",
            params={
                "assignment_id": assignment_id,
                "student_ids": str(target_id),
                "attempt_rule": "all",
            },
            headers=teacher_headers,
        )
        assert resp.status_code == 200, resp.text
        task_meta = next(
            t for t in resp.json()["tasks"] if t["number"] == task_number
        )
        return task_meta["mastery_percent"]

    before = await overview_mastery()
    await _answers(
        peer_id, template_id, task_id, ["correct"],
        assignment_id=assignment_id, points=1.0, finished=False,
    )
    after = await overview_mastery()
    assert before is not None
    assert after == before


async def test_task_mastery_include_drafts_false_ignores_trainer_drafts_in_rule(
    client, make_user, auth_headers, teacher_headers, seeded_variant
):
    """include_drafts=false + last/best/first не теряет завершённую из-за черновика."""
    student_id = await _student(make_user, auth_headers, "mastery_rule_no_drafts")
    group_id = await create_group(client, teacher_headers)
    await _join_group(group_id, student_id)
    template_id = seeded_variant["test_template_id"]
    teacher_id = uuid.UUID(await get_user_id("teacher"))
    async with AsyncSessionLocal() as session:
        trainer_assignment = Assignment(
            test_template_id=template_id,
            group_id=group_id,
            assigned_by=teacher_id,
            mode="trainer",
        )
        session.add(trainer_assignment)
        await session.flush()
        await session.commit()
        assignment_id = trainer_assignment.id

    task = await _task(27, max_score=2)
    # Завершённая попытка (0 баллов) и два trainer-черновика: ранний (2 балла)
    # и поздний (1 балл). Без фильтрации черновиков last/best/first выберут их.
    await _answers(
        student_id, template_id, task, ["incorrect"],
        assignment_id=assignment_id, scores=[0.0], points=0.0, days_ago=2,
    )
    await _answers(
        student_id, template_id, task, ["correct"],
        assignment_id=assignment_id, scores=[2.0], points=2.0, days_ago=5,
        finished=False,
    )
    await _answers(
        student_id, template_id, task, ["correct"],
        assignment_id=assignment_id, scores=[1.0], points=1.0, days_ago=0,
        finished=False,
    )

    base = f"{URL}&scope=student&student_id={student_id}&include_drafts=false"
    for rule in ("last_finished", "best_finished", "first_finished"):
        resp = await client.get(f"{base}&attempt_rule={rule}", headers=teacher_headers)
        assert resp.status_code == 200, resp.text
        item = _number(resp.json(), 27)
        assert item["samples"] == 1
        assert item["raw_success_percent"] == 0.0
        assert item["score_ratio_percent"] == 0.0
