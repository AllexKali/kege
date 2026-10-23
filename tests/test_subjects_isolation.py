"""Этап 1 мультисубъектной платформы.

Проверяем справочник предметов, назначение предметов учителям, предметную
изоляцию вариантов/назначений и метаданные заданий (ТЗ, разделы 4, 5, 13).
"""
import pytest

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.database import AsyncSessionLocal
from app.models.models import Task
from app.models.models import TestTemplate as VariantModel
from app.models.models import TestTemplateTask as VariantTaskLink
from tests.conftest import create_group, get_user_id


FAKE_TASKS = [
    {
        "taskId": 90001,
        "number": 26,
        "text": "<p>Задание 26</p>",
        "key": "10 20",
        "comment": "источник",
        "solution": "<p>решение</p>",
        "files": [],
    },
    {
        "taskId": 90002,
        "number": 1,
        "text": "<p>Задание 1</p>",
        "key": "42",
        "comment": "источник",
        "solution": "",
        "files": [],
    },
]


def _mock_import(monkeypatch):
    async def fake_fetch(kim_number):
        return FAKE_TASKS

    monkeypatch.setattr("app.services.kege_importer.fetch_kim_variant", fake_fetch)


async def _import(client, headers, kim=88001):
    return await client.post(f"/api/v1/tasks/import/{kim}?is_public=true", headers=headers)


# --------------------------------------------------------------- справочник предметов


async def test_subjects_catalog_admin_sees_all(client, admin_headers):
    resp = await client.get("/api/v1/subjects", headers=admin_headers)
    assert resp.status_code == 200, resp.text
    codes = {s["code"] for s in resp.json()}
    assert codes == {"informatics", "history", "social_studies"}


async def test_subjects_catalog_teacher_own(client, teacher_headers):
    resp = await client.get("/api/v1/subjects", headers=teacher_headers)
    assert resp.status_code == 200, resp.text
    assert [s["code"] for s in resp.json()] == ["informatics"]


async def test_subjects_catalog_forbidden_without_token(client):
    resp = await client.get("/api/v1/subjects")
    assert resp.status_code == 401


# --------------------------------------------------------------- предметы при создании


async def test_create_teacher_with_explicit_subjects(client, admin_headers):
    created = await client.post(
        "/api/v1/users/",
        json={
            "username": "hist_teacher",
            "password": "secret123",
            "role": "teacher",
            "subjects": ["history"],
        },
        headers=admin_headers,
    )
    assert created.status_code == 201, created.text
    user_id = created.json()["id"]

    subjects = await client.get(f"/api/v1/users/{user_id}/subjects", headers=admin_headers)
    assert subjects.status_code == 200, subjects.text
    assert subjects.json()["subjects"] == ["history"]


async def test_create_teacher_defaults_to_informatics(client, admin_headers):
    created = await client.post(
        "/api/v1/users/",
        json={"username": "default_teacher", "password": "secret123", "role": "teacher"},
        headers=admin_headers,
    )
    assert created.status_code == 201, created.text
    user_id = created.json()["id"]

    subjects = await client.get(f"/api/v1/users/{user_id}/subjects", headers=admin_headers)
    assert subjects.json()["subjects"] == ["informatics"]


async def test_create_teacher_with_empty_subjects(client, admin_headers):
    created = await client.post(
        "/api/v1/users/",
        json={
            "username": "no_subject_teacher",
            "password": "secret123",
            "role": "teacher",
            "subjects": [],
        },
        headers=admin_headers,
    )
    assert created.status_code == 201, created.text
    user_id = created.json()["id"]

    subjects = await client.get(f"/api/v1/users/{user_id}/subjects", headers=admin_headers)
    assert subjects.json()["subjects"] == []


async def test_create_teacher_unknown_subject_rejected(client, admin_headers):
    resp = await client.post(
        "/api/v1/users/",
        json={
            "username": "chem_teacher",
            "password": "secret123",
            "role": "teacher",
            "subjects": ["chemistry"],
        },
        headers=admin_headers,
    )
    assert resp.status_code == 400
    assert "chemistry" in resp.json()["detail"]


async def test_student_creation_ignores_subjects(client, admin_headers):
    created = await client.post(
        "/api/v1/users/",
        json={
            "username": "pupil_subj",
            "password": "secret123",
            "role": "student",
            "subjects": ["history"],
        },
        headers=admin_headers,
    )
    assert created.status_code == 201, created.text
    user_id = created.json()["id"]

    subjects = await client.get(f"/api/v1/users/{user_id}/subjects", headers=admin_headers)
    # Предметы назначаются только учителям.
    assert subjects.status_code == 400


# --------------------------------------------------------------- GET/PUT предметов


async def test_put_user_subjects_replaces_set(client, admin_headers, teacher_headers):
    user_id = await get_user_id("teacher")

    resp = await client.put(
        f"/api/v1/users/{user_id}/subjects",
        json={"subjects": ["history", "social_studies"]},
        headers=admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert set(resp.json()["subjects"]) == {"history", "social_studies"}

    # Повторная замена — не дополнение, а полная замена набора.
    resp2 = await client.put(
        f"/api/v1/users/{user_id}/subjects",
        json={"subjects": ["history"]},
        headers=admin_headers,
    )
    assert resp2.json()["subjects"] == ["history"]


async def test_put_user_subjects_forbidden_for_teacher(client, teacher_headers, admin_headers):
    user_id = await get_user_id("teacher")
    resp = await client.put(
        f"/api/v1/users/{user_id}/subjects",
        json={"subjects": ["history"]},
        headers=teacher_headers,
    )
    assert resp.status_code == 403


async def test_put_user_subjects_unknown_code(client, admin_headers, teacher_headers):
    user_id = await get_user_id("teacher")
    resp = await client.put(
        f"/api/v1/users/{user_id}/subjects",
        json={"subjects": ["chemistry"]},
        headers=admin_headers,
    )
    assert resp.status_code == 400


async def test_put_user_subjects_admin_target_rejected(client, admin_headers):
    admin_id = await get_user_id("admin")
    resp = await client.put(
        f"/api/v1/users/{admin_id}/subjects",
        json={"subjects": ["history"]},
        headers=admin_headers,
    )
    assert resp.status_code == 400


# --------------------------------------------------------------- изоляция импорта


async def test_import_requires_informatics_subject(
    client, admin_headers, teacher_headers, monkeypatch
):
    _mock_import(monkeypatch)
    teacher_id = await get_user_id("teacher")
    # Отзываем информатику, оставляя только историю.
    await client.put(
        f"/api/v1/users/{teacher_id}/subjects",
        json={"subjects": ["history"]},
        headers=admin_headers,
    )

    resp = await _import(client, teacher_headers, kim=88011)
    assert resp.status_code == 403


async def test_import_forbidden_without_any_subjects(
    client, admin_headers, teacher_headers, monkeypatch
):
    _mock_import(monkeypatch)
    teacher_id = await get_user_id("teacher")
    await client.put(
        f"/api/v1/users/{teacher_id}/subjects",
        json={"subjects": []},
        headers=admin_headers,
    )

    resp = await _import(client, teacher_headers, kim=88012)
    assert resp.status_code == 403
    assert "предмет" in resp.json()["detail"].lower()


async def test_import_allowed_with_informatics(client, teacher_headers, monkeypatch):
    _mock_import(monkeypatch)
    resp = await _import(client, teacher_headers, kim=88013)
    assert resp.status_code == 201, resp.text


async def test_imported_variant_exposes_subject_metadata(client, admin_headers, monkeypatch):
    _mock_import(monkeypatch)
    resp = await _import(client, admin_headers, kim=88014)
    variant_id = resp.json()["test_template_id"]

    detail = await client.get(f"/api/v1/tasks/variants/{variant_id}", headers=admin_headers)
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["subject"] == "informatics"
    assert body["kind"] == "exam"
    assert body["source"] == "kompege"

    by_number = {t["number"]: t for t in body["tasks"]}
    assert by_number[26]["max_score"] == 2  # ключ из двух частей
    assert by_number[26]["part"] == 1
    assert by_number[1]["max_score"] == 1


# --------------------------------------------------------------- изоляция вариантов


async def test_list_variants_subject_filter(client, admin_headers, monkeypatch):
    _mock_import(monkeypatch)
    await _import(client, admin_headers, kim=88021)

    informatics = await client.get("/api/v1/tasks/variants?subject=informatics", headers=admin_headers)
    assert informatics.status_code == 200
    assert len(informatics.json()) >= 1

    history = await client.get("/api/v1/tasks/variants?subject=history", headers=admin_headers)
    assert history.json() == []


async def test_teacher_does_not_see_other_subject_variants(
    client, admin_headers, teacher_headers, monkeypatch
):
    _mock_import(monkeypatch)
    await _import(client, admin_headers, kim=88022)

    teacher_id = await get_user_id("teacher")
    await client.put(
        f"/api/v1/users/{teacher_id}/subjects",
        json={"subjects": ["history"]},
        headers=admin_headers,
    )

    resp = await client.get("/api/v1/tasks/variants", headers=teacher_headers)
    assert resp.status_code == 200
    assert resp.json() == []


async def test_patch_variant_subject_is_immutable(client, admin_headers, monkeypatch):
    _mock_import(monkeypatch)
    resp = await _import(client, admin_headers, kim=88023)
    variant_id = resp.json()["test_template_id"]

    patch = await client.patch(
        f"/api/v1/tasks/variants/{variant_id}",
        json={"subject": "history"},
        headers=admin_headers,
    )
    assert patch.status_code == 422


async def test_patch_variant_same_subject_is_noop(client, admin_headers, monkeypatch):
    _mock_import(monkeypatch)
    resp = await _import(client, admin_headers, kim=88024)
    variant_id = resp.json()["test_template_id"]

    patch = await client.patch(
        f"/api/v1/tasks/variants/{variant_id}",
        json={"subject": "informatics", "is_public": True},
        headers=admin_headers,
    )
    assert patch.status_code == 200, patch.text
    assert patch.json()["subject"] == "informatics"


# --------------------------------------------------------------- изоляция назначений


async def test_assignment_requires_subject_access(
    client, admin_headers, teacher2_headers, monkeypatch
):
    _mock_import(monkeypatch)
    resp = await _import(client, admin_headers, kim=88031)
    template_id = resp.json()["test_template_id"]

    group_id = await create_group(client, teacher2_headers, name="Группа истории")

    teacher2_id = await get_user_id("teacher2")
    await client.put(
        f"/api/v1/users/{teacher2_id}/subjects",
        json={"subjects": ["history"]},
        headers=admin_headers,
    )

    assign = await client.post(
        "/api/v1/assignments/",
        json={"test_template_id": template_id, "group_id": group_id},
        headers=teacher2_headers,
    )
    assert assign.status_code == 403
    assert "предмет" in assign.json()["detail"].lower()


# --------------------------------------------------------------- предметы ученика


async def test_student_subjects_from_assignments(client, student_headers, enrolled_assignment):
    resp = await client.get("/api/v1/subjects", headers=student_headers)
    assert resp.status_code == 200, resp.text
    assert [s["code"] for s in resp.json()] == ["informatics"]


async def test_student_without_assignments_has_no_subjects(client, student_headers):
    resp = await client.get("/api/v1/subjects", headers=student_headers)
    assert resp.status_code == 200
    assert resp.json() == []


# --------------------------------------------------------------- доступ к правке задания


async def _variant_with_task(client, headers, subject="history", key="23", title="Вариант"):
    """Создаёт вариант и одно задание конструктором. Возвращает (variant_id, task_id)."""
    variant = await client.post(
        "/api/v1/tasks/variants",
        json={"subject": subject, "title": title},
        headers=headers,
    )
    assert variant.status_code == 201, variant.text
    variant_id = variant.json()["id"]

    if subject == "informatics":
        payload = {
            "exam_number": 1,
            "part": 1,
            "answer_type": "text",
            "text": "<p>Краткий ответ</p>",
            "key": key,
        }
    else:
        payload = {
            "exam_number": 1,
            "part": 1,
            "answer_type": "matching",
            "text": "<p>Соответствие</p>",
            "key": key,
            "answer_spec": {"rows": ["А", "Б"], "options": ["1", "2", "3"]},
        }

    task = await client.post(
        f"/api/v1/tasks/variants/{variant_id}/tasks",
        json=payload,
        headers=headers,
    )
    assert task.status_code == 201, task.text
    return variant_id, task.json()["id"]


async def test_teacher_cannot_edit_foreign_subject_task(client, admin_headers, teacher_headers):
    """Учитель без предмета задания не может править его по прямому id (изоляция)."""
    _, task_id = await _variant_with_task(client, admin_headers, subject="history")

    patch = await client.patch(
        f"/api/v1/tasks/{task_id}",
        json={"key": "31"},
        headers=teacher_headers,
    )
    assert patch.status_code == 403


async def test_teacher_cannot_edit_foreign_variant_task(
    client, teacher_headers, teacher2_headers
):
    """Учитель того же предмета не правит задание из чужого личного варианта."""
    _, task_id = await _variant_with_task(
        client, teacher2_headers, subject="informatics", title="Вариант teacher2"
    )

    patch = await client.patch(
        f"/api/v1/tasks/{task_id}",
        json={"key": "77"},
        headers=teacher_headers,
    )
    assert patch.status_code == 403


async def test_teacher_can_edit_own_task(client, teacher_headers):
    """Своё задание своего предмета править можно."""
    _, task_id = await _variant_with_task(
        client, teacher_headers, subject="informatics", title="Свой вариант"
    )

    patch = await client.patch(
        f"/api/v1/tasks/{task_id}",
        json={"key": "99"},
        headers=teacher_headers,
    )
    assert patch.status_code == 200, patch.text
    assert patch.json()["key"] == "99"


async def test_admin_can_edit_any_task(client, admin_headers, teacher_headers):
    """Администратор правит задание любого учителя."""
    _, task_id = await _variant_with_task(
        client, teacher_headers, subject="informatics", title="Вариант учителя"
    )

    patch = await client.patch(
        f"/api/v1/tasks/{task_id}",
        json={"key": "55"},
        headers=admin_headers,
    )
    assert patch.status_code == 200, patch.text
    assert patch.json()["key"] == "55"


async def test_patch_unknown_task_not_found(client, teacher_headers):
    import uuid as _uuid

    patch = await client.patch(
        f"/api/v1/tasks/{_uuid.uuid4()}",
        json={"key": "1"},
        headers=teacher_headers,
    )
    assert patch.status_code == 404


# --------------------------------------------------------------- профиль предмета


async def test_subject_profile_for_teacher_own(client, teacher_headers):
    resp = await client.get("/api/v1/subjects/informatics/profile", headers=teacher_headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["code"] == "informatics"
    assert body["name"] == "Информатика"
    assert body["max_primary_score"] == 29
    by_number = {t["exam_number"]: t for t in body["tasks"]}
    assert set(by_number) == set(range(1, 28))
    assert by_number[26]["max_score"] == 2
    assert by_number[1]["answer_types"] == ["text", "table"]
    assert "matching" in body["answer_types"]
    assert "positional" in body["strategies"]


async def test_subject_profile_forbidden_for_foreign_subject(client, teacher_headers):
    resp = await client.get("/api/v1/subjects/history/profile", headers=teacher_headers)
    assert resp.status_code == 403


async def test_subject_profile_admin_history(client, admin_headers):
    resp = await client.get("/api/v1/subjects/history/profile", headers=admin_headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    by_number = {t["exam_number"]: t for t in body["tasks"]}
    assert by_number[1]["answer_types"] == ["matching"]
    assert by_number[1]["max_score"] == 2
    assert by_number[4]["answer_types"] == ["matching", "gap_table"]
    assert body["part2_max"] == 23
    assert body["max_primary_score"] == 43


async def test_subject_profile_unknown_profile(client, admin_headers):
    resp = await client.get("/api/v1/subjects/chemistry/profile", headers=admin_headers)
    assert resp.status_code == 404


# ------------------------------------- составной FK предмета (ТЗ, раздел 4.2.2)


async def test_database_rejects_task_from_foreign_subject():
    """Предмет задания сверяется с предметом варианта уже в самой БД.

    API и так отдаёт 422, но ТЗ требует составной внешний ключ как второй
    уровень защиты — напрямую вставить чужеземное задание нельзя.
    """
    async with AsyncSessionLocal() as session:
        variant = VariantModel(
            title="Вариант информатики", subject="informatics", kind="exam", source="manual"
        )
        session.add(variant)
        await session.flush()

        foreign_task = Task(number=1, text="<p>История</p>", key="42", subject="history")
        session.add(foreign_task)
        await session.flush()

        # Предмет ссылки взят из варианта — поэтому валидны оба варианта FK
        # в зависимости от предмета задания. Ошибиться в чужую сторону нельзя.
        link = VariantTaskLink(
            test_template_id=variant.id,
            task_id=foreign_task.id,
            order=1,
            subject="informatics",
        )
        session.add(link)
        try:
            with pytest.raises(IntegrityError):
                await session.commit()
        finally:
            await session.rollback()


async def test_database_rejects_variant_subject_mismatch():
    """Составной FK на вариант: предмет ссылки должен совпадать с предметом варианта."""
    async with AsyncSessionLocal() as session:
        variant = VariantModel(
            title="Вариант истории", subject="history", kind="exam", source="manual"
        )
        session.add(variant)
        await session.flush()

        task = Task(number=1, text="<p>История</p>", key="42", subject="history")
        session.add(task)
        await session.flush()

        # Задание подходит по предмету, но связь помечена предметом информатики.
        link = VariantTaskLink(
            test_template_id=variant.id,
            task_id=task.id,
            order=1,
            subject="informatics",
        )
        session.add(link)
        try:
            with pytest.raises(IntegrityError):
                await session.commit()
        finally:
            await session.rollback()


async def test_database_accepts_matching_subject_link():
    """Корректная связь с совпадающим предметом сохраняется."""
    async with AsyncSessionLocal() as session:
        variant = VariantModel(
            title="Вариант истории", subject="history", kind="exam", source="manual"
        )
        session.add(variant)
        await session.flush()

        task = Task(number=1, text="<p>История</p>", key="42", subject="history")
        session.add(task)
        await session.flush()

        session.add(
            VariantTaskLink(
                test_template_id=variant.id,
                task_id=task.id,
                order=1,
                subject="history",
            )
        )
        await session.commit()
        link = (
            await session.execute(
                select(VariantTaskLink).where(
                    VariantTaskLink.test_template_id == variant.id
                )
            )
        ).scalar_one()
        assert link.subject == "history"
