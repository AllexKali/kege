"""Пересдача Части 2 учеником (ТЗ, раздел 11: ``allow_resubmit_part2``).

Проверяет, что при включённом флаге назначения завершённую попытку можно
частично переписать: меняются только развёрнутые ответы, прежняя проверка
снимается и ответ снова уходит на проверку. Без флага — прежнее поведение (400).
"""
from fastapi import status
from sqlalchemy.future import select

from app.core.database import AsyncSessionLocal
from app.models.models import Task, TestTemplateTask

EXT_SPEC = {
    "fields": [
        {"label": "Обоснование", "type": "text"},
        {"label": "Примеры", "type": "list"},
    ]
}
EXT_PAYLOAD = {"Обоснование": "Потому что", "Примеры": ["раз", "два"]}


async def _make_task2_extended(template_id: int) -> str:
    """Делает второе задание варианта развёрнутым (Часть 2) и возвращает его id."""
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
        task.max_score = 3.0
        task.answer_spec = EXT_SPEC
        await session.commit()
        return str(task.id)


async def _make_assignment(client, teacher_headers, template_id: int, group_id: int, allow: bool) -> int:
    resp = await client.post(
        "/api/v1/assignments/",
        json={
            "test_template_id": template_id,
            "group_id": group_id,
            "allow_resubmit_part2": allow,
        },
        headers=teacher_headers,
    )
    assert resp.status_code == status.HTTP_201_CREATED, resp.text
    return resp.json()["id"]


async def test_resubmit_part2_allowed(
    client, teacher_headers, student_headers, enrolled_assignment
):
    """С включённым флагом меняется только Часть 2 и работа уходит на проверку."""
    task2_id = await _make_task2_extended(enrolled_assignment["test_template_id"])
    assignment_id = await _make_assignment(
        client,
        teacher_headers,
        enrolled_assignment["test_template_id"],
        enrolled_assignment["group_id"],
        allow=True,
    )

    started = await client.post(
        "/api/v1/attempts/start",
        headers=student_headers,
        json={"assignment_id": assignment_id},
    )
    assert started.status_code == status.HTTP_201_CREATED, started.text
    attempt = started.json()
    attempt_id = attempt["attempt_id"]
    task1_id = attempt["tasks"][0]["task_id"]

    submitted = await client.post(
        f"/api/v1/attempts/{attempt_id}/submit",
        headers=student_headers,
        json={
            "answers": [
                {"task_id": task2_id, "user_answer": "первый", "payload": EXT_PAYLOAD}
            ]
        },
    )
    assert submitted.status_code == status.HTTP_200_OK, submitted.text

    # Переписываем ответ Части 2 и пытаемся заодно изменить Часть 1.
    resubmit = await client.put(
        f"/api/v1/attempts/{attempt_id}/answers",
        headers=student_headers,
        json={
            "answers": [
                {"task_id": task1_id, "user_answer": "взлом"},
                {
                    "task_id": task2_id,
                    "user_answer": "второй",
                    "payload": {"Обоснование": "Новое", "Примеры": ["три"]},
                },
            ]
        },
    )
    assert resubmit.status_code == status.HTTP_200_OK, resubmit.text
    assert resubmit.json()["resubmitted"] is True
    # Часть 1 после сдачи не меняется: сохранилась только Часть 2.
    assert resubmit.json()["saved"] == 1

    history = await client.get("/api/v1/attempts/", headers=student_headers)
    summary = next(item for item in history.json() if item["attempt_id"] == attempt_id)
    assert summary["allow_resubmit_part2"] is True
    assert summary["review_status"] == "awaiting_review"

    detail = await client.get(f"/api/v1/attempts/{attempt_id}", headers=student_headers)
    task2 = next(t for t in detail.json()["tasks"] if t["task_id"] == task2_id)
    assert task2["status"] == "pending_review"
    assert task2["payload"]["Обоснование"] == "Новое"
    task1 = next(t for t in detail.json()["tasks"] if t["task_id"] == task1_id)
    assert (task1["user_answer"] or "") != "взлом"


async def test_resubmit_part2_requires_flag(
    client, teacher_headers, student_headers, enrolled_assignment
):
    """Без флага назначения завершённую попытку переписать нельзя (400)."""
    task2_id = await _make_task2_extended(enrolled_assignment["test_template_id"])
    assignment_id = await _make_assignment(
        client,
        teacher_headers,
        enrolled_assignment["test_template_id"],
        enrolled_assignment["group_id"],
        allow=False,
    )

    started = await client.post(
        "/api/v1/attempts/start",
        headers=student_headers,
        json={"assignment_id": assignment_id},
    )
    attempt_id = started.json()["attempt_id"]
    await client.post(
        f"/api/v1/attempts/{attempt_id}/submit",
        headers=student_headers,
        json={
            "answers": [
                {"task_id": task2_id, "user_answer": "первый", "payload": EXT_PAYLOAD}
            ]
        },
    )

    blocked = await client.put(
        f"/api/v1/attempts/{attempt_id}/answers",
        headers=student_headers,
        json={
            "answers": [
                {"task_id": task2_id, "user_answer": "второй", "payload": EXT_PAYLOAD}
            ]
        },
    )
    assert blocked.status_code == status.HTTP_400_BAD_REQUEST
