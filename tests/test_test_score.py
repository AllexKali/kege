"""Тестовый балл (шкала перевода) в результатах попыток и аналитике (ТЗ, 12/18.5).

Проверяет, что после настройки шкалы «первичный → тестовый» для пары (предмет,
год) тестовый балл появляется:

* в ответе на сдачу попытки;
* в списке попыток ученика и в разборе попытки;
* в строках матрицы аналитики по назначению.

Если шкалы нет — тестовый балл равен ``None`` (а не 0).
"""
from fastapi import status
from sqlalchemy.future import select

from app.core.database import AsyncSessionLocal
from app.models.models import TestTemplate


async def _set_variant_year(template_id: int, year: int) -> None:
    """Проставляет год экзамена варианту: без года шкала не применяется."""
    async with AsyncSessionLocal() as session:
        template = (
            await session.execute(select(TestTemplate).where(TestTemplate.id == template_id))
        ).scalar_one()
        template.year = year
        await session.commit()


async def _put_scale(client, teacher_headers, year: int) -> None:
    resp = await client.put(
        "/api/v1/score-scales",
        headers=teacher_headers,
        json={
            "subject": "informatics",
            "year": year,
            "rows": [
                {"primary_score": 0, "test_score": 0},
                {"primary_score": 1, "test_score": 60},
                {"primary_score": 2, "test_score": 100},
            ],
        },
    )
    assert resp.status_code == status.HTTP_200_OK, resp.text


async def _submit_one_correct(client, student_headers, assignment_id: int) -> dict:
    started = await client.post(
        "/api/v1/attempts/start",
        headers=student_headers,
        json={"assignment_id": assignment_id},
    )
    assert started.status_code == status.HTTP_201_CREATED, started.text
    data = started.json()
    t1, t2 = data["tasks"][0]["task_id"], data["tasks"][1]["task_id"]
    submitted = await client.post(
        f"/api/v1/attempts/{data['attempt_id']}/submit",
        headers=student_headers,
        json={
            "answers": [
                {"task_id": t1, "user_answer": "42"},
                {"task_id": t2, "user_answer": "wrong"},
            ]
        },
    )
    assert submitted.status_code == status.HTTP_200_OK, submitted.text
    return submitted.json()


async def test_test_score_in_submit_list_and_detail(
    client, teacher_headers, student_headers, enrolled_assignment
):
    """Шкала переводит итог попытки в тестовый балл во всех ответах API."""
    await _set_variant_year(enrolled_assignment["test_template_id"], 2027)
    await _put_scale(client, teacher_headers, 2027)

    result = await _submit_one_correct(
        client, student_headers, enrolled_assignment["assignment_id"]
    )
    assert result["score"] == 1.0
    assert result["test_score"] == 60

    history = await client.get("/api/v1/attempts/", headers=student_headers)
    assert history.status_code == status.HTTP_200_OK, history.text
    summary = next(
        item for item in history.json() if item["attempt_id"] == result["attempt_id"]
    )
    assert summary["test_score"] == 60

    detail = await client.get(
        f"/api/v1/attempts/{result['attempt_id']}", headers=student_headers
    )
    assert detail.status_code == status.HTTP_200_OK, detail.text
    assert detail.json()["test_score"] == 60


async def test_test_score_none_without_scale(
    client, student_headers, enrolled_assignment
):
    """Без настроенной шкалы тестовый балл — None, а попытка считается как раньше."""
    result = await _submit_one_correct(
        client, student_headers, enrolled_assignment["assignment_id"]
    )
    assert result["score"] == 1.0
    assert result["test_score"] is None


async def test_test_score_without_variant_year_uses_single_scale(
    client, teacher_headers, student_headers, enrolled_assignment
):
    """Если у варианта нет года, применяется единственная шкала предмета."""
    await _put_scale(client, teacher_headers, 2027)

    result = await _submit_one_correct(
        client, student_headers, enrolled_assignment["assignment_id"]
    )
    assert result["test_score"] == 60

    matrix = await client.get(
        f"/api/v1/analytics/assignments/{enrolled_assignment['assignment_id']}",
        headers=teacher_headers,
    )
    student_id = next(
        row["student_id"]
        for row in matrix.json()["submissions"]
        if row["username"] == "student"
    )
    card = await client.get(
        f"/api/v1/analytics/students/{student_id}", headers=teacher_headers
    )
    assert card.status_code == status.HTTP_200_OK, card.text
    assert card.json()["attempts"][0]["test_score"] == 60


async def test_test_score_without_variant_year_is_ambiguous_with_multiple_scales(
    client, teacher_headers, student_headers, enrolled_assignment
):
    """При нескольких шкалах предмета год варианта обязателен для перевода."""
    await _put_scale(client, teacher_headers, 2027)
    await _put_scale(client, teacher_headers, 2028)

    result = await _submit_one_correct(
        client, student_headers, enrolled_assignment["assignment_id"]
    )
    assert result["test_score"] is None


async def test_test_score_in_assignment_analytics(
    client, teacher_headers, student_headers, enrolled_assignment
):
    """Матрица аналитики по назначению отдаёт тестовый балл для последней попытки."""
    await _set_variant_year(enrolled_assignment["test_template_id"], 2027)
    await _put_scale(client, teacher_headers, 2027)
    await _submit_one_correct(client, student_headers, enrolled_assignment["assignment_id"])

    resp = await client.get(
        f"/api/v1/analytics/assignments/{enrolled_assignment['assignment_id']}",
        headers=teacher_headers,
    )
    assert resp.status_code == status.HTTP_200_OK, resp.text
    submissions = {row["username"]: row for row in resp.json()["submissions"]}
    assert submissions["student"]["score"] == 1.0
    assert submissions["student"]["test_score"] == 60


async def test_test_score_in_variant_analytics(
    client, teacher_headers, student_headers, enrolled_assignment
):
    """Срез по варианту тоже переводит первичный балл в тестовый."""
    await _set_variant_year(enrolled_assignment["test_template_id"], 2027)
    await _put_scale(client, teacher_headers, 2027)
    await _submit_one_correct(client, student_headers, enrolled_assignment["assignment_id"])

    resp = await client.get(
        f"/api/v1/analytics/variants/{enrolled_assignment['test_template_id']}",
        headers=teacher_headers,
    )
    assert resp.status_code == status.HTTP_200_OK, resp.text
    submissions = {row["username"]: row for row in resp.json()["submissions"]}
    assert submissions["student"]["test_score"] == 60


async def test_test_score_in_student_card(
    client, teacher_headers, student_headers, enrolled_assignment
):
    """Карточка успеваемости ученика переводит балл каждой попытки в тестовый."""
    await _set_variant_year(enrolled_assignment["test_template_id"], 2027)
    await _put_scale(client, teacher_headers, 2027)
    await _submit_one_correct(client, student_headers, enrolled_assignment["assignment_id"])

    matrix = await client.get(
        f"/api/v1/analytics/assignments/{enrolled_assignment['assignment_id']}",
        headers=teacher_headers,
    )
    student_id = next(
        row["student_id"]
        for row in matrix.json()["submissions"]
        if row["username"] == "student"
    )

    card = await client.get(
        f"/api/v1/analytics/students/{student_id}", headers=teacher_headers
    )
    assert card.status_code == status.HTTP_200_OK, card.text
    body = card.json()
    assert body["username"] == "student"
    assert body["finished_attempts"] == 1
    assert body["average_score"] == 1.0
    assert body["attempts"][0]["score"] == 1.0
    assert body["attempts"][0]["test_score"] == 60
