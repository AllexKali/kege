"""Типы событий в календаре-планнере."""
from tests.conftest import create_group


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
