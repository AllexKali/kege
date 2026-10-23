"""Тесты шкалы перевода баллов (Этап 5, ТЗ разделы 4.2, 13, 18.5).

Проверяют настройку шкалы «первичный → тестовый» по паре (предмет, год),
валидацию (уникальность, монотонность, максимум первичного балла) и доступ:
учитель видит и меняет только свои предметы, администратор — любые.
"""
import pytest
from fastapi import status

SCALE_ROWS = [
    {"primary_score": 0, "test_score": 0},
    {"primary_score": 5, "test_score": 40},
    {"primary_score": 10, "test_score": 70},
    {"primary_score": 29, "test_score": 100},
]


async def test_score_scale_set_list_convert(client, teacher_headers):
    """Шкала сохраняется целиком, читается, и по ней переводится первичный балл."""
    empty = await client.get("/api/v1/score-scales", headers=teacher_headers)
    assert empty.status_code == status.HTTP_200_OK, empty.text
    assert empty.json() == []

    resp = await client.put(
        "/api/v1/score-scales",
        headers=teacher_headers,
        json={"subject": "informatics", "year": 2027, "rows": list(reversed(SCALE_ROWS))},
    )
    assert resp.status_code == status.HTTP_200_OK, resp.text
    data = resp.json()
    assert data["subject"] == "informatics"
    assert data["year"] == 2027
    # Максимум первичного балла берётся из профиля предмета (25×1 + 2×2).
    assert data["max_primary_score"] == 29
    # Строки возвращаются упорядоченными по первичному баллу.
    assert [row["primary_score"] for row in data["rows"]] == [0, 5, 10, 29]

    listed = await client.get(
        "/api/v1/score-scales?subject=informatics&year=2027", headers=teacher_headers
    )
    assert listed.status_code == status.HTTP_200_OK, listed.text
    scales = listed.json()
    assert len(scales) == 1
    assert scales[0]["rows"] == data["rows"]

    # Точное совпадение и «ступенчатый» перевод между строками.
    exact = await client.get(
        "/api/v1/score-scales/convert",
        params={"subject": "informatics", "year": 2027, "primary_score": 5},
        headers=teacher_headers,
    )
    assert exact.status_code == status.HTTP_200_OK, exact.text
    assert exact.json()["test_score"] == 40

    between = await client.get(
        "/api/v1/score-scales/convert",
        params={"subject": "informatics", "year": 2027, "primary_score": 7},
        headers=teacher_headers,
    )
    assert between.json()["test_score"] == 40


async def test_score_scale_without_rows_returns_null(client, teacher_headers):
    """Если шкалы для года нет, перевод возвращает None, а не ошибку."""
    resp = await client.get(
        "/api/v1/score-scales/convert",
        params={"subject": "informatics", "year": 2099, "primary_score": 10},
        headers=teacher_headers,
    )
    assert resp.status_code == status.HTTP_200_OK, resp.text
    assert resp.json()["test_score"] is None


async def test_score_scale_replaces_rows(client, teacher_headers):
    """Повторный PUT полностью заменяет прежнюю шкалу, а не дополняет её."""
    await client.put(
        "/api/v1/score-scales",
        headers=teacher_headers,
        json={"subject": "informatics", "year": 2027, "rows": SCALE_ROWS},
    )
    replaced = await client.put(
        "/api/v1/score-scales",
        headers=teacher_headers,
        json={
            "subject": "informatics",
            "year": 2027,
            "rows": [
                {"primary_score": 0, "test_score": 0},
                {"primary_score": 29, "test_score": 100},
            ],
        },
    )
    assert replaced.status_code == status.HTTP_200_OK, replaced.text
    assert len(replaced.json()["rows"]) == 2

    listed = await client.get(
        "/api/v1/score-scales?subject=informatics&year=2027", headers=teacher_headers
    )
    assert len(listed.json()[0]["rows"]) == 2


async def test_score_scale_validation(client, teacher_headers):
    """Дубли первичных баллов и убывающий тестовый балл отклоняются."""
    duplicate = await client.put(
        "/api/v1/score-scales",
        headers=teacher_headers,
        json={
            "subject": "informatics",
            "year": 2027,
            "rows": [
                {"primary_score": 0, "test_score": 0},
                {"primary_score": 0, "test_score": 1},
            ],
        },
    )
    assert duplicate.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    decreasing = await client.put(
        "/api/v1/score-scales",
        headers=teacher_headers,
        json={
            "subject": "informatics",
            "year": 2027,
            "rows": [
                {"primary_score": 0, "test_score": 50},
                {"primary_score": 10, "test_score": 30},
            ],
        },
    )
    assert decreasing.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY


async def test_score_scale_primary_over_subject_max(client, teacher_headers):
    """Первичный балл выше максимума предмета отклоняется с 422."""
    resp = await client.put(
        "/api/v1/score-scales",
        headers=teacher_headers,
        json={
            "subject": "informatics",
            "year": 2027,
            "rows": [{"primary_score": 30, "test_score": 100}],
        },
    )
    assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY, resp.text


async def test_score_scale_history_accepts_full_primary_range(client, admin_headers):
    """История: максимум 43, хотя максимумы заданий заданы не для всех номеров."""
    resp = await client.put(
        "/api/v1/score-scales",
        headers=admin_headers,
        json={
            "subject": "history",
            "year": 2027,
            "rows": [
                {"primary_score": 0, "test_score": 0},
                {"primary_score": 8, "test_score": 50},
                {"primary_score": 43, "test_score": 100},
            ],
        },
    )
    assert resp.status_code == status.HTTP_200_OK, resp.text
    body = resp.json()
    assert body["max_primary_score"] == 43
    assert [row["primary_score"] for row in body["rows"]] == [0, 8, 43]

    over = await client.put(
        "/api/v1/score-scales",
        headers=admin_headers,
        json={
            "subject": "history",
            "year": 2027,
            "rows": [{"primary_score": 44, "test_score": 100}],
        },
    )
    assert over.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY, over.text


async def test_score_scale_custom_max_primary(client, teacher_headers):
    """Максимум первичного балла задаётся в шкале и ограничивает её строки."""
    resp = await client.put(
        "/api/v1/score-scales",
        headers=teacher_headers,
        json={
            "subject": "informatics",
            "year": 2027,
            "max_primary_score": 40,
            "rows": [
                {"primary_score": 0, "test_score": 0},
                {"primary_score": 40, "test_score": 100},
            ],
        },
    )
    assert resp.status_code == status.HTTP_200_OK, resp.text
    assert resp.json()["max_primary_score"] == 40

    listed = await client.get(
        "/api/v1/score-scales?subject=informatics&year=2027", headers=teacher_headers
    )
    assert listed.json()[0]["max_primary_score"] == 40

    # Свой максимум разрешает первичный балл выше профильного (у информатики 29).
    allowed = await client.put(
        "/api/v1/score-scales",
        headers=teacher_headers,
        json={
            "subject": "informatics",
            "year": 2027,
            "max_primary_score": 40,
            "rows": [{"primary_score": 35, "test_score": 90}],
        },
    )
    assert allowed.status_code == status.HTTP_200_OK, allowed.text

    # Но не выше сохранённого максимума шкалы.
    over = await client.put(
        "/api/v1/score-scales",
        headers=teacher_headers,
        json={
            "subject": "informatics",
            "year": 2027,
            "max_primary_score": 40,
            "rows": [{"primary_score": 41, "test_score": 100}],
        },
    )
    assert over.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY, over.text


async def test_score_scale_custom_max_resets_to_profile(client, teacher_headers):
    """Без поля max_primary_score действует максимум профиля и прежняя настройка сбрасывается."""
    saved = await client.put(
        "/api/v1/score-scales",
        headers=teacher_headers,
        json={
            "subject": "informatics",
            "year": 2027,
            "max_primary_score": 40,
            "rows": [{"primary_score": 0, "test_score": 0}],
        },
    )
    assert saved.status_code == status.HTTP_200_OK, saved.text

    reset = await client.put(
        "/api/v1/score-scales",
        headers=teacher_headers,
        json={
            "subject": "informatics",
            "year": 2027,
            "rows": [{"primary_score": 0, "test_score": 0}],
        },
    )
    assert reset.status_code == status.HTTP_200_OK, reset.text
    assert reset.json()["max_primary_score"] == 29

    listed = await client.get(
        "/api/v1/score-scales?subject=informatics&year=2027", headers=teacher_headers
    )
    assert listed.json()[0]["max_primary_score"] == 29


async def test_score_scale_unknown_subject(client, teacher_headers):
    """Неизвестный предмет — 404."""
    resp = await client.put(
        "/api/v1/score-scales",
        headers=teacher_headers,
        json={"subject": "nope", "year": 2027, "rows": []},
    )
    assert resp.status_code == status.HTTP_404_NOT_FOUND


async def test_score_scale_subject_isolation(
    client, teacher_headers, teacher2_headers, admin_headers
):
    """Учитель без предмета получает 403 на чтение и запись, админ — доступ."""
    forbidden = await client.get(
        "/api/v1/score-scales", params={"subject": "history"}, headers=teacher_headers
    )
    assert forbidden.status_code == status.HTTP_403_FORBIDDEN

    forbidden_put = await client.put(
        "/api/v1/score-scales",
        headers=teacher_headers,
        json={"subject": "history", "year": 2027, "rows": []},
    )
    assert forbidden_put.status_code == status.HTTP_403_FORBIDDEN

    # Шкала, сохранённая администратором, учителю без этого предмета не видна.
    admin_put = await client.put(
        "/api/v1/score-scales",
        headers=admin_headers,
        json={
            "subject": "history",
            "year": 2027,
            "rows": [{"primary_score": 0, "test_score": 0}],
        },
    )
    assert admin_put.status_code == status.HTTP_200_OK, admin_put.text

    other = await client.get("/api/v1/score-scales", headers=teacher2_headers)
    assert other.status_code == status.HTTP_200_OK
    assert all(scale["subject"] != "history" for scale in other.json())
