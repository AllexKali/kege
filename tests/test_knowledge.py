"""База знаний заданий (ТЗ, раздел 8): задания без привязки к варианту.

Проверяем создание/список/редактирование/удаление заданий по предмету, общее
условие (stimulus) как общий элемент, попадание задания, созданного в варианте,
в базу знаний, а также сборку варианта из выбранных заданий.
"""
import uuid

import pytest

from app.core.config import settings
from tests.conftest import get_user_id

EXTENDED_SPEC = {"fields": [{"label": "Аргумент", "type": "text", "max_length": 100}]}


@pytest.fixture
def media_root(tmp_path, monkeypatch):
    """Изолирует хранилище вложений во временном каталоге."""
    monkeypatch.setattr(settings, "MEDIA_ROOT", str(tmp_path))
    return tmp_path


async def _create_kb_task(client, headers, subject="informatics", exam_number=1, **extra):
    body = {
        "subject": subject,
        "exam_number": exam_number,
        "answer_type": "text",
        "key": "42",
        "text": "<p>Условие</p>",
    }
    body.update(extra)
    return await client.post("/api/v1/knowledge/tasks", json=body, headers=headers)


async def _create_variant(client, headers, subject="informatics", title="Вариант", **extra):
    body = {"subject": subject, "title": title}
    body.update(extra)
    return await client.post("/api/v1/tasks/variants", json=body, headers=headers)


async def _set_teacher_subjects(client, admin_headers, username, subjects):
    user_id = await get_user_id(username)
    resp = await client.put(
        f"/api/v1/users/{user_id}/subjects", json={"subjects": subjects}, headers=admin_headers
    )
    assert resp.status_code == 200, resp.text


async def test_create_task_standalone(client, admin_headers):
    resp = await _create_kb_task(client, admin_headers)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["task_id"] == body["id"]
    assert body["subject"] == "informatics"
    assert body["exam_number"] == 1
    assert body["number"] == 1
    assert body["uses_count"] == 0
    assert body["author_username"] == "admin"
    # Профильный максимум баллов подставлен автоматически.
    assert body["max_score"] == 1


async def test_create_task_requires_subject_access(client, admin_headers, teacher_headers):
    # По умолчанию учитель назначается только на информатику.
    resp = await _create_kb_task(
        client, admin_headers, subject="history", exam_number=1, answer_type="matching", key="23"
    )
    assert resp.status_code == 201, resp.text

    teacher_resp = await _create_kb_task(
        client, teacher_headers, subject="history", exam_number=1, answer_type="matching", key="23"
    )
    assert teacher_resp.status_code == 403


async def test_create_task_validates_answer_type(client, admin_headers):
    # Для информатики номер 1 — не текстовый ответ.
    resp = await _create_kb_task(client, admin_headers, exam_number=1, answer_type="matching")
    assert resp.status_code == 422, resp.text


async def test_create_extended_task(client, admin_headers):
    resp = await _create_kb_task(
        client,
        admin_headers,
        subject="history",
        exam_number=13,
        part=2,
        answer_type="extended",
        key="",
        answer_spec=EXTENDED_SPEC,
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["part"] == 2
    assert resp.json()["answer_type"] == "extended"


async def test_list_filters_by_subject(client, admin_headers):
    await _create_kb_task(client, admin_headers, subject="informatics", exam_number=1)
    await _create_kb_task(client, admin_headers, subject="history", exam_number=1)

    listed = await client.get(
        "/api/v1/knowledge/tasks?subject=informatics", headers=admin_headers
    )
    assert listed.status_code == 200, listed.text
    assert [task["subject"] for task in listed.json()] == ["informatics"]


async def test_list_restricted_to_teacher_subjects(client, admin_headers, teacher_headers):
    await _create_kb_task(client, admin_headers, subject="informatics", exam_number=1)
    await _create_kb_task(client, admin_headers, subject="history", exam_number=1)

    listed = await client.get("/api/v1/knowledge/tasks", headers=teacher_headers)
    assert listed.status_code == 200, listed.text
    assert [task["subject"] for task in listed.json()] == ["informatics"]


async def test_list_search(client, admin_headers):
    await _create_kb_task(client, admin_headers, exam_number=1, key="42", text="<p>яблоко</p>")
    await _create_kb_task(client, admin_headers, exam_number=2, key="77", text="<p>банан</p>")

    listed = await client.get(
        "/api/v1/knowledge/tasks?subject=informatics&search=яблоко", headers=admin_headers
    )
    assert listed.status_code == 200, listed.text
    assert [task["exam_number"] for task in listed.json()] == [1]


async def test_list_filters_drafts(client, admin_headers):
    """Фильтр is_draft отделяет черновики от опубликованных заданий."""
    published = await _create_kb_task(
        client, admin_headers, exam_number=1, key="42", text="<p>Опубликовано</p>"
    )
    draft = await _create_kb_task(
        client, admin_headers, exam_number=2, key="77", text="<p>Черновик</p>"
    )
    assert published.json()["is_published"] is True
    # Снимаем с публикации — так выглядит черновик ФИПИ, которого ещё нет в варианте.
    draft_off = await client.patch(
        f"/api/v1/knowledge/tasks/{draft.json()['task_id']}",
        json={"is_published": False},
        headers=admin_headers,
    )
    assert draft_off.status_code == 200, draft_off.text
    assert draft_off.json()["is_published"] is False

    drafts = await client.get(
        "/api/v1/knowledge/tasks?subject=informatics&is_draft=true", headers=admin_headers
    )
    assert drafts.status_code == 200, drafts.text
    assert [task["exam_number"] for task in drafts.json()] == [2]

    ready = await client.get(
        "/api/v1/knowledge/tasks?subject=informatics&is_draft=false", headers=admin_headers
    )
    assert ready.status_code == 200, ready.text
    assert [task["exam_number"] for task in ready.json()] == [1]


async def test_task_created_in_variant_lands_in_kb(client, admin_headers):
    variant_id = (await _create_variant(client, admin_headers)).json()["id"]
    added = await client.post(
        f"/api/v1/tasks/variants/{variant_id}/tasks",
        json={"exam_number": 2, "answer_type": "text", "key": "7", "text": "t"},
        headers=admin_headers,
    )
    assert added.status_code == 201, added.text

    listed = await client.get(
        "/api/v1/knowledge/tasks?subject=informatics", headers=admin_headers
    )
    assert listed.status_code == 200, listed.text
    task = next(t for t in listed.json() if t["exam_number"] == 2)
    assert task["uses_count"] == 1


async def test_add_kb_tasks_to_variant(client, admin_headers):
    task_id = (await _create_kb_task(client, admin_headers, exam_number=3)).json()["task_id"]
    variant_id = (await _create_variant(client, admin_headers)).json()["id"]

    resp = await client.post(
        f"/api/v1/knowledge/variants/{variant_id}/tasks/bulk",
        json={"task_ids": [task_id]},
        headers=admin_headers,
    )
    assert resp.status_code == 201, resp.text
    assert resp.json() == {"added": 1, "tasks_count": 1}

    detail = await client.get(f"/api/v1/tasks/variants/{variant_id}", headers=admin_headers)
    assert detail.json()["tasks_count"] == 1


async def test_create_variant_from_tasks_sorted(client, admin_headers):
    ids = []
    for number in (3, 1, 2):
        ids.append((await _create_kb_task(client, admin_headers, exam_number=number)).json()["task_id"])

    resp = await client.post(
        "/api/v1/knowledge/variants/from-tasks",
        json={"subject": "informatics", "title": "Сборка", "task_ids": ids},
        headers=admin_headers,
    )
    assert resp.status_code == 201, resp.text
    variant_id = resp.json()["id"]

    detail = await client.get(f"/api/v1/tasks/variants/{variant_id}", headers=admin_headers)
    numbers = [task["exam_number"] for task in detail.json()["tasks"]]
    assert numbers == [1, 2, 3]


async def test_from_tasks_rejects_other_subject(client, admin_headers):
    info_id = (await _create_kb_task(client, admin_headers, subject="informatics")).json()["task_id"]
    history_id = (
        await _create_kb_task(
            client,
            admin_headers,
            subject="history",
            exam_number=13,
            part=2,
            answer_type="extended",
            key="",
            answer_spec=EXTENDED_SPEC,
        )
    ).json()["task_id"]

    resp = await client.post(
        "/api/v1/knowledge/variants/from-tasks",
        json={"subject": "informatics", "title": "Сборка", "task_ids": [info_id, history_id]},
        headers=admin_headers,
    )
    assert resp.status_code == 422, resp.text


async def test_list_groups_by_stimulus(client, admin_headers):
    stimulus = await client.post(
        "/api/v1/stimuli",
        json={"subject": "informatics", "kind": "text", "title": "Общее", "content": "текст"},
        headers=admin_headers,
    )
    assert stimulus.status_code == 201, stimulus.text
    stimulus_id = stimulus.json()["id"]

    for number in (19, 20, 21):
        resp = await _create_kb_task(
            client, admin_headers, exam_number=number, stimulus_id=stimulus_id
        )
        assert resp.status_code == 201, resp.text

    listed = await client.get(
        f"/api/v1/knowledge/tasks?subject=informatics&stimulus_id={stimulus_id}",
        headers=admin_headers,
    )
    assert listed.status_code == 200, listed.text
    body = listed.json()
    assert {task["exam_number"] for task in body} == {19, 20, 21}
    assert all(task["stimulus"]["title"] == "Общее" for task in body)


async def test_update_kb_task_links_and_unlinks_group(client, admin_headers):
    """PATCH базы знаний: явный null убирает задание из группы, id — возвращает."""
    stimulus = await client.post(
        "/api/v1/stimuli",
        json={"subject": "informatics", "kind": "text", "numbers": "19–21", "content": "текст"},
        headers=admin_headers,
    )
    assert stimulus.status_code == 201, stimulus.text
    stimulus_id = stimulus.json()["id"]

    created = await _create_kb_task(
        client, admin_headers, exam_number=19, stimulus_id=stimulus_id
    )
    assert created.status_code == 201, created.text
    task_id = created.json()["task_id"]
    assert created.json()["stimulus"]["numbers"] == "19–21"

    # Отвязка: явный null.
    unlinked = await client.patch(
        f"/api/v1/knowledge/tasks/{task_id}",
        json={"stimulus_id": None},
        headers=admin_headers,
    )
    assert unlinked.status_code == 200, unlinked.text
    assert unlinked.json()["stimulus_id"] is None
    assert unlinked.json()["stimulus"] is None

    # Правка текста без поля stimulus_id привязку не восстанавливает.
    edited = await client.patch(
        f"/api/v1/knowledge/tasks/{task_id}",
        json={"text": "<p>Обновлено</p>"},
        headers=admin_headers,
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["text"] == "<p>Обновлено</p>"
    assert edited.json()["stimulus_id"] is None

    # Обратная привязка.
    relinked = await client.patch(
        f"/api/v1/knowledge/tasks/{task_id}",
        json={"stimulus_id": stimulus_id},
        headers=admin_headers,
    )
    assert relinked.status_code == 200, relinked.text
    assert relinked.json()["stimulus_id"] == stimulus_id


async def test_update_kb_task_forbidden_for_other_author(
    client, admin_headers, teacher_headers, teacher2_headers
):
    task_id = (await _create_kb_task(client, teacher_headers)).json()["task_id"]
    resp = await client.patch(
        f"/api/v1/knowledge/tasks/{task_id}",
        json={"stimulus_id": None},
        headers=teacher2_headers,
    )
    assert resp.status_code == 403, resp.text


async def test_get_and_delete_kb_task(client, admin_headers):
    task_id = (await _create_kb_task(client, admin_headers)).json()["task_id"]

    got = await client.get(f"/api/v1/knowledge/tasks/{task_id}", headers=admin_headers)
    assert got.status_code == 200, got.text
    assert got.json()["task_id"] == task_id

    deleted = await client.delete(f"/api/v1/knowledge/tasks/{task_id}", headers=admin_headers)
    assert deleted.status_code == 204, deleted.text

    gone = await client.get(f"/api/v1/knowledge/tasks/{task_id}", headers=admin_headers)
    assert gone.status_code == 404


async def test_delete_forbidden_for_other_author(client, admin_headers, teacher_headers, teacher2_headers):
    # teacher создаёт задание информатики; teacher2 тоже информатика, но не автор.
    task_id = (await _create_kb_task(client, teacher_headers)).json()["task_id"]

    resp = await client.delete(f"/api/v1/knowledge/tasks/{task_id}", headers=teacher2_headers)
    assert resp.status_code == 403, resp.text


async def test_list_filters_unassigned(client, admin_headers):
    task_id = (await _create_kb_task(client, admin_headers, exam_number=5)).json()["task_id"]
    variant_id = (await _create_variant(client, admin_headers)).json()["id"]
    await client.post(
        f"/api/v1/knowledge/variants/{variant_id}/tasks/bulk",
        json={"task_ids": [task_id]},
        headers=admin_headers,
    )
    await _create_kb_task(client, admin_headers, exam_number=6)

    unassigned = await client.get(
        "/api/v1/knowledge/tasks?subject=informatics&unassigned=true", headers=admin_headers
    )
    assert unassigned.status_code == 200, unassigned.text
    assert [task["exam_number"] for task in unassigned.json()] == [6]


async def test_patch_kb_task_via_tasks_endpoint(client, admin_headers):
    task_id = (await _create_kb_task(client, admin_headers)).json()["task_id"]
    resp = await client.patch(
        f"/api/v1/tasks/{task_id}",
        json={"text": "<p>Обновлено</p>", "key": "99"},
        headers=admin_headers,
    )
    assert resp.status_code == 200, resp.text

    got = await client.get(f"/api/v1/knowledge/tasks/{task_id}", headers=admin_headers)
    assert got.json()["key"] == "99"
    assert got.json()["text"] == "<p>Обновлено</p>"


async def test_unknown_task_404(client, admin_headers):
    resp = await client.get(f"/api/v1/knowledge/tasks/{uuid.uuid4()}", headers=admin_headers)
    assert resp.status_code == 404


# ------------------------------------------------ порядковые номера в базе знаний


async def test_task_kb_number_is_sequential_per_subject(client, admin_headers):
    """Порядковый номер задания растёт в пределах предмета и не зависит от других."""
    first = await _create_kb_task(client, admin_headers, subject="informatics", exam_number=1)
    second = await _create_kb_task(client, admin_headers, subject="informatics", exam_number=2)
    assert first.json()["kb_number"] == 1
    assert second.json()["kb_number"] == 2

    # Другой предмет — свой счётчик.
    history = await _create_kb_task(
        client, admin_headers, subject="history", exam_number=1,
        answer_type="matching", key="23",
    )
    assert history.status_code == 201, history.text
    assert history.json()["kb_number"] == 1


async def test_task_created_in_variant_gets_kb_number(client, admin_headers):
    variant = await _create_variant(client, admin_headers)
    variant_id = variant.json()["id"]
    resp = await client.post(
        f"/api/v1/tasks/variants/{variant_id}/tasks",
        json={"exam_number": 1, "answer_type": "text", "key": "1", "text": "<p>x</p>"},
        headers=admin_headers,
    )
    assert resp.status_code == 201, resp.text
    task_id = resp.json()["id"]

    got = await client.get(f"/api/v1/knowledge/tasks/{task_id}", headers=admin_headers)
    assert got.json()["kb_number"] is not None


async def test_search_by_kb_number(client, admin_headers):
    """Число в поиске находит задание по порядковому номеру в базе знаний."""
    created = await _create_kb_task(
        client, admin_headers, subject="informatics", exam_number=1, text="<p>условие</p>"
    )
    kb_number = created.json()["kb_number"]

    listed = await client.get(
        f"/api/v1/knowledge/tasks?subject=informatics&search={kb_number}",
        headers=admin_headers,
    )
    assert listed.status_code == 200, listed.text
    assert [task["task_id"] for task in listed.json()] == [created.json()["task_id"]]


async def test_group_kb_number_is_sequential_per_subject(client, admin_headers):
    """Порядковый номер группы растёт в пределах предмета."""
    first = await client.post(
        "/api/v1/stimuli",
        json={"subject": "informatics", "kind": "text", "content": "a"},
        headers=admin_headers,
    )
    second = await client.post(
        "/api/v1/stimuli",
        json={"subject": "informatics", "kind": "text", "content": "b"},
        headers=admin_headers,
    )
    assert first.json()["kb_number"] == 1
    assert second.json()["kb_number"] == 2

    history = await client.post(
        "/api/v1/stimuli",
        json={"subject": "history", "kind": "text", "content": "c"},
        headers=admin_headers,
    )
    assert history.json()["kb_number"] == 1


async def test_task_exposes_group_kb_number(client, admin_headers):
    """Задание в группе отдаёт порядковый номер группы в ссылке на условие."""
    stimulus = await client.post(
        "/api/v1/stimuli",
        json={"subject": "informatics", "kind": "text", "numbers": "19–21", "content": "т"},
        headers=admin_headers,
    )
    stimulus_id = stimulus.json()["id"]
    kb_number = stimulus.json()["kb_number"]

    created = await _create_kb_task(
        client, admin_headers, exam_number=19, stimulus_id=stimulus_id
    )
    assert created.json()["stimulus"]["kb_number"] == kb_number


# ------------------------------------------------- удаление группы и её заданий


async def _create_group_with_members(client, headers, numbers=(19, 20, 21), label="19–21"):
    stimulus = await client.post(
        "/api/v1/stimuli",
        json={"subject": "informatics", "kind": "text", "numbers": label, "content": "усл"},
        headers=headers,
    )
    assert stimulus.status_code == 201, stimulus.text
    stimulus_id = stimulus.json()["id"]
    task_ids = []
    for number in numbers:
        resp = await _create_kb_task(
            client, headers, exam_number=number, stimulus_id=stimulus_id
        )
        assert resp.status_code == 201, resp.text
        task_ids.append(resp.json()["task_id"])
    return stimulus_id, task_ids


async def test_delete_group_without_tasks_unlinks_members(client, admin_headers):
    """Обычное удаление группы: задания остаются, но теряют общее условие."""
    stimulus_id, task_ids = await _create_group_with_members(client, admin_headers)

    resp = await client.delete(f"/api/v1/stimuli/{stimulus_id}", headers=admin_headers)
    assert resp.status_code == 204, resp.text

    # Группа удалена, задания живы и отвязаны.
    assert (await client.get(f"/api/v1/stimuli/{stimulus_id}", headers=admin_headers)).status_code == 404
    for task_id in task_ids:
        got = await client.get(f"/api/v1/knowledge/tasks/{task_id}", headers=admin_headers)
        assert got.status_code == 200, got.text
        assert got.json()["stimulus_id"] is None


async def test_delete_group_with_tasks_removes_members(client, admin_headers):
    """Удаление группы вместе с заданиями: задания-номера тоже удаляются."""
    stimulus_id, task_ids = await _create_group_with_members(client, admin_headers)

    resp = await client.delete(
        f"/api/v1/stimuli/{stimulus_id}?with_tasks=true", headers=admin_headers
    )
    assert resp.status_code == 204, resp.text

    assert (await client.get(f"/api/v1/stimuli/{stimulus_id}", headers=admin_headers)).status_code == 404
    for task_id in task_ids:
        got = await client.get(f"/api/v1/knowledge/tasks/{task_id}", headers=admin_headers)
        assert got.status_code == 404, got.text


async def test_delete_group_with_tasks_rejects_other_author(
    client, admin_headers, teacher_headers
):
    """Чужую группу удалять нельзя (в том числе вместе с заданиями)."""
    stimulus_id, _ = await _create_group_with_members(client, admin_headers)
    resp = await client.delete(
        f"/api/v1/stimuli/{stimulus_id}?with_tasks=true", headers=teacher_headers
    )
    assert resp.status_code == 403


async def test_delete_group_with_tasks_keeps_foreign_members(
    client, admin_headers, teacher_headers
):
    """Удаляя свою группу, учитель не стирает чужие задания — они отвязываются."""
    # Админ создаёт свою группу с заданиями.
    stimulus_id, admin_task_ids = await _create_group_with_members(client, admin_headers)
    # Учитель добавляет своё задание в группу администратора невозможно, поэтому
    # проверяем обратный случай: у учителя своя группа, куда админ добавил задание.
    own_stimulus = await client.post(
        "/api/v1/stimuli",
        json={"subject": "informatics", "kind": "text", "numbers": "1–3", "content": "усл"},
        headers=teacher_headers,
    )
    assert own_stimulus.status_code == 201, own_stimulus.text
    own_stimulus_id = own_stimulus.json()["id"]

    own_task = await _create_kb_task(
        client, teacher_headers, exam_number=1, stimulus_id=own_stimulus_id
    )
    assert own_task.status_code == 201, own_task.text
    admin_member = await _create_kb_task(
        client, admin_headers, exam_number=2, stimulus_id=own_stimulus_id
    )
    assert admin_member.status_code == 201, admin_member.text

    resp = await client.delete(
        f"/api/v1/stimuli/{own_stimulus_id}?with_tasks=true", headers=teacher_headers
    )
    assert resp.status_code == 204, resp.text

    # Своё задание удалено.
    assert (
        await client.get(
            f"/api/v1/knowledge/tasks/{own_task.json()['task_id']}", headers=teacher_headers
        )
    ).status_code == 404
    # Чужое (админское) задание живо и лишь отвязано от группы.
    foreign = await client.get(
        f"/api/v1/knowledge/tasks/{admin_member.json()['task_id']}", headers=admin_headers
    )
    assert foreign.status_code == 200, foreign.text
    assert foreign.json()["stimulus_id"] is None
    # Чужие задания исходной группы админа тоже не тронуты.
    for task_id in admin_task_ids:
        assert (
            await client.get(f"/api/v1/knowledge/tasks/{task_id}", headers=admin_headers)
        ).status_code == 200


async def test_teacher_cannot_edit_foreign_task_in_own_variant(
    client, admin_headers, teacher_headers, teacher2_headers
):
    """Чужое задание в своём варианте править нельзя (закрытая лазейка)."""
    # Админ создаёт задание и складывает его в вариант учителя.
    foreign_task = await _create_kb_task(client, admin_headers, exam_number=1)
    assert foreign_task.status_code == 201, foreign_task.text
    task_id = foreign_task.json()["task_id"]

    variant = await _create_variant(client, teacher_headers)
    variant_id = variant.json()["id"]
    variant_owner = variant.json()["author_id"]
    assert variant_owner is not None

    added = await client.post(
        f"/api/v1/knowledge/variants/{variant_id}/tasks/bulk",
        json={"task_ids": [task_id]},
        headers=teacher_headers,
    )
    assert added.status_code == 201, added.text

    # Автор варианта не может править чужое задание даже внутри своего варианта.
    resp = await client.patch(
        f"/api/v1/tasks/{task_id}", json={"key": "999"}, headers=teacher_headers
    )
    assert resp.status_code == 403, resp.text
    # И удалить тоже.
    delete_resp = await client.delete(
        f"/api/v1/knowledge/tasks/{task_id}", headers=teacher_headers
    )
    assert delete_resp.status_code == 403, delete_resp.text
    # Автор задания и администратор по-прежнему могут.
    assert (
        await client.patch(f"/api/v1/tasks/{task_id}", json={"key": "999"}, headers=admin_headers)
    ).status_code == 200


async def test_teacher_cannot_attach_task_to_foreign_group(
    client, admin_headers, teacher_headers
):
    """Привязать своё задание к чужой группе нельзя (это правка состава группы)."""
    foreign_stimulus = await client.post(
        "/api/v1/stimuli",
        json={"subject": "informatics", "kind": "text", "content": "усл"},
        headers=admin_headers,
    )
    assert foreign_stimulus.status_code == 201, foreign_stimulus.text
    foreign_stimulus_id = foreign_stimulus.json()["id"]

    created = await _create_kb_task(
        client, teacher_headers, exam_number=1, stimulus_id=foreign_stimulus_id
    )
    assert created.status_code == 403, created.text

    # И для существующего своего задания — тоже 403.
    own = await _create_kb_task(client, teacher_headers, exam_number=2)
    assert own.status_code == 201, own.text
    patched = await client.patch(
        f"/api/v1/knowledge/tasks/{own.json()['task_id']}",
        json={"stimulus_id": foreign_stimulus_id},
        headers=teacher_headers,
    )
    assert patched.status_code == 403, patched.text

    # В свою группу — можно.
    own_stimulus = await client.post(
        "/api/v1/stimuli",
        json={"subject": "informatics", "kind": "text", "content": "своя"},
        headers=teacher_headers,
    )
    assert own_stimulus.status_code == 201, own_stimulus.text
    ok = await client.patch(
        f"/api/v1/knowledge/tasks/{own.json()['task_id']}",
        json={"stimulus_id": own_stimulus.json()["id"]},
        headers=teacher_headers,
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["stimulus_id"] == own_stimulus.json()["id"]


async def test_teacher_cannot_attach_new_task_in_variant_to_foreign_group(
    client, admin_headers, teacher_headers
):
    """Создавая задание в варианте, нельзя привязать его к чужой группе."""
    foreign_stimulus = await client.post(
        "/api/v1/stimuli",
        json={"subject": "informatics", "kind": "text", "content": "усл"},
        headers=admin_headers,
    )
    foreign_stimulus_id = foreign_stimulus.json()["id"]

    variant = await _create_variant(client, teacher_headers)
    variant_id = variant.json()["id"]
    resp = await client.post(
        f"/api/v1/tasks/variants/{variant_id}/tasks",
        json={
            "exam_number": 1,
            "answer_type": "text",
            "key": "1",
            "text": "t",
            "stimulus_id": foreign_stimulus_id,
        },
        headers=teacher_headers,
    )
    assert resp.status_code == 403, resp.text


async def test_task_response_exposes_group_author(client, admin_headers, teacher_headers):
    """Ссылка на группу в задании отдаёт автора — фронтенд скрывает чужую правку."""
    stimulus = await client.post(
        "/api/v1/stimuli",
        json={"subject": "informatics", "kind": "text", "content": "усл"},
        headers=admin_headers,
    )
    stimulus_id = stimulus.json()["id"]
    admin_id = stimulus.json()["author_id"]

    created = await _create_kb_task(client, admin_headers, exam_number=5, stimulus_id=stimulus_id)
    assert created.json()["stimulus"]["author_id"] == admin_id


async def test_variant_detail_exposes_task_author(client, admin_headers, teacher_headers):
    """Предпросмотр варианта отдаёт автора задания — фронтенд скрывает чужую правку."""
    own_task = await _create_kb_task(client, teacher_headers, exam_number=1)
    task_id = own_task.json()["task_id"]

    variant = await _create_variant(client, admin_headers)
    variant_id = variant.json()["id"]
    added = await client.post(
        f"/api/v1/knowledge/variants/{variant_id}/tasks/bulk",
        json={"task_ids": [task_id]},
        headers=admin_headers,
    )
    assert added.status_code == 201, added.text

    detail = await client.get(f"/api/v1/tasks/variants/{variant_id}", headers=admin_headers)
    assert detail.status_code == 200, detail.text
    preview = next(t for t in detail.json()["tasks"] if t["task_id"] == task_id)
    assert preview["author_id"] == own_task.json()["author_id"]


# ------------------------------------------------ задания без шаблона предмета


async def test_free_response_task_custom_scoring_and_answer_type(client, admin_headers):
    """Задание без шаблона принимает любой тип ответа и свои правила проверки."""
    created = await _create_kb_task(
        client,
        admin_headers,
        exam_number=None,
        is_free_response=True,
        answer_type="short_text",
        key="Неман; Немана",
        scoring_config={"strategy": "exact", "mode": "strict"},
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["is_free_response"] is True
    assert body["exam_number"] is None
    assert body["scoring_config"] == {"strategy": "exact", "mode": "strict"}
    assert body["files"] == []

    patched = await client.patch(
        f"/api/v1/knowledge/tasks/{body['task_id']}",
        json={
            "answer_type": "multi_select",
            "answer_spec": {"options": ["1", "2", "3"]},
            "key": "13",
            "scoring_config": {"strategy": "set", "partial_score": 0.5},
        },
        headers=admin_headers,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["answer_type"] == "multi_select"
    assert patched.json()["scoring_config"] == {"strategy": "set", "partial_score": 0.5}


async def test_free_response_task_requires_valid_custom_rules(client, admin_headers):
    """Неизвестная стратегия проверки отклоняется до сохранения."""
    resp = await _create_kb_task(
        client,
        admin_headers,
        exam_number=None,
        is_free_response=True,
        answer_type="text",
        key="42",
        scoring_config={"strategy": "unknown"},
    )
    assert resp.status_code == 422, resp.text


async def test_task_attachment_upload_download_and_delete(
    client, admin_headers, media_root
):
    """Загруженный файл прикрепляется к заданию, виден в ответе и скачивается."""
    created = await _create_kb_task(
        client, admin_headers, exam_number=None, is_free_response=True
    )
    task_id = created.json()["task_id"]
    payload = b"%PDF-1.4\nattachment"

    uploaded = await client.post(
        f"/api/v1/tasks/{task_id}/files",
        files={"file": ("solution.pdf", payload, "application/pdf")},
        headers=admin_headers,
    )
    assert uploaded.status_code == 201, uploaded.text
    file_id = uploaded.json()["id"]
    assert uploaded.json()["name"] == "solution.pdf"
    assert uploaded.json()["media_asset_id"] is not None

    got = await client.get(f"/api/v1/knowledge/tasks/{task_id}", headers=admin_headers)
    assert got.status_code == 200, got.text
    assert [item["id"] for item in got.json()["files"]] == [file_id]

    downloaded = await client.get(f"/api/v1/files/{file_id}")
    assert downloaded.status_code == 200, downloaded.text
    assert downloaded.content == payload
    assert downloaded.headers["x-content-type-options"] == "nosniff"

    deleted = await client.delete(
        f"/api/v1/tasks/{task_id}/files/{file_id}", headers=admin_headers
    )
    assert deleted.status_code == 204, deleted.text
    assert list(media_root.iterdir()) == []

    gone = await client.get(f"/api/v1/files/{file_id}")
    assert gone.status_code == 404


async def test_task_attachment_forbidden_for_other_author(
    client, admin_headers, teacher_headers, teacher2_headers, media_root
):
    """Прикреплять файлы к чужому заданию нельзя."""
    created = await _create_kb_task(client, teacher_headers, exam_number=1)
    task_id = created.json()["task_id"]
    resp = await client.post(
        f"/api/v1/tasks/{task_id}/files",
        files={"file": ("solution.pdf", b"%PDF", "application/pdf")},
        headers=teacher2_headers,
    )
    assert resp.status_code == 403, resp.text


async def test_delete_task_removes_attachment_file(client, admin_headers, media_root):
    """Удаление задания убирает и загруженный файл с диска."""
    created = await _create_kb_task(
        client, admin_headers, exam_number=None, is_free_response=True
    )
    task_id = created.json()["task_id"]
    uploaded = await client.post(
        f"/api/v1/tasks/{task_id}/files",
        files={"file": ("solution.pdf", b"%PDF", "application/pdf")},
        headers=admin_headers,
    )
    assert uploaded.status_code == 201, uploaded.text
    assert len(list(media_root.iterdir())) == 1

    deleted = await client.delete(
        f"/api/v1/knowledge/tasks/{task_id}", headers=admin_headers
    )
    assert deleted.status_code == 204, deleted.text
    assert list(media_root.iterdir()) == []



