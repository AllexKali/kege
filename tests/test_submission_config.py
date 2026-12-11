"""Наследование настроек сдачи: вариант → задание → снимок попытки."""

from datetime import datetime, timedelta
from types import SimpleNamespace
import uuid

from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.models.models import StudentAnswer, Task, TestTemplateTask as TemplateTask
from app.services.submission_config import (
    extends_manual_review,
    merge_submission_config,
    resolve_submission_config,
)


def _variant_config(**overrides) -> dict:
    config = {
        "review_policy": "manual",
        "comment": {"enabled": True, "required": False, "max_length": 1000, "prompt": "Вопрос"},
        "files": {
            "enabled": True,
            "required": False,
            "max_count": 2,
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
    config.update(overrides)
    return config


def test_task_inherits_variant_config_when_missing():
    resolved = resolve_submission_config(_variant_config(), None)
    assert resolved["files"]["enabled"] is True
    assert resolved["files"]["max_count"] == 2
    assert resolved["comment"]["enabled"] is True
    assert resolved["review_policy"] == "manual"


def test_task_overrides_only_explicit_section_keys():
    variant = _variant_config()
    task = {"files": {"enabled": False}}

    merged = merge_submission_config(variant, task)
    assert merged["files"]["enabled"] is False
    # Остальные поля секции и другие секции наследуются от варианта.
    assert merged["files"]["max_count"] == 2
    assert merged["comment"]["enabled"] is True

    resolved = resolve_submission_config(variant, task)
    assert resolved["files"]["enabled"] is False
    assert resolved["files"]["max_count"] == 2
    assert resolved["comment"]["enabled"] is True


def test_explicit_task_review_policy_wins():
    variant = _variant_config(review_policy="manual")
    task = {"review_policy": "auto", "files": {"enabled": False}}

    resolved = resolve_submission_config(variant, task)
    assert resolved["review_policy"] == "auto"


def test_review_policy_is_computed_from_inherited_channels():
    variant = {
        "files": {"enabled": True},
        # review_policy не задан явно
    }
    resolved = resolve_submission_config(variant, None)
    assert resolved["review_policy"] == "manual"

    task = {"files": {"enabled": False}, "code": {"enabled": False}}
    resolved = resolve_submission_config(variant, task)
    assert resolved["review_policy"] == "auto"


def test_extends_manual_review_is_determined_by_part():
    part1 = SimpleNamespace(part=1, answer_type="text", submission_config=None)
    # Часть 1 всегда проверяется автоматически: политика сдачи не блокирует балл.
    assert extends_manual_review(part1) is False
    assert extends_manual_review(part1, variant_config=_variant_config()) is False
    assert extends_manual_review(part1, {"review_policy": "manual"}) is False

    part2 = SimpleNamespace(part=2, answer_type="extended", submission_config=None)
    assert extends_manual_review(part2) is True
    # Часть 2 не может стать автоматической через конфиг сдачи.
    assert extends_manual_review(part2, {"review_policy": "auto"}) is True


# ---------------------------------------------------------------- API-сценарии


async def _start(client, headers, assignment_id):
    resp = await client.post(
        "/api/v1/attempts/start",
        json={"assignment_id": assignment_id},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _first_task_id(test_template_id):
    async with AsyncSessionLocal() as session:
        row = await session.execute(
            select(TemplateTask.task_id)
            .where(TemplateTask.test_template_id == test_template_id)
            .order_by(TemplateTask.order)
            .limit(1)
        )
        return row.scalar_one()


async def _set_variant_config(client, headers, template_id, config):
    resp = await client.patch(
        f"/api/v1/tasks/variants/{template_id}",
        json={"submission_config": config},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


async def test_variant_config_is_inherited_and_snapshotted(
    client, admin_headers, student_headers, enrolled_assignment
):
    """Задание наследует конфиг варианта, а снимок защищает текущую попытку."""
    template_id = enrolled_assignment["test_template_id"]
    assignment_id = enrolled_assignment["assignment_id"]
    task_id = str(await _first_task_id(template_id))

    saved = await _set_variant_config(
        client, admin_headers, template_id, _variant_config()
    )
    assert saved["submission_config"]["files"]["enabled"] is True

    started = await _start(client, student_headers, assignment_id)
    task = next(item for item in started["tasks"] if item["task_id"] == task_id)
    assert task["submission_config"]["files"]["enabled"] is True
    assert task["submission_config"]["review_policy"] == "manual"

    # Учитель меняет вариант уже во время прохождения. Снимок попытки не
    # должен поменяться: ученик продолжает по правилам старта.
    await _set_variant_config(
        client,
        admin_headers,
        template_id,
        {
            "review_policy": "auto",
            "comment": {"enabled": False},
            "files": {"enabled": False},
            "code": {"enabled": False},
        },
    )

    resumed = await _start(client, student_headers, assignment_id)
    task = next(item for item in resumed["tasks"] if item["task_id"] == task_id)
    assert task["submission_config"]["files"]["enabled"] is True
    assert task["submission_config"]["review_policy"] == "manual"


async def test_expired_attempt_part1_is_auto_graded_despite_manual_policy(
    client, admin_headers, teacher_headers, student_headers, enrolled_assignment
):
    """Часть 1 проверяется автоматически, даже если в конфиге включена ручная проверка."""
    from app.services.attempt_finalizer import finalize_expired_attempts

    template_id = enrolled_assignment["test_template_id"]
    assignment_id = enrolled_assignment["assignment_id"]
    task_uuid = await _first_task_id(template_id)
    task_id = str(task_uuid)

    await _set_variant_config(client, admin_headers, template_id, _variant_config())

    started = await _start(client, student_headers, assignment_id)
    attempt_id = uuid.UUID(started["attempt_id"])
    saved = await client.put(
        f"/api/v1/attempts/{attempt_id}/answers",
        json={"answers": [{"task_id": task_id, "user_answer": "42"}]},
        headers=student_headers,
    )
    assert saved.status_code == 200, saved.text

    deadline = datetime.utcnow() - timedelta(minutes=1)
    patched = await client.patch(
        f"/api/v1/assignments/{assignment_id}",
        json={"deadline": deadline.isoformat()},
        headers=teacher_headers,
    )
    assert patched.status_code == 200, patched.text

    async with AsyncSessionLocal() as session:
        finalized = await finalize_expired_attempts(
            session, assignment_ids=[assignment_id]
        )
    assert finalized == 1

    async with AsyncSessionLocal() as session:
        answer = (
            await session.execute(
                select(StudentAnswer).where(
                    StudentAnswer.attempt_id == attempt_id,
                    StudentAnswer.task_id == task_uuid,
                )
            )
        ).scalar_one()
        # Ключ первого задания — «42»: балл выставлен сразу, ожидания нет.
        assert answer.status == "correct"
        assert answer.points == 1.0


async def test_expired_attempt_part2_requires_review_even_with_auto_config(
    client, teacher_headers, student_headers, enrolled_assignment
):
    """Часть 2 всегда уходит на ручную проверку, независимо от конфига сдачи."""
    from app.services.attempt_finalizer import finalize_expired_attempts

    template_id = enrolled_assignment["test_template_id"]
    assignment_id = enrolled_assignment["assignment_id"]
    task_id = await _first_task_id(template_id)

    started = await _start(client, student_headers, assignment_id)
    attempt_id = uuid.UUID(started["attempt_id"])
    saved = await client.put(
        f"/api/v1/attempts/{attempt_id}/answers",
        json={"answers": [{"task_id": str(task_id), "user_answer": "42"}]},
        headers=student_headers,
    )
    assert saved.status_code == 200, saved.text

    # Снимок попытки собран с автоматической проверкой; часть задания меняем
    # после старта — финализатор обязан руководствоваться частью задания.
    async with AsyncSessionLocal() as session:
        task = (
            await session.execute(select(Task).where(Task.id == task_id))
        ).scalar_one()
        task.part = 2
        await session.commit()

    deadline = datetime.utcnow() - timedelta(minutes=1)
    patched = await client.patch(
        f"/api/v1/assignments/{assignment_id}",
        json={"deadline": deadline.isoformat()},
        headers=teacher_headers,
    )
    assert patched.status_code == 200, patched.text

    async with AsyncSessionLocal() as session:
        await finalize_expired_attempts(session, assignment_ids=[assignment_id])

    async with AsyncSessionLocal() as session:
        answer = (
            await session.execute(
                select(StudentAnswer).where(
                    StudentAnswer.attempt_id == attempt_id,
                    StudentAnswer.task_id == task_id,
                )
            )
        ).scalar_one()
        assert answer.status == "на_проверке"
        assert answer.points == 0.0

