"""Тесты дополнительных каналов сдачи: файлы, код, комментарий."""

from io import BytesIO
import uuid

from app.core.database import AsyncSessionLocal
from app.models.models import Task, TestTemplateTask
from sqlalchemy import select, update


async def _start(client, headers, assignment_id):
    resp = await client.post(
        "/api/v1/attempts/start",
        json={"assignment_id": assignment_id},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _enable_submission(task_id):
    task_uuid = uuid.UUID(str(task_id))
    async with AsyncSessionLocal() as session:
        await session.execute(
            update(Task)
            .where(Task.id == task_uuid)
            .values(
                submission_config={
                    "review_policy": "manual",
                    "comment": {"enabled": True, "required": False, "max_length": 2000, "prompt": "Вопрос"},
                    "files": {
                        "enabled": True,
                        "required": False,
                        "max_count": 3,
                        "max_bytes": 1024 * 1024,
                        "allowed_types": ["image/png"],
                        "allowed_extensions": [".png"],
                    },
                    "code": {
                        "enabled": True,
                        "required": False,
                        "language": "python",
                        "starter_code": "",
                        "max_bytes": 10000,
                        "mode": "manual",
                    },
                }
            )
        )
        await session.commit()


async def _make_part2(task_id):
    """Переводит задание в Часть 2: ручная проверка обязательна."""
    async with AsyncSessionLocal() as session:
        await session.execute(
            update(Task).where(Task.id == uuid.UUID(str(task_id))).values(part=2)
        )
        await session.commit()


async def _first_task_id(test_template_id):
    async with AsyncSessionLocal() as session:
        row = await session.execute(
            select(TestTemplateTask.task_id)
            .where(TestTemplateTask.test_template_id == test_template_id)
            .order_by(TestTemplateTask.order)
            .limit(1)
        )
        return row.scalar_one()


async def test_upload_attachment_and_save_extras(client, student_headers, enrolled_assignment, tmp_path, monkeypatch):
    monkeypatch.setenv("MEDIA_ROOT", str(tmp_path))
    # settings is cached; patch attribute directly
    from app.core import config

    monkeypatch.setattr(config.settings, "MEDIA_ROOT", str(tmp_path))

    assignment_id = enrolled_assignment["assignment_id"]
    template_id = enrolled_assignment["test_template_id"]
    task_id = str(await _first_task_id(template_id))
    await _enable_submission(task_id)

    started = await _start(client, student_headers, assignment_id)
    attempt_id = started["attempt_id"]

    # Save comment + code draft
    resp = await client.put(
        f"/api/v1/attempts/{attempt_id}/answers",
        json={
            "answers": [
                {
                    "task_id": task_id,
                    "user_answer": "42",
                    "comment": "Не понял условие",
                    "code": "print(42)",
                    "code_language": "python",
                }
            ]
        },
        headers=student_headers,
    )
    assert resp.status_code == 200, resp.text

    # Upload attachment
    resp = await client.post(
        f"/api/v1/attempts/{attempt_id}/answers/{task_id}/attachments",
        files={"file": ("solution.png", BytesIO(b"\x89PNG\r\n\x1a\nfake"), "image/png")},
        headers=student_headers,
    )
    assert resp.status_code == 201, resp.text
    attachment = resp.json()
    assert attachment["filename"] == "solution.png"
    assert attachment["url"].startswith("/api/v1/media/")

    # Пока попытка не сдана, ученик получает разбор только после сдачи (403),
    # но start при возобновлении отдаёт сохранённые доп. поля и вложения.
    resumed = await _start(client, student_headers, assignment_id)
    assert resumed["resumed"] is True
    task = next(item for item in resumed["tasks"] if item["task_id"] == task_id)
    assert task["comment"] == "Не понял условие"
    assert task["code"] == "print(42)"
    assert task["code_language"] == "python"
    assert len(task["attachments"]) == 1
    assert task["submission_config"]["files"]["enabled"] is True

    # Разбор попытки после сдачи тоже показывает доп. поля и вложение.
    submit = await client.post(
        f"/api/v1/attempts/{attempt_id}/submit",
        json={"answers": [{"task_id": task_id, "user_answer": "42"}]},
        headers=student_headers,
    )
    assert submit.status_code == 200, submit.text

    detail_resp = await client.get(f"/api/v1/attempts/{attempt_id}", headers=student_headers)
    assert detail_resp.status_code == 200, detail_resp.text
    detail = detail_resp.json()
    task = next(item for item in detail["tasks"] if item["task_id"] == task_id)
    assert task["comment"] == "Не понял условие"
    assert task["code"] == "print(42)"
    assert task["code_language"] == "python"
    assert len(task["attachments"]) == 1
    assert task["submission_config"]["files"]["enabled"] is True

    # Media is readable by student
    media_id = attachment["media_id"]
    media_resp = await client.get(f"/api/v1/media/{media_id}", headers=student_headers)
    assert media_resp.status_code == 200
    assert media_resp.content.startswith(b"\x89PNG")


async def test_attachment_respects_config(client, student_headers, enrolled_assignment, tmp_path, monkeypatch):
    from app.core import config

    monkeypatch.setattr(config.settings, "MEDIA_ROOT", str(tmp_path))

    assignment_id = enrolled_assignment["assignment_id"]
    template_id = enrolled_assignment["test_template_id"]
    task_id = str(await _first_task_id(template_id))
    # files disabled by default

    started = await _start(client, student_headers, assignment_id)
    attempt_id = started["attempt_id"]

    resp = await client.post(
        f"/api/v1/attempts/{attempt_id}/answers/{task_id}/attachments",
        files={"file": ("solution.png", BytesIO(b"png"), "image/png")},
        headers=student_headers,
    )
    assert resp.status_code == 422

async def test_upload_after_submit_requires_resubmit(client, teacher_headers, student_headers, enrolled_assignment, tmp_path, monkeypatch):
    from app.core import config

    monkeypatch.setattr(config.settings, "MEDIA_ROOT", str(tmp_path))

    assignment_id = enrolled_assignment["assignment_id"]
    template_id = enrolled_assignment["test_template_id"]
    task_id = str(await _first_task_id(template_id))
    await _enable_submission(task_id)

    started = await _start(client, student_headers, assignment_id)
    attempt_id = started["attempt_id"]

    # Upload before submit is allowed
    resp = await client.post(
        f"/api/v1/attempts/{attempt_id}/answers/{task_id}/attachments",
        files={"file": ("a.png", BytesIO(b"\x89PNG\r\n\x1a\nfake"), "image/png")},
        headers=student_headers,
    )
    assert resp.status_code == 201, resp.text

    # Submit attempt
    submit = await client.post(
        f"/api/v1/attempts/{attempt_id}/submit",
        json={"answers": [{"task_id": task_id, "user_answer": "42"}]},
        headers=student_headers,
    )
    assert submit.status_code == 200, submit.text

    # Upload after submit is blocked when resubmit is not allowed
    resp = await client.post(
        f"/api/v1/attempts/{attempt_id}/answers/{task_id}/attachments",
        files={"file": ("b.png", BytesIO(b"\x89PNG\r\n\x1a\nfake"), "image/png")},
        headers=student_headers,
    )
    assert resp.status_code == 400


async def test_upload_after_submit_with_resubmit_marks_на_проверке(
    client, teacher_headers, student_headers, seeded_variant, tmp_path, monkeypatch
):
    from app.core import config

    monkeypatch.setattr(config.settings, "MEDIA_ROOT", str(tmp_path))

    # Create assignment that allows resubmitting manual-review answers.
    group_resp = await client.post("/api/v1/groups/", json={"name": "Resubmit group"}, headers=teacher_headers)
    assert group_resp.status_code == 201, group_resp.text
    group_id = group_resp.json()["id"]

    assignment_resp = await client.post(
        "/api/v1/assignments/",
        json={
            "test_template_id": seeded_variant["test_template_id"],
            "group_id": group_id,
            "allow_resubmit_part2": True,
        },
        headers=teacher_headers,
    )
    assert assignment_resp.status_code == 201, assignment_resp.text
    assignment_id = assignment_resp.json()["id"]

    groups = (await client.get("/api/v1/groups/", headers=teacher_headers)).json()
    code = next(g["invite_code"] for g in groups if g["id"] == group_id)
    join = await client.post("/api/v1/groups/join", json={"invite_code": code}, headers=student_headers)
    assert join.status_code == 200, join.text

    task_id = str(await _first_task_id(seeded_variant["test_template_id"]))
    await _enable_submission(task_id)
    await _make_part2(task_id)

    started = await _start(client, student_headers, assignment_id)
    attempt_id = started["attempt_id"]

    # Submit first.
    submit = await client.post(
        f"/api/v1/attempts/{attempt_id}/submit",
        json={"answers": [{"task_id": task_id, "user_answer": "42", "comment": "первый"}]},
        headers=student_headers,
    )
    assert submit.status_code == 200, submit.text

    # Upload after submit is allowed for manual-review task and reopens review.
    resp = await client.post(
        f"/api/v1/attempts/{attempt_id}/answers/{task_id}/attachments",
        files={"file": ("late.png", BytesIO(b"\x89PNG\r\n\x1a\nfake"), "image/png")},
        headers=student_headers,
    )
    assert resp.status_code == 201, resp.text

    detail = (await client.get(f"/api/v1/attempts/{attempt_id}", headers=student_headers)).json()
    task = next(item for item in detail["tasks"] if item["task_id"] == task_id)
    assert task["status"] == "на_проверке"
    assert len(task["attachments"]) == 1


async def test_review_queue_flags_for_code_and_attachments(
    client, teacher_headers, student_headers, enrolled_assignment, tmp_path, monkeypatch
):
    from app.core import config

    monkeypatch.setattr(config.settings, "MEDIA_ROOT", str(tmp_path))

    assignment_id = enrolled_assignment["assignment_id"]
    template_id = enrolled_assignment["test_template_id"]
    task_id = str(await _first_task_id(template_id))
    await _enable_submission(task_id)

    started = await _start(client, student_headers, assignment_id)
    attempt_id = started["attempt_id"]

    await client.put(
        f"/api/v1/attempts/{attempt_id}/answers",
        json={
            "answers": [
                {
                    "task_id": task_id,
                    "user_answer": "42",
                    "comment": "Есть вопрос",
                    "code": "print(1)",
                    "code_language": "python",
                }
            ]
        },
        headers=student_headers,
    )
    upload = await client.post(
        f"/api/v1/attempts/{attempt_id}/answers/{task_id}/attachments",
        files={"file": ("solution.png", BytesIO(b"\x89PNG\r\n\x1a\nfake"), "image/png")},
        headers=student_headers,
    )
    assert upload.status_code == 201, upload.text

    submit = await client.post(
        f"/api/v1/attempts/{attempt_id}/submit",
        json={"answers": [{"task_id": task_id, "user_answer": "42"}]},
        headers=student_headers,
    )
    assert submit.status_code == 200, submit.text

    queue = (await client.get("/api/v1/reviews/queue?only_pending=true", headers=teacher_headers)).json()
    item = next(entry for entry in queue["items"] if entry["attempt_id"] == attempt_id)
    assert item["has_attachments"] is True
    assert item["has_code"] is True
    assert item["has_comment"] is True

    only_code = (
        await client.get("/api/v1/reviews/queue?only_pending=true&has_code=true", headers=teacher_headers)
    ).json()
    assert any(entry["attempt_id"] == attempt_id for entry in only_code["items"])

    no_attachments = (
        await client.get(
            "/api/v1/reviews/queue?only_pending=true&has_attachments=false", headers=teacher_headers
        )
    ).json()
    assert not any(entry["attempt_id"] == attempt_id for entry in no_attachments["items"])


async def test_unfinished_part1_question_is_visible_filterable_and_archived(
    client, teacher_headers, student_headers, enrolled_assignment, tmp_path, monkeypatch
):
    """Вопрос виден до сдачи варианта; после комментария он уходит в архив."""
    from app.core import config

    monkeypatch.setattr(config.settings, "MEDIA_ROOT", str(tmp_path))

    assignment_id = enrolled_assignment["assignment_id"]
    template_id = enrolled_assignment["test_template_id"]
    task_id = str(await _first_task_id(template_id))
    await _enable_submission(task_id)
    async with AsyncSessionLocal() as session:
        await session.execute(
            update(Task)
            .where(Task.id == uuid.UUID(task_id))
            .values(solve_text="Авторское решение")
        )
        await session.commit()

    started = await _start(client, student_headers, assignment_id)
    attempt_id = started["attempt_id"]
    saved = await client.put(
        f"/api/v1/attempts/{attempt_id}/answers",
        json={
            "answers": [
                {
                    "task_id": task_id,
                    "user_answer": "42",
                    "comment": "Вопрос до сдачи",
                    "code": "print(42)",
                    "code_language": "python",
                }
            ]
        },
        headers=student_headers,
    )
    assert saved.status_code == 200, saved.text
    uploaded = await client.post(
        f"/api/v1/attempts/{attempt_id}/answers/{task_id}/attachments",
        files={"file": ("draft.png", BytesIO(b"\x89PNG\r\n\x1a\nfake"), "image/png")},
        headers=student_headers,
    )
    assert uploaded.status_code == 201, uploaded.text

    # Попытка ещё не завершена, но вопрос, код и файл уже доступны учителю.
    queue_resp = await client.get("/api/v1/reviews/queue", headers=teacher_headers)
    assert queue_resp.status_code == 200, queue_resp.text
    queue = queue_resp.json()
    item = next(entry for entry in queue["items"] if entry["attempt_id"] == attempt_id)
    assert item["submitted_at"] is None
    assert item["has_comment"] is True
    assert item["has_code"] is True
    assert item["has_attachments"] is True
    assert queue["total"] == len(queue["items"])

    # Серверные фильтры по ученику и варианту находят тот же черновик.
    filtered = await client.get(
        "/api/v1/reviews/queue",
        params={
            "student_id": item["student_id"],
            "test_template_id": template_id,
            "review_state": "active",
        },
        headers=teacher_headers,
    )
    assert filtered.status_code == 200, filtered.text
    assert any(entry["answer_id"] == item["answer_id"] for entry in filtered.json()["items"])
    other_student = await client.get(
        "/api/v1/reviews/queue",
        params={"student_id": str(uuid.uuid4())},
        headers=teacher_headers,
    )
    assert other_student.status_code == 200, other_student.text
    assert not any(
        entry["attempt_id"] == attempt_id for entry in other_student.json()["items"]
    )
    other_variant = await client.get(
        "/api/v1/reviews/queue",
        params={"test_template_id": template_id + 1000000},
        headers=teacher_headers,
    )
    assert other_variant.status_code == 200, other_variant.text
    assert not any(
        entry["attempt_id"] == attempt_id for entry in other_variant.json()["items"]
    )

    # На экране проверки есть краткий ответ, ключ и авторское решение.
    detail = await client.get(
        f"/api/v1/reviews/{item['answer_id']}", headers=teacher_headers
    )
    assert detail.status_code == 200, detail.text
    assert detail.json()["answer"]["user_answer"] == "42"
    assert detail.json()["task"]["key"] == "42"
    assert detail.json()["task"]["solve_text"] == "Авторское решение"

    completed = await client.post(
        f"/api/v1/reviews/{item['answer_id']}/complete",
        json={"comment": "Ответ на вопрос"},
        headers=teacher_headers,
    )
    assert completed.status_code == 200, completed.text

    # Активная очередь больше не содержит ни строку, ни «фантом» в счётчике;
    # завершённый комментарий доступен на вкладке архива.
    active = (
        await client.get("/api/v1/reviews/queue", headers=teacher_headers)
    ).json()
    assert not any(entry["attempt_id"] == attempt_id for entry in active["items"])
    assert active["total"] == len(active["items"])
    archive_resp = await client.get(
        "/api/v1/reviews/queue", params={"review_state": "done"}, headers=teacher_headers
    )
    assert archive_resp.status_code == 200, archive_resp.text
    archive = archive_resp.json()
    archived = next(entry for entry in archive["items"] if entry["attempt_id"] == attempt_id)
    assert archived["review_status"] == "done"
    # D10: проверенные ответы считаются отдельно от комментариев к Части 1.
    assert archive["reviewed_part2"] == 0
    assert archive["part1_comments"] == 1
    assert archive["total"] == len(archive["items"])
    all_items = (
        await client.get(
            "/api/v1/reviews/queue", params={"review_state": "all"}, headers=teacher_headers
        )
    ).json()
    assert any(entry["answer_id"] == item["answer_id"] for entry in all_items["items"])
    assert all_items["total"] == len(all_items["items"])


async def test_empty_part2_draft_is_not_shown_in_queue(
    client, teacher_headers, student_headers, enrolled_assignment
):
    """Пустой черновик нечего проверять: он не попадает в очередь и счётчики."""
    assignment_id = enrolled_assignment["assignment_id"]
    template_id = enrolled_assignment["test_template_id"]
    task_id = str(await _first_task_id(template_id))
    await _make_part2(task_id)

    started = await _start(client, student_headers, assignment_id)
    attempt_id = started["attempt_id"]

    # Ученик открыл задание, но оставил только пробелы и пустую структуру.
    saved = await client.put(
        f"/api/v1/attempts/{attempt_id}/answers",
        json={
            "answers": [
                {
                    "task_id": task_id,
                    "user_answer": "   ",
                    "payload": {"Обоснование": "  ", "Факты": []},
                }
            ]
        },
        headers=student_headers,
    )
    assert saved.status_code == 200, saved.text

    queue = (await client.get("/api/v1/reviews/queue", headers=teacher_headers)).json()
    assert not any(entry["attempt_id"] == attempt_id for entry in queue["items"])
    assert queue["total"] == 0
    assert queue["pending"] == 0

    # Появился содержательный ответ — задание снова видно учителю.
    saved = await client.put(
        f"/api/v1/attempts/{attempt_id}/answers",
        json={
            "answers": [
                {
                    "task_id": task_id,
                    "user_answer": "Обоснование",
                    "payload": {"Обоснование": "Потому что", "Факты": []},
                }
            ]
        },
        headers=student_headers,
    )
    assert saved.status_code == 200, saved.text

    queue = (await client.get("/api/v1/reviews/queue", headers=teacher_headers)).json()
    item = next(entry for entry in queue["items"] if entry["attempt_id"] == attempt_id)
    assert item["review_status"] == "none"
    assert queue["total"] == len(queue["items"]) == 1
    assert queue["pending"] == 1


async def test_part1_manual_policy_does_not_wait_and_review_cannot_change_score(
    client, teacher_headers, student_headers, enrolled_assignment
):
    """Часть 1 не ждёт учителя, а проверка меняет только комментарий."""
    assignment_id = enrolled_assignment["assignment_id"]
    template_id = enrolled_assignment["test_template_id"]
    task_id = str(await _first_task_id(template_id))
    await _enable_submission(task_id)  # review_policy = manual

    started = await _start(client, student_headers, assignment_id)
    attempt_id = started["attempt_id"]

    submit = await client.post(
        f"/api/v1/attempts/{attempt_id}/submit",
        json={
            "answers": [
                {
                    "task_id": task_id,
                    "user_answer": "42",
                    "comment": "Вопрос по условию",
                    "code": "print(42)",
                    "code_language": "python",
                }
            ]
        },
        headers=student_headers,
    )
    assert submit.status_code == 200, submit.text
    assert submit.json()["score"] == 1.0

    detail = (await client.get(f"/api/v1/attempts/{attempt_id}", headers=student_headers)).json()
    task = next(item for item in detail["tasks"] if item["task_id"] == task_id)
    assert task["status"] == "correct"
    assert task["points"] == 1.0
    assert detail["review_status"] is None

    queue = (
        await client.get("/api/v1/reviews/queue", headers=teacher_headers)
    ).json()
    item = next(entry for entry in queue["items"] if entry["attempt_id"] == attempt_id)
    assert item["part"] == 1
    # Часть 1 не считается ожидающей проверки.
    assert queue["pending"] == 0

    # Даже «неправильно» в экране проверки не меняет автобалл.
    complete = await client.post(
        f"/api/v1/reviews/{item['answer_id']}/complete",
        json={"comment": "Разберите условие", "answer_status": "incorrect"},
        headers=teacher_headers,
    )
    assert complete.status_code == 200, complete.text
    assert complete.json()["total_score"] == 1.0

    after = (await client.get(f"/api/v1/attempts/{attempt_id}", headers=student_headers)).json()
    task = next(entry for entry in after["tasks"] if entry["task_id"] == task_id)
    assert task["status"] == "correct"
    assert task["points"] == 1.0
    assert after["score"] == 1.0
    assert task["review"]["status"] == "done"

    # Снятие баллов в Части 1 запрещено — только комментарий.
    annotation = await client.post(
        f"/api/v1/reviews/{item['answer_id']}/annotations",
        json={"points_delta": 1, "reason": "ошибка", "comment": "нет"},
        headers=teacher_headers,
    )
    assert annotation.status_code == 422, annotation.text


async def test_detail_hides_unfinished_attempt_from_student_but_shows_to_teacher(
    client, teacher_headers, student_headers, enrolled_assignment, tmp_path, monkeypatch
):
    """Незавершённая попытка: ученику разбор закрыт, учитель видит доп. поля."""
    from app.core import config

    monkeypatch.setattr(config.settings, "MEDIA_ROOT", str(tmp_path))

    assignment_id = enrolled_assignment["assignment_id"]
    template_id = enrolled_assignment["test_template_id"]
    task_id = str(await _first_task_id(template_id))
    await _enable_submission(task_id)

    started = await _start(client, student_headers, assignment_id)
    attempt_id = started["attempt_id"]

    resp = await client.put(
        f"/api/v1/attempts/{attempt_id}/answers",
        json={
            "answers": [
                {
                    "task_id": task_id,
                    "user_answer": "42",
                    "comment": "черновик",
                    "code": "print(42)",
                    "code_language": "python",
                }
            ]
        },
        headers=student_headers,
    )
    assert resp.status_code == 200, resp.text

    upload = await client.post(
        f"/api/v1/attempts/{attempt_id}/answers/{task_id}/attachments",
        files={"file": ("draft.png", BytesIO(b"\x89PNG\r\n\x1a\nfake"), "image/png")},
        headers=student_headers,
    )
    assert upload.status_code == 201, upload.text

    resp = await client.get(f"/api/v1/attempts/{attempt_id}", headers=student_headers)
    assert resp.status_code == 200, resp.text
    student_task = next(item for item in resp.json()["tasks"] if item["task_id"] == task_id)
    assert student_task["comment"] == "черновик"
    assert student_task["code"] == "print(42)"
    assert len(student_task["attachments"]) == 1
    assert student_task["key"] is None
    assert student_task["reference_answer"] is None

    resp = await client.get(f"/api/v1/attempts/{attempt_id}", headers=teacher_headers)
    assert resp.status_code == 200, resp.text
    task = next(item for item in resp.json()["tasks"] if item["task_id"] == task_id)
    assert task["comment"] == "черновик"
    assert task["code"] == "print(42)"
    assert len(task["attachments"]) == 1
    # Часть 1 проверяется автоматически: «42» — верный ответ.
    assert task["status"] == "correct"


async def test_delete_attachment_removes_file(
    client, student_headers, enrolled_assignment, tmp_path, monkeypatch
):
    """Удаление вложения убирает и запись, и объект из хранилища."""
    from app.core import config

    monkeypatch.setattr(config.settings, "MEDIA_ROOT", str(tmp_path))

    assignment_id = enrolled_assignment["assignment_id"]
    template_id = enrolled_assignment["test_template_id"]
    task_id = str(await _first_task_id(template_id))
    await _enable_submission(task_id)

    started = await _start(client, student_headers, assignment_id)
    attempt_id = started["attempt_id"]

    upload = await client.post(
        f"/api/v1/attempts/{attempt_id}/answers/{task_id}/attachments",
        files={"file": ("solution.png", BytesIO(b"\x89PNG\r\n\x1a\nfake"), "image/png")},
        headers=student_headers,
    )
    assert upload.status_code == 201, upload.text
    attachment = upload.json()

    resp = await client.delete(
        f"/api/v1/attempts/{attempt_id}/answers/{task_id}/attachments/{attachment['id']}",
        headers=student_headers,
    )
    assert resp.status_code == 204, resp.text

    media_resp = await client.get(
        f"/api/v1/media/{attachment['media_id']}", headers=student_headers
    )
    assert media_resp.status_code == 404

    resumed = await _start(client, student_headers, assignment_id)
    task = next(item for item in resumed["tasks"] if item["task_id"] == task_id)
    assert task["attachments"] == []


async def test_clearing_code_clears_language(
    client, student_headers, enrolled_assignment
):
    """Явная очистка кода убирает и язык, даже если клиент прислал его снова."""
    assignment_id = enrolled_assignment["assignment_id"]
    template_id = enrolled_assignment["test_template_id"]
    task_id = str(await _first_task_id(template_id))
    await _enable_submission(task_id)

    started = await _start(client, student_headers, assignment_id)
    attempt_id = started["attempt_id"]

    resp = await client.put(
        f"/api/v1/attempts/{attempt_id}/answers",
        json={
            "answers": [
                {
                    "task_id": task_id,
                    "user_answer": "42",
                    "code": "print(42)",
                    "code_language": "python",
                }
            ]
        },
        headers=student_headers,
    )
    assert resp.status_code == 200, resp.text

    resp = await client.put(
        f"/api/v1/attempts/{attempt_id}/answers",
        json={
            "answers": [
                {
                    "task_id": task_id,
                    "user_answer": "42",
                    "code": "",
                    "code_language": "python",
                }
            ]
        },
        headers=student_headers,
    )
    assert resp.status_code == 200, resp.text

    resumed = await _start(client, student_headers, assignment_id)
    task = next(item for item in resumed["tasks"] if item["task_id"] == task_id)
    assert task["code"] is None
    assert task["code_language"] is None


async def test_attachment_only_answer_survives_submit(
    client, student_headers, enrolled_assignment, tmp_path, monkeypatch
):
    """Ответ без текста и кода, но с файлом, не должен удаляться при сдаче."""
    from app.core import config

    monkeypatch.setattr(config.settings, "MEDIA_ROOT", str(tmp_path))

    assignment_id = enrolled_assignment["assignment_id"]
    template_id = enrolled_assignment["test_template_id"]
    task_id = str(await _first_task_id(template_id))
    await _enable_submission(task_id)

    started = await _start(client, student_headers, assignment_id)
    attempt_id = started["attempt_id"]

    upload = await client.post(
        f"/api/v1/attempts/{attempt_id}/answers/{task_id}/attachments",
        files={"file": ("photo.png", BytesIO(b"\x89PNG\r\n\x1a\nfake"), "image/png")},
        headers=student_headers,
    )
    assert upload.status_code == 201, upload.text

    submit = await client.post(
        f"/api/v1/attempts/{attempt_id}/submit",
        json={"answers": [{"task_id": task_id, "user_answer": ""}]},
        headers=student_headers,
    )
    assert submit.status_code == 200, submit.text

    resp = await client.get(f"/api/v1/attempts/{attempt_id}", headers=student_headers)
    assert resp.status_code == 200, resp.text
    task = next(item for item in resp.json()["tasks"] if item["task_id"] == task_id)
    assert task["user_answer"] == ""
    assert len(task["attachments"]) == 1
    # Часть 1 проверяется автоматически, даже если ответ пустой: файл не
    # блокирует итог и не переводит задание в ожидание учителя.
    assert task["status"] == "incorrect"


async def test_other_student_cannot_access_attachment(
    client,
    student_headers,
    make_user,
    auth_headers,
    enrolled_assignment,
    tmp_path,
    monkeypatch,
):
    """Чужой ученик не может загрузить или скачать вложение ответа."""
    from app.core import config

    monkeypatch.setattr(config.settings, "MEDIA_ROOT", str(tmp_path))

    assignment_id = enrolled_assignment["assignment_id"]
    template_id = enrolled_assignment["test_template_id"]
    task_id = str(await _first_task_id(template_id))
    await _enable_submission(task_id)

    started = await _start(client, student_headers, assignment_id)
    attempt_id = started["attempt_id"]

    upload = await client.post(
        f"/api/v1/attempts/{attempt_id}/answers/{task_id}/attachments",
        files={"file": ("solution.png", BytesIO(b"\x89PNG\r\n\x1a\nfake"), "image/png")},
        headers=student_headers,
    )
    assert upload.status_code == 201, upload.text
    attachment = upload.json()

    username, password = await make_user("student2", "studentpass", "student")
    other_headers = await auth_headers(username, password)

    resp = await client.post(
        f"/api/v1/attempts/{attempt_id}/answers/{task_id}/attachments",
        files={"file": ("other.png", BytesIO(b"\x89PNG\r\n\x1a\nfake"), "image/png")},
        headers=other_headers,
    )
    assert resp.status_code == 403, resp.text

    resp = await client.get(
        f"/api/v1/media/{attachment['media_id']}", headers=other_headers
    )
    assert resp.status_code == 404, resp.text
