"""Helpers for tabular teacher journal grade columns."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.grading import task_max_points_for
from app.models.models import (
    Assignment,
    CalendarLessonGradeCell,
    CalendarLessonGradeColumn,
    Task,
    TestTemplateTask,
)
from app.services.attempt_scoring import (
    effective_attempt_score,
    load_graded_scores_by_attempt,
)
from app.services.homework_stats import (
    journal_attempt_fields,
    load_last_physical_attempts,
    load_last_stat_eligible_attempts,
)
from app.services.stat_eligibility import normalize_mode


def _naive(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(__import__("datetime").timezone.utc).replace(tzinfo=None)
    return dt


def lesson_key(event_id: int, occurrence_start: datetime) -> tuple[int, datetime]:
    normalized = _naive(occurrence_start)
    if normalized is None:
        raise ValueError("occurrence_start is required")
    return (int(event_id), normalized)


def effective_scale(column: CalendarLessonGradeColumn, teacher_min: int, teacher_max: int) -> tuple[int, int]:
    if column.min_value is not None and column.max_value is not None:
        return int(column.min_value), int(column.max_value)
    return int(teacher_min), int(teacher_max)


def serialize_grade_column(column: CalendarLessonGradeColumn, teacher_min: int, teacher_max: int) -> dict[str, Any]:
    eff_min, eff_max = effective_scale(column, teacher_min, teacher_max)
    return {
        "id": str(column.id),
        "event_id": column.calendar_event_id,
        "occurrence_start": column.occurrence_start.isoformat(),
        "title": column.title,
        "sort_order": column.sort_order,
        "min_value": column.min_value,
        "max_value": column.max_value,
        "assignment_id": column.assignment_id,
        "source_kind": column.source_kind,
        "effective_min_value": eff_min,
        "effective_max_value": eff_max,
        "teacher_id": str(column.teacher_id),
    }


def serialize_grade_cell(cell: CalendarLessonGradeCell) -> dict[str, Any]:
    return {
        "column_id": str(cell.column_id),
        "student_id": str(cell.student_id),
        "value": cell.value,
        "source": cell.source,
        "updated_at": cell.updated_at.isoformat() if cell.updated_at else None,
    }


async def load_grade_columns_for_lessons(
    session: AsyncSession,
    lesson_keys: set[tuple[int, datetime]],
) -> list[CalendarLessonGradeColumn]:
    if not lesson_keys:
        return []
    event_ids = sorted({event_id for event_id, _ in lesson_keys})
    rows = (await session.execute(
        select(CalendarLessonGradeColumn)
        .where(CalendarLessonGradeColumn.calendar_event_id.in_(event_ids))
        .order_by(
            CalendarLessonGradeColumn.calendar_event_id,
            CalendarLessonGradeColumn.occurrence_start,
            CalendarLessonGradeColumn.sort_order,
            CalendarLessonGradeColumn.created_at,
            CalendarLessonGradeColumn.id,
        )
    )).scalars().all()
    return [row for row in rows if (row.calendar_event_id, row.occurrence_start) in lesson_keys]


async def load_manual_grade_cells(
    session: AsyncSession,
    column_ids: list[UUID],
    student_ids: list[UUID],
) -> list[CalendarLessonGradeCell]:
    if not column_ids or not student_ids:
        return []
    rows = (await session.execute(
        select(CalendarLessonGradeCell).where(
            CalendarLessonGradeCell.column_id.in_(column_ids),
            CalendarLessonGradeCell.student_id.in_(student_ids),
        )
    )).scalars().all()
    return rows


async def _template_max_score(session: AsyncSession, template_id: int) -> float | None:
    rows = (await session.execute(
        select(Task.number, Task.key, Task.max_score)
        .join(TestTemplateTask, TestTemplateTask.task_id == Task.id)
        .where(TestTemplateTask.test_template_id == template_id)
    )).all()
    if not rows:
        return None
    total = 0.0
    for number, key, max_score in rows:
        total += float(task_max_points_for(number, key, max_score))
    return total


async def compute_assignment_results(
    session: AsyncSession,
    columns: list[CalendarLessonGradeColumn],
    student_ids: list[UUID],
) -> list[dict[str, Any]]:
    assignment_columns = [c for c in columns if c.source_kind == "assignment" and c.assignment_id]
    if not assignment_columns or not student_ids:
        return []

    assignment_ids = sorted({int(c.assignment_id) for c in assignment_columns if c.assignment_id is not None})
    assignments = (await session.execute(
        select(Assignment).where(Assignment.id.in_(assignment_ids))
    )).scalars().all()
    assignments_by_id = {a.id: a for a in assignments}

    max_score_by_template: dict[int, float | None] = {}
    template_ids = sorted({a.test_template_id for a in assignments})
    for template_id in template_ids:
        max_score_by_template[template_id] = await _template_max_score(session, template_id)

    last_eligible = await load_last_stat_eligible_attempts(session, assignment_ids, student_ids)
    last_physical = await load_last_physical_attempts(session, assignment_ids, student_ids)
    graded_scores = await load_graded_scores_by_attempt(
        session,
        [attempt.id for attempt in last_eligible.values() if attempt.finished_at is None],
    )

    results: list[dict[str, Any]] = []
    for column in assignment_columns:
        assignment = assignments_by_id.get(int(column.assignment_id))
        for student_id in student_ids:
            attempt = last_eligible.get((column.assignment_id, student_id)) if column.assignment_id is not None else None
            physical = last_physical.get((column.assignment_id, student_id)) if column.assignment_id is not None else None
            mode = normalize_mode(assignment.mode if assignment is not None else None)
            status_fields = journal_attempt_fields(physical, mode)
            score = None
            if attempt is not None:
                score = effective_attempt_score(attempt, mode, graded_scores.get(attempt.id))
            max_score = max_score_by_template.get(assignment.test_template_id) if assignment is not None else None
            results.append({
                "column_id": str(column.id),
                "student_id": str(student_id),
                "assignment_id": column.assignment_id,
                "score": score,
                "max_score": max_score,
                "attempt_id": str(attempt.id) if attempt is not None else None,
                "finished_at": attempt.finished_at.isoformat() if attempt and attempt.finished_at else None,
                **status_fields,
            })
    return results


async def build_grade_columns_payload(
    session: AsyncSession,
    lesson_keys: set[tuple[int, datetime]],
    student_ids: list[UUID],
    teacher_min: int,
    teacher_max: int,
) -> dict[str, Any]:
    columns = await load_grade_columns_for_lessons(session, lesson_keys)
    column_ids = [c.id for c in columns]
    cells = await load_manual_grade_cells(session, column_ids, student_ids)
    assignment_results = await compute_assignment_results(session, columns, student_ids)
    return {
        "grade_columns": [serialize_grade_column(c, teacher_min, teacher_max) for c in columns],
        "grade_cells": [serialize_grade_cell(c) for c in cells],
        "assignment_results": assignment_results,
    }
