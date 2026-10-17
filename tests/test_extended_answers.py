"""Тесты структурированных ответов Части 2 (Этап 3, ТЗ разделы 6.2, 9.1).

Проверяют сквозной путь ученика для задания ``extended``:

- черновик и сдача сохраняют структурированный ответ в ``StudentAnswer.payload``;
- при сдаче ответ получает статус ``pending_review`` (ручная проверка);
- при возобновлении попытки payload и текстовый ответ восстанавливаются.
"""
import pytest
from fastapi import status
from sqlalchemy.future import select

from app.core.database import AsyncSessionLocal
from app.models.models import Task, TestTemplateTask

EXT_PAYLOAD = {"Пункт 1": "Значение", "Пункт 2": ["а", "б"]}


async def _make_second_task_extended(template_id: int) -> str:
    """Делает второе задание варианта развёрнутым (Часть 2)."""
    async with AsyncSessionLocal() as session:
        tasks = (
            await session.execute(
                select(Task)
                .join(TestTemplateTask, TestTemplateTask.task_id == Task.id)
                .where(TestTemplateTask.test_template_id == template_id)
                .order_by(TestTemplateTask.order)
            )
        ).scalars().all()
        assert len(tasks) >= 2
        task = tasks[1]
        task.answer_type = "extended"
        task.part = 2
        task.answer_spec = {
            "fields": [{"label": "Пункт 1", "type": "text"}, {"label": "Пункт 2", "type": "list"}]
        }
        await session.commit()
        return str(task.id)


async def _start(client, headers, assignment_id: int) -> dict:
    resp = await client.post(
        "/api/v1/attempts/start", headers=headers, json={"assignment_id": assignment_id}
    )
    assert resp.status_code == status.HTTP_201_CREATED, resp.text
    return resp.json()


@pytest.mark.asyncio
async def test_extended_answer_stored_and_pending_review(
    client, student_headers, enrolled_assignment
):
    """Сдача сохраняет payload и ставит статус pending_review."""
    task_id = await _make_second_task_extended(enrolled_assignment["test_template_id"])
    started = await _start(client, student_headers, enrolled_assignment["assignment_id"])

    ext = next(t for t in started["tasks"] if t["task_id"] == task_id)
    assert ext["answer_type"] == "extended"

    resp = await client.post(
        f"/api/v1/attempts/{started['attempt_id']}/submit",
        headers=student_headers,
        json={
            "answers": [
                {
                    "task_id": task_id,
                    "user_answer": "Значение\nа, б",
                    "payload": EXT_PAYLOAD,
                }
            ]
        },
    )
    assert resp.status_code == status.HTTP_200_OK, resp.text

    detail = (
        await client.get(
            f"/api/v1/attempts/{started['attempt_id']}", headers=student_headers
        )
    ).json()
    found = next(t for t in detail["tasks"] if t["task_id"] == task_id)
    assert found["payload"] == EXT_PAYLOAD
    assert found["status"] == "pending_review"
    assert found["points"] == 0.0


@pytest.mark.asyncio
async def test_extended_payload_restored_on_resume(client, student_headers, enrolled_assignment):
    """После сохранения черновика payload возвращается при повторном старте."""
    task_id = await _make_second_task_extended(enrolled_assignment["test_template_id"])
    started = await _start(client, student_headers, enrolled_assignment["assignment_id"])

    resp = await client.put(
        f"/api/v1/attempts/{started['attempt_id']}/answers",
        headers=student_headers,
        json={
            "answers": [
                {"task_id": task_id, "user_answer": "Значение", "payload": EXT_PAYLOAD}
            ]
        },
    )
    assert resp.status_code == status.HTTP_200_OK, resp.text

    resumed = await _start(client, student_headers, enrolled_assignment["assignment_id"])
    assert resumed["resumed"] is True
    found = next(t for t in resumed["tasks"] if t["task_id"] == task_id)
    assert found["payload"] == EXT_PAYLOAD
