"""Импорт заданий ФИПИ: дедупликация, черновики и публикация варианта."""
import uuid

import pytest
from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.models.models import Task, TestTemplateTask
from app.services.fipi_importer import import_fipi_selection

from tests.conftest import create_group, get_user_id


FIPI_TASKS = [
    {
        "guid": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        "kind": "task",
        "number": "F1",
        "kim_position": None,
        "answer_type": "Выбор ответов из предложенных вариантов",
        "answer_kind": "multiple",
        "kes": ["3.8"],
        "statement_html": "<p>Выберите верные суждения.</p>",
        "statement_text": "Выберите верные суждения.",
        "options": [
            {"n": 1, "text": "Первое суждение"},
            {"n": 2, "text": "Второе суждение"},
            {"n": 3, "text": "Третье суждение"},
        ],
        "items": [],
        "gaps": [],
        "images": [],
        "stimulus": None,
    },
    {
        "guid": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
        "kind": "task",
        "number": "F2",
        "kim_position": None,
        "answer_type": "Развернутый ответ",
        "answer_kind": "extended",
        "kes": ["3.9"],
        "statement_html": "<p>Объясните смысл понятия.</p>",
        "statement_text": "Объясните смысл понятия.",
        "options": [],
        "items": [],
        "gaps": [],
        "images": [],
        "stimulus": {
            "kind": "stimulus",
            "text": "Общий текст ФИПИ.",
            "html": "<p>Общий текст ФИПИ.</p>",
            "files_location": "",
            "hint": "Прочитайте текст.",
        },
    },
]


async def _variant_tasks(template_id: int) -> list[Task]:
    async with AsyncSessionLocal() as session:
        return list(
            (
                await session.execute(
                    select(Task)
                    .join(TestTemplateTask, TestTemplateTask.task_id == Task.id)
                    .where(TestTemplateTask.test_template_id == template_id)
                    .order_by(TestTemplateTask.order)
                )
            )
            .scalars()
            .all()
        )


async def _grant_subjects(client, admin_headers, username: str, codes: list[str]) -> None:
    user_id = await get_user_id(username)
    resp = await client.put(
        f"/api/v1/users/{user_id}/subjects",
        json={"subjects": codes},
        headers=admin_headers,
    )
    assert resp.status_code == 200, resp.text


@pytest.mark.asyncio
async def test_fipi_import_is_idempotent():
    """Повторный импорт не создаёт дублей и переиспользует задания из базы."""
    async with AsyncSessionLocal() as session:
        first = await import_fipi_selection(
            session,
            subject="social_studies",
            tasks=FIPI_TASKS,
            title="ФИПИ · тест",
            theme="3.8",
        )
    assert first.imported == 2
    assert first.reused == 0
    assert first.tasks_total == 2
    assert first.drafts == 1  # задание с выбором ответа без ключа
    assert first.is_published is False

    async with AsyncSessionLocal() as session:
        second = await import_fipi_selection(
            session,
            subject="social_studies",
            tasks=FIPI_TASKS,
            title="ФИПИ · тест",
            theme="3.8",
        )
    assert second.test_template_id == first.test_template_id
    assert second.imported == 0
    assert second.reused == 2
    assert second.already_in_variant == 2
    assert second.tasks_total == 2

    tasks = await _variant_tasks(first.test_template_id)
    assert len(tasks) == 2
    assert {task.external_guid for task in tasks} == {
        "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    }
    assert all(task.key == "" for task in tasks)
    # Развёрнутый ответ не требует ключа, задание с выбором — черновик.
    by_guid = {task.external_guid: task for task in tasks}
    assert by_guid["aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"].is_published is False
    assert by_guid["bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"].is_published is True


@pytest.mark.asyncio
async def test_fipi_import_can_be_published_and_assigned(
    client, admin_headers
):
    """Черновик нельзя назначить, пока ответы не заполнены и вариант не опубликован."""
    resp = await client.post(
        "/api/v1/tasks/variants/import-fipi",
        json={
            "subject": "social_studies",
            "title": "ФИПИ · публикация",
            "theme": "3.8",
            "tasks": FIPI_TASKS,
        },
        headers=admin_headers,
    )
    assert resp.status_code == 201, resp.text
    imported = resp.json()
    assert imported["imported"] == 2
    assert imported["drafts"] == 1
    assert imported["is_published"] is False

    variant_id = imported["test_template_id"]
    group_id = await create_group(client, admin_headers)

    # Черновик назначать нельзя.
    assignment = await client.post(
        "/api/v1/assignments/",
        json={"test_template_id": variant_id, "group_id": group_id},
        headers=admin_headers,
    )
    assert assignment.status_code == 409, assignment.text

    detail = await client.get(f"/api/v1/tasks/variants/{variant_id}", headers=admin_headers)
    assert detail.status_code == 200, detail.text
    tasks = detail.json()["tasks"]
    assert detail.json()["is_published"] is False
    assert any(not task["is_published"] for task in tasks)

    # Публикация без ответов запрещена.
    publish = await client.post(
        f"/api/v1/tasks/variants/{variant_id}/publish", headers=admin_headers
    )
    assert publish.status_code == 422, publish.text

    # Заполняем ключ у задания с автопроверкой: оно публикуется автоматически.
    draft_task = next(task for task in tasks if not task["is_published"])
    patched = await client.patch(
        f"/api/v1/tasks/{draft_task['task_id']}",
        json={"key": "12"},
        headers=admin_headers,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["is_published"] is True

    publish = await client.post(
        f"/api/v1/tasks/variants/{variant_id}/publish", headers=admin_headers
    )
    assert publish.status_code == 200, publish.text
    assert publish.json()["is_published"] is True

    assignment = await client.post(
        "/api/v1/assignments/",
        json={"test_template_id": variant_id, "group_id": group_id},
        headers=admin_headers,
    )
    assert assignment.status_code == 201, assignment.text


@pytest.mark.asyncio
async def test_fipi_reimport_reuses_knowledge_base_task(client, admin_headers):
    """Задание, уже импортированное в базу знаний, не дублируется."""
    first = await client.post(
        "/api/v1/tasks/variants/import-fipi",
        json={
            "subject": "social_studies",
            "title": "ФИПИ · база",
            "tasks": FIPI_TASKS,
        },
        headers=admin_headers,
    )
    assert first.status_code == 201, first.text

    second = await client.post(
        "/api/v1/tasks/variants/import-fipi",
        json={
            "subject": "social_studies",
            "title": "ФИПИ · база",
            "tasks": FIPI_TASKS,
        },
        headers=admin_headers,
    )
    assert second.status_code == 201, second.text
    body = second.json()
    assert body["test_template_id"] == first.json()["test_template_id"]
    assert body["imported"] == 0
    assert body["reused"] == 2
    assert body["already_in_variant"] == 2
    assert body["tasks_total"] == 2


@pytest.mark.asyncio
async def test_fipi_variant_is_scoped_by_author(
    client, admin_headers, teacher_headers, teacher2_headers
):
    """Одинаковая подборка разных учителей — разные черновики, задания общие."""
    await _grant_subjects(client, admin_headers, "teacher", ["social_studies"])
    await _grant_subjects(client, admin_headers, "teacher2", ["social_studies"])

    payload = {
        "subject": "social_studies",
        "title": "ФИПИ · общая тема",
        "tasks": FIPI_TASKS,
    }
    first = await client.post(
        "/api/v1/tasks/variants/import-fipi", json=payload, headers=teacher_headers
    )
    assert first.status_code == 201, first.text
    second = await client.post(
        "/api/v1/tasks/variants/import-fipi", json=payload, headers=teacher2_headers
    )
    assert second.status_code == 201, second.text

    # Варианты не пересекаются, но задания переиспользованы из базы знаний.
    assert first.json()["test_template_id"] != second.json()["test_template_id"]
    assert second.json()["imported"] == 0
    assert second.json()["reused"] == 2
    assert second.json()["tasks_total"] == 2

    # Чужой черновик нельзя опубликовать.
    publish = await client.post(
        f"/api/v1/tasks/variants/{first.json()['test_template_id']}/publish",
        headers=teacher2_headers,
    )
    assert publish.status_code == 403, publish.text


@pytest.mark.asyncio
async def test_fipi_task_editable_by_subject_teacher_only(
    client, admin_headers, teacher2_headers
):
    """Задание ФИПИ правит любой учитель предмета, но не учитель другого предмета."""
    imported = await client.post(
        "/api/v1/tasks/variants/import-fipi",
        json={
            "subject": "social_studies",
            "title": "ФИПИ · доступ",
            "tasks": FIPI_TASKS,
        },
        headers=admin_headers,
    )
    assert imported.status_code == 201, imported.text
    variant_id = imported.json()["test_template_id"]
    detail = await client.get(
        f"/api/v1/tasks/variants/{variant_id}", headers=admin_headers
    )
    draft_task = next(
        task for task in detail.json()["tasks"] if not task["is_published"]
    )

    # teacher2 по умолчанию видит только информатику.
    denied = await client.patch(
        f"/api/v1/tasks/{draft_task['task_id']}",
        json={"key": "12"},
        headers=teacher2_headers,
    )
    assert denied.status_code == 403, denied.text

    await _grant_subjects(client, admin_headers, "teacher2", ["social_studies"])
    allowed = await client.patch(
        f"/api/v1/tasks/{draft_task['task_id']}",
        json={"key": "12"},
        headers=teacher2_headers,
    )
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["is_published"] is True

    # Удаление общего задания ФИПИ остаётся за автором/администратором.
    deleted = await client.delete(
        f"/api/v1/knowledge/tasks/{draft_task['task_id']}",
        headers=teacher2_headers,
    )
    assert deleted.status_code == 403, deleted.text


@pytest.mark.asyncio
async def test_non_fipi_task_stays_author_only(
    client, admin_headers, teacher_headers
):
    """Обычное задание базы знаний по-прежнему правит только автор/админ."""
    created = await client.post(
        "/api/v1/knowledge/tasks",
        json={
            "subject": "informatics",
            "exam_number": 1,
            "answer_type": "text",
            "key": "42",
            "text": "<p>Авторское задание</p>",
        },
        headers=admin_headers,
    )
    assert created.status_code == 201, created.text

    patched = await client.patch(
        f"/api/v1/tasks/{created.json()['task_id']}",
        json={"key": "43"},
        headers=teacher_headers,
    )
    assert patched.status_code == 403, patched.text
