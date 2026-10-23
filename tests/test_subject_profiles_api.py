"""Тесты API новых возможностей профилей предметов.

Создание предмета администратором, переопределение максимума баллов по номеру
задания, массовое назначение и переключатель вводного слайда.
"""

from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.models.models import SubjectTaskSetting
from tests.conftest import create_group


async def test_admin_can_create_subject_by_copying_template(client, admin_headers):
    resp = await client.post(
        "/api/v1/subjects",
        json={"code": "physics", "name": "Физика", "copy_from": "informatics"},
        headers=admin_headers,
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["code"] == "physics"
    assert body["name"] == "Физика"
    assert len(body["tasks"]) == 27

    # Предмет появляется в общем списке для администратора
    lst = await client.get("/api/v1/subjects", headers=admin_headers)
    assert any(s["code"] == "physics" for s in lst.json())


async def test_create_subject_from_scratch(client, admin_headers):
    resp = await client.post(
        "/api/v1/subjects",
        json={
            "code": "chemistry",
            "name": "Химия",
            "tasks": [
                {"exam_number": 1, "part": 1, "max_score": 1, "answer_types": ["text"]},
                {"exam_number": 2, "part": 2, "max_score": 3, "answer_types": ["extended"]},
            ],
            "manual_review": True,
        },
        headers=admin_headers,
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["code"] == "chemistry"
    assert body["manual_review"] is True
    assert len(body["tasks"]) == 2


async def test_create_subject_duplicate_code_forbidden(client, admin_headers):
    resp = await client.post(
        "/api/v1/subjects",
        json={"code": "informatics", "name": "Дубль", "copy_from": "informatics"},
        headers=admin_headers,
    )
    assert resp.status_code == 409


async def test_create_subject_non_admin_forbidden(client, teacher_headers):
    resp = await client.post(
        "/api/v1/subjects",
        json={"code": "physics", "name": "Физика", "copy_from": "informatics"},
        headers=teacher_headers,
    )
    assert resp.status_code == 403


async def test_teacher_cannot_create_subject(client, student_headers):
    resp = await client.post(
        "/api/v1/subjects",
        json={"code": "physics", "name": "Физика", "copy_from": "informatics"},
        headers=student_headers,
    )
    assert resp.status_code == 403


async def test_set_task_max_score_updates_profile_and_existing_tasks(
    client, admin_headers, teacher_headers, seeded_variant
):
    # Установим максимум для задания №1 по информатике
    resp = await client.put(
        "/api/v1/subjects/informatics/tasks/1",
        json={"max_score": 2.5},
        headers=admin_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    spec = next(t for t in body["tasks"] if t["exam_number"] == 1)
    assert spec["max_score"] == 2.5

    # Запись в БД
    async with AsyncSessionLocal() as session:
        setting = await session.execute(
            select(SubjectTaskSetting).where(
                SubjectTaskSetting.subject == "informatics",
                SubjectTaskSetting.exam_number == 1,
            )
        )
        s = setting.scalar_one_or_none()
        assert s is not None
        assert s.max_score == 2.5


async def test_reset_task_max_score_restores_profile_value(client, admin_headers):
    # Сначала переопределим
    r1 = await client.put(
        "/api/v1/subjects/informatics/tasks/2",
        json={"max_score": 3.0},
        headers=admin_headers,
    )
    assert r1.status_code == 200

    # Сбросим
    r2 = await client.delete(
        "/api/v1/subjects/informatics/tasks/2",
        headers=admin_headers,
    )
    assert r2.status_code == 200, r2.text
    body = r2.json()
    spec = next(t for t in body["tasks"] if t["exam_number"] == 2)
    # По умолчанию для информатики задание 2 — 1 балл (кроме 26/27)
    assert spec["max_score"] == 1.0

    async with AsyncSessionLocal() as session:
        setting = await session.execute(
            select(SubjectTaskSetting).where(
                SubjectTaskSetting.subject == "informatics",
                SubjectTaskSetting.exam_number == 2,
            )
        )
        assert setting.scalar_one_or_none() is None


async def test_set_task_max_score_for_unknown_task_forbidden(client, admin_headers):
    resp = await client.put(
        "/api/v1/subjects/informatics/tasks/999",
        json={"max_score": 1.0},
        headers=admin_headers,
    )
    assert resp.status_code == 404


async def test_bulk_assign_to_multiple_groups_and_students(
    client, teacher_headers, student_headers, seeded_variant, make_user, auth_headers
):
    g1 = await create_group(client, teacher_headers, name="Группа 1")
    g2 = await create_group(client, teacher_headers, name="Группа 2")

    await make_user("student2", "pass1234", "student")
    from tests.conftest import get_user_id, get_group_invite_code

    # Зачисляем учеников в группы учителя
    for g in (g1, g2):
        code = await get_group_invite_code(client, teacher_headers, g)
        await client.post("/api/v1/groups/join", json={"invite_code": code}, headers=student_headers)
    code2 = await get_group_invite_code(client, teacher_headers, g1)
    s2_headers = await auth_headers("student2", "pass1234")
    await client.post("/api/v1/groups/join", json={"invite_code": code2}, headers=s2_headers)

    s1 = await get_user_id("student")
    s2 = await get_user_id("student2")

    resp = await client.post(
        "/api/v1/assignments/bulk",
        json={
            "test_template_id": seeded_variant["test_template_id"],
            "group_ids": [g1, g2],
            "student_ids": [s1, s2],
            "show_intro": False,
            "mode": "trainer",
        },
        headers=teacher_headers,
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["count"] == 4
    assert len(body["assignments"]) == 4
    # Все назначения созданы с нужными настройками
    for a in body["assignments"]:
        assert a["show_intro"] is False
        assert a["mode"] == "trainer"


async def test_assignment_create_and_update_show_intro(client, teacher_headers, seeded_variant):
    g = await create_group(client, teacher_headers)
    # Создаём с show_intro=False
    resp = await client.post(
        "/api/v1/assignments/",
        json={
            "test_template_id": seeded_variant["test_template_id"],
            "group_id": g,
            "show_intro": False,
        },
        headers=teacher_headers,
    )
    assert resp.status_code == 201, resp.text
    aid = resp.json()["id"]
    assert resp.json()["show_intro"] is False

    # Обновляем включаем обратно
    r2 = await client.patch(
        f"/api/v1/assignments/{aid}",
        json={"show_intro": True},
        headers=teacher_headers,
    )
    assert r2.status_code == 200, r2.text
    assert r2.json()["show_intro"] is True
