"""Новый предмет подключается профилем без правок ядра (ТЗ, разделы 16, 17.11).

Профили предметов живут в коде и регистрируются в реестре ``app.subjects``.
Эти тесты заводят тестовый «пустой» профиль и убеждаются, что весь путь
конструктора (создание варианта, добавление задания, проверка полей) работает
по общим правилам, без ветвлений ``if subject == ...`` в ядре.
"""
import pytest
from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.models.models import Subject, User, UserSubject
from app.models.models import TestTemplateTask as VariantTaskLink
from app.subjects import _PROFILES, get_profile, register_profile
from app.subjects.base import SubjectProfile, TaskSpec

TEST_SUBJECT = "physics"

PHYSICS_PROFILE = SubjectProfile(
    code=TEST_SUBJECT,
    name="Физика (тестовый профиль)",
    part1_max=2,
    default_source="manual",
    manual_review=False,
    task_specs={
        1: TaskSpec(exam_number=1, part=1, max_score=2.0, answer_types=("text",)),
    },
)


@pytest.fixture
def physics_profile():
    """Регистрирует тестовый профиль на время теста и убирает его после."""
    register_profile(PHYSICS_PROFILE)
    yield PHYSICS_PROFILE
    _PROFILES.pop(TEST_SUBJECT, None)


async def _grant_subject(username: str, code: str) -> None:
    """Заводит предмет в справочнике и открывает его учителю."""
    async with AsyncSessionLocal() as session:
        user_id = (
            await session.execute(select(User.id).where(User.username == username))
        ).scalar_one()
        session.add(Subject(code=code, name="Физика", is_active=True))
        session.add(UserSubject(user_id=user_id, subject_code=code))
        await session.commit()


def test_new_profile_is_resolved_from_registry(physics_profile):
    """Профиль доступен через общий реестр — ядру не нужны правки под предмет."""
    assert get_profile(TEST_SUBJECT) is physics_profile
    # Проверка полей идёт общим кодом базового профиля.
    assert physics_profile.exam_task_count == 1
    assert physics_profile.validate_task(
        exam_number=1, part=1, max_score=2.0, answer_type="text"
    ) == []
    errors = physics_profile.validate_task(
        exam_number=1, part=1, answer_type="matching"
    )
    assert errors and "text" in errors[0]


async def test_new_subject_profile_works_end_to_end(
    client, teacher_headers, physics_profile
):
    """Конструктор создаёт вариант и задание нового предмета по общим правилам."""
    await _grant_subject("teacher", TEST_SUBJECT)

    created = await client.post(
        "/api/v1/tasks/variants",
        json={"subject": TEST_SUBJECT, "title": "Тестовый вариант"},
        headers=teacher_headers,
    )
    assert created.status_code == 201, created.text
    variant_id = created.json()["id"]
    assert created.json()["subject"] == TEST_SUBJECT

    added = await client.post(
        f"/api/v1/tasks/variants/{variant_id}/tasks",
        json={"exam_number": 1, "answer_type": "text", "text": "<p>?</p>", "key": "42"},
        headers=teacher_headers,
    )
    assert added.status_code == 201, added.text
    assert added.json()["max_score"] == 2.0

    # Ссылка записана с предметом профиля — составной FK держит изоляцию.
    async with AsyncSessionLocal() as session:
        link = (
            await session.execute(
                select(VariantTaskLink).where(
                    VariantTaskLink.test_template_id == variant_id
                )
            )
        ).scalar_one()
        assert link.subject == TEST_SUBJECT


async def test_new_profile_task_spec_mismatch_is_422(
    client, teacher_headers, physics_profile
):
    """Нарушение профиля нового предмета даёт понятную 422."""
    await _grant_subject("teacher", TEST_SUBJECT)

    created = await client.post(
        "/api/v1/tasks/variants",
        json={"subject": TEST_SUBJECT, "title": "Тестовый вариант"},
        headers=teacher_headers,
    )
    assert created.status_code == 201, created.text
    variant_id = created.json()["id"]

    # Номер задания 2 в профиле отсутствует (kind=exam).
    bad_number = await client.post(
        f"/api/v1/tasks/variants/{variant_id}/tasks",
        json={"exam_number": 2, "answer_type": "text", "text": "<p>?</p>", "key": "1"},
        headers=teacher_headers,
    )
    assert bad_number.status_code == 422

    # Недопустимый для номера 1 тип ответа.
    bad_type = await client.post(
        f"/api/v1/tasks/variants/{variant_id}/tasks",
        json={"exam_number": 1, "answer_type": "matching", "text": "<p>?</p>", "key": "1"},
        headers=teacher_headers,
    )
    assert bad_type.status_code == 422
