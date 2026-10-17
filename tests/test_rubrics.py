"""Тесты рубрик заданий Части 2 (Этап 3, ТЗ разделы 9.2, 14).

Проверяют:
- чтение/сохранение рубрики для задания ``extended``;
- запрет рубрики для заданий других типов (422);
- валидацию структуры (элементы/шкала) и суммы баллов (422);
- проверку доступа: учитель без прав на задание получает 403.

Вариант в фикстуре ``seeded_variant`` импортирован администратором, поэтому
успешные операции выполняются от ``admin_headers`` (администратор имеет доступ
к любому заданию).
"""
import pytest
from fastapi import status
from sqlalchemy.future import select

from app.core.database import AsyncSessionLocal
from app.models.models import Task, TestTemplateTask

RUBRIC_VALID = {
    "reference_answer": "**Эталон**",
    "guidance": "Учитывать фактическую точность",
    "typical_reasons": ["неточность в факте", "повтор"],
    "criteria": [
        {
            "code": "24.1",
            "title": "Первый критерий",
            "max_points": 2.0,
            "mode": "checklist",
            "elements": [
                {"label": "Первый элемент", "accepted": ["1-й элемент"]},
                {"label": "Второй элемент"},
            ],
            "scale": {"2": 2.0, "1": 1.0, "0": 0.0},
            "cancel_on_wrong": False,
        },
        {
            "code": "24.2",
            "title": "Второй критерий",
            "max_points": 1.0,
            "mode": "deduction",
            "penalty": {"wrong_extra": -1},
        },
    ],
}


async def _make_extended(task_template_id: int, max_score: float = 3.0) -> str:
    """Делает первое задание варианта развёрнутым и возвращает его id."""
    async with AsyncSessionLocal() as session:
        link = (
            await session.execute(
                select(TestTemplateTask)
                .where(TestTemplateTask.test_template_id == task_template_id)
                .order_by(TestTemplateTask.order)
            )
        ).scalars().first()
        assert link is not None
        task = (
            await session.execute(select(Task).where(Task.id == link.task_id))
        ).scalar_one()
        task.answer_type = "extended"
        task.part = 2
        task.max_score = max_score
        await session.commit()
        return str(task.id)


@pytest.mark.asyncio
async def test_rubric_get_empty_for_extended_task(client, admin_headers, seeded_variant):
    """GET возвращает пустую рубрику, пока она не заведена."""
    task_id = await _make_extended(seeded_variant["test_template_id"])
    resp = await client.get(f"/api/v1/tasks/{task_id}/rubric", headers=admin_headers)
    assert resp.status_code == status.HTTP_200_OK
    data = resp.json()
    assert data["exists"] is False
    assert data["criteria"] == []
    assert data["max_score"] == 3.0


@pytest.mark.asyncio
async def test_rubric_put_and_get_roundtrip(client, admin_headers, seeded_variant):
    """PUT создаёт рубрику, GET возвращает сохранённые значения."""
    task_id = await _make_extended(seeded_variant["test_template_id"])
    resp = await client.put(
        f"/api/v1/tasks/{task_id}/rubric", headers=admin_headers, json=RUBRIC_VALID
    )
    assert resp.status_code == status.HTTP_200_OK, resp.text
    data = resp.json()
    assert data["exists"] is True
    assert data["max_score"] == 3.0
    assert len(data["criteria"]) == 2
    assert data["reference_answer"] == "**Эталон**"
    assert data["criteria"][0]["code"] == "24.1"
    assert data["criteria"][0]["scale"]["1"] == 1.0

    resp2 = await client.get(f"/api/v1/tasks/{task_id}/rubric", headers=admin_headers)
    assert resp2.status_code == status.HTTP_200_OK
    data2 = resp2.json()
    assert data2["exists"] is True
    assert data2["criteria"][1]["title"] == "Второй критерий"

    # Повторный PUT заменяет рубрику целиком.
    resp3 = await client.put(
        f"/api/v1/tasks/{task_id}/rubric", headers=admin_headers, json=RUBRIC_VALID
    )
    assert resp3.status_code == status.HTTP_200_OK
    assert len(resp3.json()["criteria"]) == 2


@pytest.mark.asyncio
async def test_rubric_requires_extended(client, admin_headers, seeded_variant):
    """Для задания не ``extended`` рубрика недоступна (422)."""
    async with AsyncSessionLocal() as session:
        link = (
            await session.execute(
                select(TestTemplateTask)
                .where(TestTemplateTask.test_template_id == seeded_variant["test_template_id"])
                .order_by(TestTemplateTask.order)
            )
        ).scalars().first()
        task = (await session.execute(select(Task).where(Task.id == link.task_id))).scalar_one()
        task.answer_type = "text"
        task.part = 1
        await session.commit()
        task_id = str(task.id)

    assert (
        await client.get(f"/api/v1/tasks/{task_id}/rubric", headers=admin_headers)
    ).status_code == status.HTTP_422_UNPROCESSABLE_ENTITY
    assert (
        await client.put(
            f"/api/v1/tasks/{task_id}/rubric", headers=admin_headers, json=RUBRIC_VALID
        )
    ).status_code == status.HTTP_422_UNPROCESSABLE_ENTITY


@pytest.mark.asyncio
async def test_rubric_sum_must_match_max_score(client, admin_headers, seeded_variant):
    """Сумма баллов критериев должна совпадать с максимумом задания."""
    # max_score = 5, а сумма критериев = 3 → 422.
    task_id = await _make_extended(seeded_variant["test_template_id"], max_score=5.0)
    resp = await client.put(
        f"/api/v1/tasks/{task_id}/rubric", headers=admin_headers, json=RUBRIC_VALID
    )
    assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY


@pytest.mark.asyncio
async def test_rubric_checklist_requires_elements_and_scale(client, admin_headers, seeded_variant):
    """checklist без элементов или без шкалы отклоняется."""
    task_id = await _make_extended(seeded_variant["test_template_id"])
    bad = {
        "criteria": [
            {"title": "К1", "max_points": 3.0, "mode": "checklist", "elements": [], "scale": {}}
        ]
    }
    resp = await client.put(
        f"/api/v1/tasks/{task_id}/rubric", headers=admin_headers, json=bad
    )
    assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY


@pytest.mark.asyncio
async def test_rubric_empty_criteria_rejected(client, admin_headers, seeded_variant):
    """Рубрика без критериев отклоняется."""
    task_id = await _make_extended(seeded_variant["test_template_id"])
    resp = await client.put(
        f"/api/v1/tasks/{task_id}/rubric", headers=admin_headers, json={"criteria": []}
    )
    assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY


@pytest.mark.asyncio
async def test_rubric_forbidden_without_task_access(
    client, teacher_headers, admin_headers, seeded_variant
):
    """Учитель, не автор варианта с заданием, не получает доступ к рубрике (403)."""
    task_id = await _make_extended(seeded_variant["test_template_id"])
    resp = await client.get(f"/api/v1/tasks/{task_id}/rubric", headers=teacher_headers)
    assert resp.status_code == status.HTTP_403_FORBIDDEN
    resp = await client.put(
        f"/api/v1/tasks/{task_id}/rubric", headers=teacher_headers, json=RUBRIC_VALID
    )
    assert resp.status_code == status.HTTP_403_FORBIDDEN
