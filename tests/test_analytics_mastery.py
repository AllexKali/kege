"""Тесты отчёта «успешность по номерам заданий» (/api/v1/analytics/task-mastery)."""
from datetime import datetime, timedelta
from typing import Iterable, Optional
import uuid

from app.core.database import AsyncSessionLocal
from app.models.models import (
    Assignment,
    StudentAnswer,
    Task,
    TestAttempt,
    group_students,
)
from tests.conftest import create_group, get_user_id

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
) -> None:
    async with AsyncSessionLocal() as session:
        at = datetime.utcnow() - timedelta(days=days_ago)
        for status in statuses:
            attempt = TestAttempt(
                test_template_id=template_id,
                student_id=student_id,
                assignment_id=assignment_id,
                started_at=at,
                finished_at=at if finished else None,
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
    # 50 решений №2: 25 верных, 25 неверных; одно из них — черновик.
    await _answers(student_id, template_id, task2, ["correct"] * 25 + ["incorrect"] * 24)
    await _answers(student_id, template_id, task2, ["incorrect"], finished=False)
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
    await _answers(student_id, seeded_variant["test_template_id"], task26, ["pending_review"])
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
    assert _number(exam_only.json(), 4)["samples"] == 1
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
