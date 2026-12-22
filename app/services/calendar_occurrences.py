"""Общие хелперы разворачивания календарных вхождений.

Используются календарным API и балансом кабинета репетитора, чтобы не плодить
вторую реализацию recurrence-логики.
"""
from __future__ import annotations

from calendar import monthrange
from datetime import date, datetime, timedelta

from app.models.models import CalendarEvent


def add_months(value: datetime, months: int) -> datetime:
    month_index = value.year * 12 + value.month - 1 + months
    year, month_zero = divmod(month_index, 12)
    month = month_zero + 1
    return value.replace(year=year, month=month, day=min(value.day, monthrange(year, month)[1]))


def occurrence_start_for(event: CalendarEvent, index: int) -> datetime:
    interval = event.recurrence_interval or 1
    if event.recurrence_unit == "day":
        return event.starts_at + timedelta(days=interval * index)
    if event.recurrence_unit == "week":
        return event.starts_at + timedelta(weeks=interval * index)
    return add_months(event.starts_at, interval * index)


def occurrence_index(event: CalendarEvent, occurrence_start: datetime) -> int | None:
    if event.recurrence_unit is None:
        return 0 if occurrence_start == event.starts_at else None
    if occurrence_start < event.starts_at:
        return None
    interval = event.recurrence_interval or 1
    if event.recurrence_unit == "day":
        delta = occurrence_start - event.starts_at
        if delta.total_seconds() % (interval * 86400):
            return None
        index = int(delta.total_seconds() // (interval * 86400))
    elif event.recurrence_unit == "week":
        delta = occurrence_start - event.starts_at
        if delta.total_seconds() % (interval * 7 * 86400):
            return None
        index = int(delta.total_seconds() // (interval * 7 * 86400))
    else:
        months_apart = (occurrence_start.year - event.starts_at.year) * 12 + occurrence_start.month - event.starts_at.month
        if months_apart < 0 or months_apart % interval:
            return None
        index = months_apart // interval
    if occurrence_start_for(event, index) != occurrence_start:
        return None
    if event.recurrence_count is not None and index >= event.recurrence_count:
        return None
    if event.recurrence_until is not None and occurrence_start.date() > event.recurrence_until:
        return None
    return index


def iter_occurrences_until(event: CalendarEvent, until: datetime, *, limit: int = 5000):
    """Итератор вхождений (occurrence_start, occurrence_end) не позже until."""
    if event.recurrence_unit is None:
        yield event.starts_at, event.ends_at
        return

    interval = event.recurrence_interval or 1
    duration = event.ends_at - event.starts_at if event.ends_at else None
    index = 0
    emitted = 0
    while emitted < limit:
        occurrence = occurrence_start_for(event, index)
        if occurrence > until:
            break
        if event.recurrence_count is not None and index >= event.recurrence_count:
            break
        if event.recurrence_until is not None and occurrence.date() > event.recurrence_until:
            break
        occ_end = occurrence + duration if duration is not None else None
        yield occurrence, occ_end
        index += 1
        emitted += 1
