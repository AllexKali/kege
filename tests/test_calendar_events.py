"""Типы событий и домашние задания в календаре-планнере."""
from tests.conftest import create_assignment, create_group


async def _create_recurring_lesson(client, headers, group_id, count=2) -> int:
    """Создаёт серию из двух занятий и возвращает id события."""
    created = await client.post(
        "/api/v1/calendar/events",
        json={
            "title": "Занятие",
            "event_type": "Занятие",
            "starts_at": "2026-11-10T10:00:00",
            "ends_at": "2026-11-10T11:00:00",
            "group_id": group_id,
            "color": "blue",
            "recurrence_interval": 1,
            "recurrence_unit": "week",
            "recurrence_count": count,
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    return created.json()["event_id"]


async def test_custom_event_type_round_trip(client, teacher_headers):
    group_id = await create_group(client, teacher_headers, name="Календарь: свои события")

    created = await client.post(
        "/api/v1/calendar/events",
        json={
            "title": "Консультация перед пробником",
            "event_type": "  Консультация  ",
            "starts_at": "2026-11-20T15:00:00",
            "ends_at": "2026-11-20T16:00:00",
            "group_id": group_id,
            "color": "rose",
        },
        headers=teacher_headers,
    )
    assert created.status_code == 201, created.text
    event = created.json()
    assert event["event_type"] == "Консультация"
    assert event["kind"] == "lesson"

    listed = await client.get(
        "/api/v1/calendar",
        params={
            "start": "2026-11-01T00:00:00",
            "end": "2026-12-01T00:00:00",
        },
        headers=teacher_headers,
    )
    assert listed.status_code == 200, listed.text
    items = [item for item in listed.json() if item["event_id"] == event["event_id"]]
    assert len(items) == 1
    assert items[0]["event_type"] == "Консультация"

    updated = await client.patch(
        f"/api/v1/calendar/events/{event['event_id']}",
        json={"event_type": "Олимпиада"},
        headers=teacher_headers,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["event_type"] == "Олимпиада"


async def test_event_type_can_be_overridden_for_one_occurrence(client, teacher_headers):
    group_id = await create_group(client, teacher_headers, name="Календарь: повторения")

    created = await client.post(
        "/api/v1/calendar/events",
        json={
            "title": "Занятие",
            "event_type": "Занятие",
            "starts_at": "2026-11-10T10:00:00",
            "ends_at": "2026-11-10T11:00:00",
            "group_id": group_id,
            "color": "blue",
            "recurrence_interval": 1,
            "recurrence_unit": "week",
            "recurrence_count": 2,
        },
        headers=teacher_headers,
    )
    assert created.status_code == 201, created.text
    event_id = created.json()["event_id"]

    updated = await client.patch(
        f"/api/v1/calendar/events/{event_id}",
        params={
            "scope": "occurrence",
            "occurrence_start": "2026-11-17T10:00:00",
        },
        json={
            "title": "Консультация",
            "event_type": "Консультация",
            "starts_at": "2026-11-17T10:00:00",
            "ends_at": "2026-11-17T11:00:00",
            "color": "rose",
        },
        headers=teacher_headers,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["event_type"] == "Консультация"

    # Обновление времени одного события не должно сбрасывать его тип.
    updated_again = await client.patch(
        f"/api/v1/calendar/events/{event_id}",
        params={
            "scope": "occurrence",
            "occurrence_start": "2026-11-17T10:00:00",
        },
        json={
            "title": "Консультация",
            "starts_at": "2026-11-17T12:00:00",
            "ends_at": "2026-11-17T13:00:00",
            "color": "rose",
        },
        headers=teacher_headers,
    )
    assert updated_again.status_code == 200, updated_again.text
    assert updated_again.json()["event_type"] == "Консультация"

    listed = await client.get(
        "/api/v1/calendar",
        params={
            "start": "2026-11-01T00:00:00",
            "end": "2026-12-01T00:00:00",
        },
        headers=teacher_headers,
    )
    assert listed.status_code == 200, listed.text
    items = [item for item in listed.json() if item["event_id"] == event_id]
    by_start = {item["occurrence_start"]: item for item in items}
    assert by_start["2026-11-10T10:00:00"]["event_type"] == "Занятие"
    assert by_start["2026-11-17T10:00:00"]["event_type"] == "Консультация"


async def test_homework_is_scoped_to_occurrence(
    client, teacher_headers, seeded_variant
):
    group_id = await create_group(client, teacher_headers, name="Календарь: ДЗ")
    event_id = await _create_recurring_lesson(client, teacher_headers, group_id)
    assignment_id = await create_assignment(
        client, teacher_headers, seeded_variant["test_template_id"], group_id
    )
    first_start = "2026-11-10T10:00:00"
    second_start = "2026-11-17T10:00:00"

    first = await client.post(
        f"/api/v1/calendar/events/{event_id}/homework",
        json={
            "occurrence_start": first_start,
            "assignment_id": assignment_id,
            "comment": "Решить до пятницы",
        },
        headers=teacher_headers,
    )
    assert first.status_code == 201, first.text
    first_item = first.json()
    assert first_item["assignment_id"] == assignment_id
    assert first_item["assignment_title"]
    assert first_item["variant_id"] is None

    # У одного вхождения может быть несколько ДЗ.
    extra = await client.post(
        f"/api/v1/calendar/events/{event_id}/homework",
        json={"occurrence_start": first_start, "title": "Повторить теорию"},
        headers=teacher_headers,
    )
    assert extra.status_code == 201, extra.text
    extra_item = extra.json()
    assert extra_item["assignment_id"] is None
    assert extra_item["title"] == "Повторить теорию"

    second = await client.post(
        f"/api/v1/calendar/events/{event_id}/homework",
        json={
            "occurrence_start": second_start,
            "variant_id": seeded_variant["test_template_id"],
            "title": "Разобрать ошибки",
        },
        headers=teacher_headers,
    )
    assert second.status_code == 201, second.text
    second_item = second.json()
    assert second_item["variant_id"] == seeded_variant["test_template_id"]
    assert second_item["variant_title"]
    assert second_item["title"] == "Разобрать ошибки"

    listed = await client.get(
        "/api/v1/calendar",
        params={"start": "2026-11-01T00:00:00", "end": "2026-12-01T00:00:00"},
        headers=teacher_headers,
    )
    assert listed.status_code == 200, listed.text
    by_start = {
        item["occurrence_start"]: item
        for item in listed.json()
        if item["event_id"] == event_id
    }
    assert [hw["id"] for hw in by_start[first_start]["homework"]] == [
        first_item["id"],
        extra_item["id"],
    ]
    assert [hw["id"] for hw in by_start[second_start]["homework"]] == [
        second_item["id"]
    ]

    updated = await client.patch(
        f"/api/v1/calendar/homework/{first_item['id']}",
        json={"title": "Доделать", "comment": ""},
        headers=teacher_headers,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["title"] == "Доделать"
    assert updated.json()["comment"] is None

    removed = await client.delete(
        f"/api/v1/calendar/homework/{first_item['id']}", headers=teacher_headers
    )
    assert removed.status_code == 204, removed.text

    listed = await client.get(
        "/api/v1/calendar",
        params={"start": "2026-11-01T00:00:00", "end": "2026-12-01T00:00:00"},
        headers=teacher_headers,
    )
    assert listed.status_code == 200, listed.text
    by_start = {
        item["occurrence_start"]: item
        for item in listed.json()
        if item["event_id"] == event_id
    }
    assert [hw["id"] for hw in by_start[first_start]["homework"]] == [
        extra_item["id"]
    ]


async def test_homework_validates_occurrence_and_target(
    client, teacher_headers, teacher2_headers, seeded_variant
):
    group_id = await create_group(client, teacher_headers, name="Календарь: ошибки ДЗ")
    event_id = await _create_recurring_lesson(client, teacher_headers, group_id)
    assignment_id = await create_assignment(
        client, teacher_headers, seeded_variant["test_template_id"], group_id
    )
    first_start = "2026-11-10T10:00:00"

    invalid_occurrence = await client.post(
        f"/api/v1/calendar/events/{event_id}/homework",
        json={"occurrence_start": "2026-11-11T10:00:00", "title": "Мимо"},
        headers=teacher_headers,
    )
    assert invalid_occurrence.status_code == 404, invalid_occurrence.text

    both_targets = await client.post(
        f"/api/v1/calendar/events/{event_id}/homework",
        json={
            "occurrence_start": first_start,
            "assignment_id": assignment_id,
            "variant_id": seeded_variant["test_template_id"],
        },
        headers=teacher_headers,
    )
    assert both_targets.status_code == 422, both_targets.text

    empty_target = await client.post(
        f"/api/v1/calendar/events/{event_id}/homework",
        json={"occurrence_start": first_start},
        headers=teacher_headers,
    )
    assert empty_target.status_code == 422, empty_target.text

    missing_assignment = await client.post(
        f"/api/v1/calendar/events/{event_id}/homework",
        json={"occurrence_start": first_start, "assignment_id": 999999},
        headers=teacher_headers,
    )
    assert missing_assignment.status_code == 404, missing_assignment.text

    foreign_event = await client.post(
        f"/api/v1/calendar/events/{event_id}/homework",
        json={"occurrence_start": first_start, "title": "Чужое"},
        headers=teacher2_headers,
    )
    assert foreign_event.status_code == 403, foreign_event.text


async def test_schedule_change_removes_homework(client, teacher_headers):
    group_id = await create_group(client, teacher_headers, name="Календарь: перенос серии")
    event_id = await _create_recurring_lesson(client, teacher_headers, group_id)

    created = await client.post(
        f"/api/v1/calendar/events/{event_id}/homework",
        json={
            "occurrence_start": "2026-11-10T10:00:00",
            "title": "Старое ДЗ",
        },
        headers=teacher_headers,
    )
    assert created.status_code == 201, created.text

    updated = await client.patch(
        f"/api/v1/calendar/events/{event_id}",
        json={"recurrence_count": 3},
        headers=teacher_headers,
    )
    assert updated.status_code == 200, updated.text

    listed = await client.get(
        "/api/v1/calendar",
        params={"start": "2026-11-01T00:00:00", "end": "2026-12-01T00:00:00"},
        headers=teacher_headers,
    )
    assert listed.status_code == 200, listed.text
    items = [item for item in listed.json() if item["event_id"] == event_id]
    assert items
    assert all(item["homework"] == [] for item in items)


async def test_homework_rejected_for_cancelled_occurrence(client, teacher_headers):
    group_id = await create_group(client, teacher_headers, name="Календарь: отмена ДЗ")
    event_id = await _create_recurring_lesson(client, teacher_headers, group_id)
    first_start = "2026-11-10T10:00:00"

    cancelled = await client.delete(
        f"/api/v1/calendar/events/{event_id}",
        params={"scope": "occurrence", "occurrence_start": first_start},
        headers=teacher_headers,
    )
    assert cancelled.status_code == 204, cancelled.text

    response = await client.post(
        f"/api/v1/calendar/events/{event_id}/homework",
        json={"occurrence_start": first_start, "title": "Позднее ДЗ"},
        headers=teacher_headers,
    )
    assert response.status_code == 404, response.text
    assert "отменено" in response.json()["detail"]
