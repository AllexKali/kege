"""Тесты ручной проверки Части 2 (Этап 4, ТЗ разделы 10, 11, 14).

Проверяют сквозной путь преподавателя:

- очередь сдач с непроверенной Частью 2 (``GET /reviews/queue``);
- экран проверки со рубрикой и ответом ученика (``GET /reviews/{id}``);
- сохранение черновика, завершение и повторное открытие проверки;
- журнал замечаний (``POST/PATCH/DELETE .../annotations``);
- отображение результатов проверки ученику (``show_review``);
- доступ: ученик и «чужой» учитель получают 403;
- повторная сдача Части 2 при ``allow_resubmit_part2``.
"""
import uuid

import pytest
from fastapi import status
from sqlalchemy.future import select

from app.core.database import AsyncSessionLocal
from app.models.models import Review, StudentAnswer, Task, TestTemplateTask

EXT_PAYLOAD = {"Обоснование": "Потому что", "Примеры": ["раз", "два"]}

RUBRIC = {
    "reference_answer": "**Эталон**",
    "guidance": "Учитывать фактическую точность",
    "typical_reasons": ["неточность в факте", "повтор"],
    "criteria": [
        {"code": "24.1", "title": "Первый критерий", "max_points": 2.0, "mode": "deduction"},
        {"code": "24.2", "title": "Второй критерий", "max_points": 1.0, "mode": "deduction"},
    ],
}


async def _make_extended(template_id: int, max_score: float = 3.0) -> str:
    """Делает второе задание варианта развёрнутым и возвращает его id."""
    async with AsyncSessionLocal() as session:
        rows = (
            await session.execute(
                select(Task)
                .join(TestTemplateTask, TestTemplateTask.task_id == Task.id)
                .where(TestTemplateTask.test_template_id == template_id)
                .order_by(TestTemplateTask.order)
            )
        ).scalars().all()
        task = rows[1]
        task.answer_type = "extended"
        task.part = 2
        task.max_score = max_score
        task.answer_spec = {
            "fields": [
                {"label": "Обоснование", "type": "text"},
                {"label": "Примеры", "type": "list"},
            ]
        }
        await session.commit()
        return str(task.id)


async def _submit_extended(client, headers, assignment_id: int, task_id: str) -> dict:
    """Ученик начинает попытку и сдаёт один развёрнутый ответ."""
    start = await client.post(
        "/api/v1/attempts/start", headers=headers, json={"assignment_id": assignment_id}
    )
    assert start.status_code == status.HTTP_201_CREATED, start.text
    started = start.json()
    resp = await client.post(
        f"/api/v1/attempts/{started['attempt_id']}/submit",
        headers=headers,
        json={
            "answers": [
                {
                    "task_id": task_id,
                    "user_answer": "Потому что\nраз, два",
                    "payload": EXT_PAYLOAD,
                }
            ]
        },
    )
    assert resp.status_code == status.HTTP_200_OK, resp.text
    return started


async def _setup_reviewable(client, admin_headers, student_headers, enrolled_assignment):
    """Готовит проверяемую работу: задание extended + рубрика + сдача ученика."""
    task_id = await _make_extended(enrolled_assignment["test_template_id"])
    rubric_resp = await client.put(
        f"/api/v1/tasks/{task_id}/rubric", headers=admin_headers, json=RUBRIC
    )
    assert rubric_resp.status_code == status.HTTP_200_OK, rubric_resp.text
    criteria = rubric_resp.json()["criteria"]
    started = await _submit_extended(
        client, student_headers, enrolled_assignment["assignment_id"], task_id
    )
    return task_id, criteria, started


async def _queue_item(client, teacher_headers, task_id: str) -> dict:
    """Находит ответ задания в очереди проверки."""
    resp = await client.get("/api/v1/reviews/queue", headers=teacher_headers)
    assert resp.status_code == status.HTTP_200_OK, resp.text
    item = next(i for i in resp.json()["items"] if i["task_id"] == task_id)
    return item


def _score_body(criteria: list[dict]) -> dict:
    return {
        "comment": "Разбор работы",
        "criterion_scores": [
            {
                "criterion_id": criteria[0]["id"],
                "criterion_code": "24.1",
                "criterion_title": "Первый критерий",
                "max_points": 2.0,
                "points": 1.5,
                "checked_elements": [0, 1],
            },
            {
                "criterion_id": criteria[1]["id"],
                "criterion_code": "24.2",
                "criterion_title": "Второй критерий",
                "max_points": 1.0,
                "points": 1.0,
            },
        ],
        "annotations": [
            {
                "criterion_id": criteria[0]["id"],
                "criterion_title": "Первый критерий",
                "points_delta": 0.5,
                "reason": "неточность в факте",
                "field": "Обоснование",
                "start": 0,
                "end": 6,
                "quote": "Потом",
            }
        ],
    }


@pytest.mark.asyncio
async def test_queue_lists_pending_part2(
    client, admin_headers, teacher_headers, student_headers, enrolled_assignment
):
    """После сдачи развёрнутый ответ попадает в очередь на проверку."""
    task_id, _criteria, _started = await _setup_reviewable(
        client, admin_headers, student_headers, enrolled_assignment
    )

    resp = await client.get("/api/v1/reviews/queue", headers=teacher_headers)
    assert resp.status_code == status.HTTP_200_OK, resp.text
    data = resp.json()
    assert data["pending"] >= 1
    item = next(i for i in data["items"] if i["task_id"] == task_id)
    assert item["review_status"] == "none"
    assert item["student_username"] == "student"
    assert item["group_name"] is not None
    assert item["max_score"] == 3.0


@pytest.mark.asyncio
async def test_screen_returns_rubric_and_answer(
    client, admin_headers, teacher_headers, student_headers, enrolled_assignment
):
    """Экран проверки отдаёт условие, ответ ученика и рубрику с id критериев."""
    task_id, _criteria, _started = await _setup_reviewable(
        client, admin_headers, student_headers, enrolled_assignment
    )
    item = await _queue_item(client, teacher_headers, task_id)

    resp = await client.get(f"/api/v1/reviews/{item['answer_id']}", headers=teacher_headers)
    assert resp.status_code == status.HTTP_200_OK, resp.text
    data = resp.json()
    assert data["task"]["task_id"] == task_id
    assert data["answer"]["payload"] == EXT_PAYLOAD
    assert data["rubric"]["exists"] is True
    assert len(data["rubric"]["criteria"]) == 2
    assert data["rubric"]["criteria"][0]["id"]
    assert data["review"] is None


@pytest.mark.asyncio
async def test_save_draft_then_complete(
    client, admin_headers, teacher_headers, student_headers, enrolled_assignment
):
    """Черновик суммирует баллы, завершение переносит их в ответ и очередь."""
    task_id, criteria, started = await _setup_reviewable(
        client, admin_headers, student_headers, enrolled_assignment
    )
    item = await _queue_item(client, teacher_headers, task_id)
    answer_id = item["answer_id"]
    body = _score_body(criteria)

    draft = await client.put(
        f"/api/v1/reviews/{answer_id}", headers=teacher_headers, json=body
    )
    assert draft.status_code == status.HTTP_200_OK, draft.text
    assert draft.json()["status"] == "draft"
    assert draft.json()["total_score"] == 2.5
    assert len(draft.json()["criterion_scores"]) == 2
    assert len(draft.json()["annotations"]) == 1
    # Отметки элементов checklist сохраняются и возвращаются (ТЗ, раздел 10.2).
    first_score = next(
        score for score in draft.json()["criterion_scores"] if score["criterion_code"] == "24.1"
    )
    assert first_score["checked_elements"] == [0, 1]

    done = await client.post(
        f"/api/v1/reviews/{answer_id}/complete", headers=teacher_headers, json=body
    )
    assert done.status_code == status.HTTP_200_OK, done.text
    assert done.json()["status"] == "done"
    assert done.json()["total_score"] == 2.5

    async with AsyncSessionLocal() as session:
        answer = (
            await session.execute(
                select(StudentAnswer).where(StudentAnswer.id == uuid.UUID(answer_id))
            )
        ).scalar_one()
        assert answer.points == 2.5
        assert answer.status == "partial"
        assert answer.is_correct is False

    # Завершённая работа уходит из очереди непроверенных.
    pending = await client.get("/api/v1/reviews/queue", headers=teacher_headers)
    assert all(i["task_id"] != task_id for i in pending.json()["items"])
    all_items = await client.get(
        "/api/v1/reviews/queue?only_pending=false", headers=teacher_headers
    )
    found = next(i for i in all_items.json()["items"] if i["task_id"] == task_id)
    assert found["review_status"] == "done"

    # Изменять завершённую проверку черновиком нельзя.
    again = await client.put(
        f"/api/v1/reviews/{answer_id}", headers=teacher_headers, json=body
    )
    assert again.status_code == status.HTTP_409_CONFLICT

    detail = await client.get(
        f"/api/v1/attempts/{started['attempt_id']}", headers=teacher_headers
    )
    assert detail.json()["review_status"] == "reviewed"


@pytest.mark.asyncio
async def test_student_sees_review_when_enabled(
    client, admin_headers, teacher_headers, student_headers, enrolled_assignment
):
    """После завершения проверки ученик видит баллы, замечания и эталон."""
    task_id, criteria, started = await _setup_reviewable(
        client, admin_headers, student_headers, enrolled_assignment
    )
    item = await _queue_item(client, teacher_headers, task_id)
    body = _score_body(criteria)
    await client.post(
        f"/api/v1/reviews/{item['answer_id']}/complete", headers=teacher_headers, json=body
    )

    detail = (
        await client.get(f"/api/v1/attempts/{started['attempt_id']}", headers=student_headers)
    ).json()
    found = next(t for t in detail["tasks"] if t["task_id"] == task_id)
    assert found["review"] is not None
    assert found["review"]["status"] == "done"
    assert len(found["review"]["criterion_scores"]) == 2
    assert found["review"]["annotations"][0]["reason"] == "неточность в факте"
    assert found["review"]["annotations"][0]["quote"] == "Потом"
    # Эталон рубрики показывается ученику при show_answers (по умолчанию — да).
    assert found["reference_answer"] == "**Эталон**"
    assert detail["review_status"] == "reviewed"

    # Выключаем показ проверки в назначении — ученик больше её не видит.
    patch = await client.patch(
        f"/api/v1/assignments/{enrolled_assignment['assignment_id']}",
        headers=teacher_headers,
        json={"show_review": False},
    )
    assert patch.status_code == status.HTTP_200_OK, patch.text
    assert patch.json()["show_review"] is False

    hidden = (
        await client.get(f"/api/v1/attempts/{started['attempt_id']}", headers=student_headers)
    ).json()
    found_hidden = next(t for t in hidden["tasks"] if t["task_id"] == task_id)
    assert found_hidden["review"] is None

    # Скрытие правильных ответов убирает и эталон рубрики.
    hidden_answers = await client.patch(
        f"/api/v1/assignments/{enrolled_assignment['assignment_id']}",
        headers=teacher_headers,
        json={"show_answers": False},
    )
    assert hidden_answers.status_code == status.HTTP_200_OK, hidden_answers.text
    no_reference = (
        await client.get(f"/api/v1/attempts/{started['attempt_id']}", headers=student_headers)
    ).json()
    found_no_ref = next(t for t in no_reference["tasks"] if t["task_id"] == task_id)
    assert found_no_ref["reference_answer"] is None


@pytest.mark.asyncio
async def test_reopen_review(
    client, admin_headers, teacher_headers, student_headers, enrolled_assignment
):
    """Повторное открытие сбрасывает итог и возвращает ответ в очередь."""
    task_id, criteria, started = await _setup_reviewable(
        client, admin_headers, student_headers, enrolled_assignment
    )
    item = await _queue_item(client, teacher_headers, task_id)
    answer_id = item["answer_id"]
    body = _score_body(criteria)
    await client.post(
        f"/api/v1/reviews/{answer_id}/complete", headers=teacher_headers, json=body
    )

    reopened = await client.post(
        f"/api/v1/reviews/{answer_id}/reopen", headers=teacher_headers
    )
    assert reopened.status_code == status.HTTP_200_OK, reopened.text
    assert reopened.json()["status"] == "draft"
    assert reopened.json()["reopen_count"] == 1

    async with AsyncSessionLocal() as session:
        answer = (
            await session.execute(
                select(StudentAnswer).where(StudentAnswer.id == uuid.UUID(answer_id))
            )
        ).scalar_one()
        assert answer.status == "pending_review"
        assert answer.points == 0.0

    pending = await client.get("/api/v1/reviews/queue", headers=teacher_headers)
    assert any(i["task_id"] == task_id for i in pending.json()["items"])

    # Завершаем заново — итог снова фиксируется.
    await client.post(
        f"/api/v1/reviews/{answer_id}/complete", headers=teacher_headers, json=body
    )
    detail = await client.get(
        f"/api/v1/attempts/{started['attempt_id']}", headers=teacher_headers
    )
    assert detail.json()["review_status"] == "reviewed"


@pytest.mark.asyncio
async def test_annotation_crud(
    client, admin_headers, teacher_headers, student_headers, enrolled_assignment
):
    """Журнал замечаний: добавление, правка и удаление до завершения."""
    task_id, criteria, _started = await _setup_reviewable(
        client, admin_headers, student_headers, enrolled_assignment
    )
    item = await _queue_item(client, teacher_headers, task_id)
    answer_id = item["answer_id"]

    payload = {
        "criterion_id": criteria[0]["id"],
        "criterion_title": "Первый критерий",
        "points_delta": 1.0,
        "reason": "общее рассуждение вместо факта",
        "field": "Обоснование",
        "start": 0,
        "end": 6,
        "quote": "Потом",
    }
    created = await client.post(
        f"/api/v1/reviews/{answer_id}/annotations", headers=teacher_headers, json=payload
    )
    assert created.status_code == status.HTTP_201_CREATED, created.text
    annotation_id = created.json()["id"]
    assert created.json()["points_delta"] == 1.0

    payload["reason"] = "повтор факта"
    updated = await client.patch(
        f"/api/v1/reviews/{answer_id}/annotations/{annotation_id}",
        headers=teacher_headers,
        json=payload,
    )
    assert updated.status_code == status.HTTP_200_OK, updated.text
    assert updated.json()["reason"] == "повтор факта"

    removed = await client.delete(
        f"/api/v1/reviews/{answer_id}/annotations/{annotation_id}", headers=teacher_headers
    )
    assert removed.status_code == status.HTTP_200_OK, removed.text

    # Замечание без критерия отклоняется.
    bad = await client.post(
        f"/api/v1/reviews/{answer_id}/annotations",
        headers=teacher_headers,
        json={"points_delta": 0.5, "reason": "без критерия"},
    )
    assert bad.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY


@pytest.mark.asyncio
async def test_review_forbidden_for_student(
    client, admin_headers, teacher_headers, student_headers, enrolled_assignment
):
    """Ученик не может открывать экран проверки."""
    task_id, _criteria, _started = await _setup_reviewable(
        client, admin_headers, student_headers, enrolled_assignment
    )
    item = await _queue_item(client, teacher_headers, task_id)
    resp = await client.get(f"/api/v1/reviews/{item['answer_id']}", headers=student_headers)
    assert resp.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.asyncio
async def test_review_forbidden_without_student_access(
    client, admin_headers, teacher_headers, student_headers, enrolled_assignment, make_user, auth_headers
):
    """Учитель без доступа к ученику не может проверять его работу (IDOR)."""
    task_id, _criteria, _started = await _setup_reviewable(
        client, admin_headers, student_headers, enrolled_assignment
    )
    item = await _queue_item(client, teacher_headers, task_id)

    username, password = await make_user("other_teacher", "secret", "teacher")
    other_headers = await auth_headers(username, password)
    resp = await client.get(f"/api/v1/reviews/{item['answer_id']}", headers=other_headers)
    assert resp.status_code == status.HTTP_403_FORBIDDEN

    queue = await client.get("/api/v1/reviews/queue", headers=other_headers)
    assert queue.status_code == status.HTTP_200_OK
    assert all(i["task_id"] != task_id for i in queue.json()["items"])


@pytest.mark.asyncio
async def test_resubmit_part2_when_allowed(
    client, admin_headers, teacher_headers, student_headers, enrolled_assignment
):
    """При ``allow_resubmit_part2`` ученик может изменить Часть 2 после сдачи."""
    task_id, criteria, started = await _setup_reviewable(
        client, admin_headers, student_headers, enrolled_assignment
    )
    item = await _queue_item(client, teacher_headers, task_id)
    body = _score_body(criteria)
    await client.post(
        f"/api/v1/reviews/{item['answer_id']}/complete", headers=teacher_headers, json=body
    )

    # По умолчанию завершённую попытку менять нельзя.
    blocked = await client.put(
        f"/api/v1/attempts/{started['attempt_id']}/answers",
        headers=student_headers,
        json={"answers": [{"task_id": task_id, "user_answer": "Новое", "payload": EXT_PAYLOAD}]},
    )
    assert blocked.status_code == status.HTTP_400_BAD_REQUEST

    patch = await client.patch(
        f"/api/v1/assignments/{enrolled_assignment['assignment_id']}",
        headers=teacher_headers,
        json={"allow_resubmit_part2": True},
    )
    assert patch.status_code == status.HTTP_200_OK, patch.text
    assert patch.json()["allow_resubmit_part2"] is True

    new_payload = {"Обоснование": "Новое обоснование", "Примеры": ["три"]}
    saved = await client.put(
        f"/api/v1/attempts/{started['attempt_id']}/answers",
        headers=student_headers,
        json={"answers": [{"task_id": task_id, "user_answer": "Новое", "payload": new_payload}]},
    )
    assert saved.status_code == status.HTTP_200_OK, saved.text
    assert saved.json()["resubmitted"] is True

    async with AsyncSessionLocal() as session:
        answer = (
            await session.execute(
                select(StudentAnswer).where(StudentAnswer.id == uuid.UUID(item["answer_id"]))
            )
        ).scalar_one()
        assert answer.payload == new_payload
        assert answer.status == "pending_review"
        assert answer.points == 0.0
        review = (
            await session.execute(
                select(Review).where(Review.student_answer_id == answer.id)
            )
        ).scalar_one_or_none()
        assert review is None
