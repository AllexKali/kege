"""Тесты аналитики по критериям (Этап 5, ТЗ раздел 12, п. 18.5).

Проверяют новые срезы:

* статистику по критериям Части 2 («где группа теряет баллы чаще всего»);
* срез по типовым причинам снятия баллов (журнал замечаний);
* динамику ученика по критериям;
* расширение среза по номерам заданий долей полученного балла от максимума;
* предметную изоляцию срезов (ТЗ, раздел 4.2.5).
"""
import pytest
from fastapi import status
from sqlalchemy.future import select

from app.core.database import AsyncSessionLocal
from app.models.models import Task, TestTemplateTask
from tests.conftest import get_user_id

EXT_PAYLOAD = {"Обоснование": "Потому что", "Примеры": ["раз", "два"]}

RUBRIC = {
    "reference_answer": "**Эталон**",
    "guidance": "Учитывать точность",
    "typical_reasons": ["неточность в факте", "повтор"],
    "criteria": [
        {"code": "24.1", "title": "Первый критерий", "max_points": 2.0, "mode": "deduction"},
        {"code": "24.2", "title": "Второй критерий", "max_points": 1.0, "mode": "deduction"},
    ],
}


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


async def _setup_reviewed(
    client, admin_headers, teacher_headers, student_headers, enrolled_assignment
) -> str:
    """Готовит завершённую проверку Части 2 и возвращает id задания."""
    task_id = await _make_extended(enrolled_assignment["test_template_id"])
    rubric_resp = await client.put(
        f"/api/v1/tasks/{task_id}/rubric", headers=admin_headers, json=RUBRIC
    )
    assert rubric_resp.status_code == status.HTTP_200_OK, rubric_resp.text
    criteria = rubric_resp.json()["criteria"]

    start = await client.post(
        "/api/v1/attempts/start",
        headers=student_headers,
        json={"assignment_id": enrolled_assignment["assignment_id"]},
    )
    started = start.json()
    submit = await client.post(
        f"/api/v1/attempts/{started['attempt_id']}/submit",
        headers=student_headers,
        json={
            "answers": [
                {"task_id": task_id, "user_answer": "Потому что\nраз, два", "payload": EXT_PAYLOAD}
            ]
        },
    )
    assert submit.status_code == status.HTTP_200_OK, submit.text

    queue = await client.get("/api/v1/reviews/queue", headers=teacher_headers)
    assert queue.status_code == status.HTTP_200_OK, queue.text
    item = next(i for i in queue.json()["items"] if i["task_id"] == task_id)
    done = await client.post(
        f"/api/v1/reviews/{item['answer_id']}/complete",
        headers=teacher_headers,
        json=_score_body(criteria),
    )
    assert done.status_code == status.HTTP_200_OK, done.text
    return task_id


@pytest.mark.asyncio
async def test_criteria_statistics_and_reasons(
    client, admin_headers, teacher_headers, student_headers, enrolled_assignment
):
    """Срез по критериям и по причинам снятия считает потери баллов группы."""
    await _setup_reviewed(
        client, admin_headers, teacher_headers, student_headers, enrolled_assignment
    )

    resp = await client.get(
        "/api/v1/analytics/criteria",
        params={"subject": "informatics"},
        headers=teacher_headers,
    )
    assert resp.status_code == status.HTTP_200_OK, resp.text
    data = resp.json()
    assert data["subject"] == "informatics"
    assert data["reviews_count"] == 1
    assert data["total_loss"] == 0.5

    by_code = {item["criterion_code"]: item for item in data["criteria"]}
    assert by_code["24.1"]["task_number"] == 2
    assert by_code["24.1"]["max_points"] == 2.0
    assert by_code["24.1"]["points"] == 1.5
    assert by_code["24.1"]["loss"] == 0.5
    assert by_code["24.1"]["loss_share_percent"] == 100.0
    assert by_code["24.2"]["loss"] == 0.0
    # Критерий с наибольшей потерей — первым.
    assert data["criteria"][0]["criterion_code"] == "24.1"

    reasons = await client.get(
        "/api/v1/analytics/criteria/reasons",
        params={"subject": "informatics"},
        headers=teacher_headers,
    )
    assert reasons.status_code == status.HTTP_200_OK, reasons.text
    payload = reasons.json()
    assert payload["total_annotations"] == 1
    assert payload["reasons"][0]["reason"] == "неточность в факте"
    assert payload["reasons"][0]["points_delta"] == 0.5
    assert payload["reasons"][0]["share_percent"] == 100.0


@pytest.mark.asyncio
async def test_criteria_scope_by_assignment(
    client, admin_headers, teacher_headers, student_headers, enrolled_assignment
):
    """Срез можно ограничить назначением; чужое назначение даёт 403."""
    await _setup_reviewed(
        client, admin_headers, teacher_headers, student_headers, enrolled_assignment
    )

    scoped = await client.get(
        "/api/v1/analytics/criteria",
        params={
            "subject": "informatics",
            "assignment_id": enrolled_assignment["assignment_id"],
        },
        headers=teacher_headers,
    )
    assert scoped.status_code == status.HTTP_200_OK, scoped.text
    assert scoped.json()["reviews_count"] == 1

    foreign = await client.get(
        "/api/v1/analytics/criteria",
        params={"subject": "informatics", "assignment_id": 999999},
        headers=teacher_headers,
    )
    assert foreign.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.asyncio
async def test_student_criteria_dynamics(
    client,
    admin_headers,
    teacher_headers,
    teacher2_headers,
    student_headers,
    enrolled_assignment,
):
    """Динамика ученика показывает баллы по критериям в каждой проверке."""
    await _setup_reviewed(
        client, admin_headers, teacher_headers, student_headers, enrolled_assignment
    )
    student_id = await get_user_id("student")

    resp = await client.get(
        f"/api/v1/analytics/students/{student_id}/criteria",
        params={"subject": "informatics"},
        headers=teacher_headers,
    )
    assert resp.status_code == status.HTTP_200_OK, resp.text
    data = resp.json()
    assert data["username"] == "student"
    assert len(data["points"]) == 1
    entry = data["points"][0]
    assert entry["subject"] == "informatics"
    assert entry["variant_title"]
    codes = {c["criterion_code"] for c in entry["criteria"]}
    assert codes == {"24.1", "24.2"}

    # Чужому учителю данные ученика недоступны.
    other = await client.get(
        f"/api/v1/analytics/students/{student_id}/criteria",
        headers=teacher2_headers,
    )
    assert other.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.asyncio
async def test_criteria_subject_is_required_and_isolated(client, teacher_headers):
    """Без предмета — 422; по недоступному предмету — 403 (ТЗ, раздел 4.2.5)."""
    missing = await client.get("/api/v1/analytics/criteria", headers=teacher_headers)
    assert missing.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    isolated = await client.get(
        "/api/v1/analytics/criteria",
        params={"subject": "history"},
        headers=teacher_headers,
    )
    assert isolated.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.asyncio
async def test_tasks_stats_points_ratio(
    client, teacher_headers, student_headers, enrolled_assignment
):
    """Срез по номерам заданий отдаёт долю набранного балла и предмет."""
    start = await client.post(
        "/api/v1/attempts/start",
        headers=student_headers,
        json={"assignment_id": enrolled_assignment["assignment_id"]},
    )
    started = start.json()
    submit = await client.post(
        f"/api/v1/attempts/{started['attempt_id']}/submit",
        headers=student_headers,
        json={
            "answers": [
                {"task_id": task["task_id"], "user_answer": "42"}
                for task in started["tasks"]
            ]
        },
    )
    assert submit.status_code == status.HTTP_200_OK, submit.text

    resp = await client.get(
        f"/api/v1/analytics/groups/{enrolled_assignment['group_id']}/tasks-stats",
        headers=teacher_headers,
    )
    assert resp.status_code == status.HTTP_200_OK, resp.text
    stats = {item["task_number"]: item for item in resp.json()["tasks_statistics"]}
    assert stats[1]["points_max"] == 1.0
    assert stats[1]["points_earned"] == 1.0
    assert stats[1]["score_ratio_percent"] == 100.0
    assert all(item["subject"] == "informatics" for item in resp.json()["tasks_statistics"])
