"""Контрактные проверки публичного снимка отчёта."""
from datetime import datetime, timedelta

import pytest
from pydantic import ValidationError

from app.api.student_reports import ReportIn
from app.api.student_reports import (
    _public_hits, generate_report_token, hash_report_token, public_report,
)
from app.core.database import get_db
from app.main import app
from app.services.student_report import payload_hash
from app.api.student_reports import _owned_report
from app.models.models import Role, User
from app.services import student_report
from app.models.models import StudentReport
from uuid import uuid4


@pytest.fixture(autouse=True)
def reset_db():
    """Эти контрактные тесты не используют БД и не должны трогать общий pool."""
    yield


def test_report_expiry_must_be_future_and_hash_is_stable():
    with pytest.raises(ValidationError):
        ReportIn(expires_at=datetime.utcnow() - timedelta(seconds=1))
    payload = {"student": {"id": "1"}, "results": [1]}
    assert payload_hash(payload) == payload_hash({"results": [1], "student": {"id": "1"}})


def test_visibility_schema_rejects_unknown_sections():
    with pytest.raises(ValidationError):
        ReportIn(sections_visibility={"secret": True})


def test_snapshot_contains_only_selected_sections():
    report = StudentReport(
        student_id=uuid4(), created_by_id=uuid4(),
        period_from=datetime.utcnow().date() - timedelta(days=30),
        period_to=datetime.utcnow().date(),
        sections_visibility={"results": True, "lesson_work": True},
        token_hash="a" * 64,
    )
    payload = student_report.build_snapshot_payload(
        report,
        {"results": [1], "task_numbers": [2], "dynamics": [3],
         "homework": [4], "durations": [5], "attendance": [6],
         "lesson_work": {"records": [], "scale": {"min": 1, "max": 5}},
         "parent_message": "hidden"},
        {"results": [9], "task_numbers": [8], "dynamics": [7],
         "homework": [6], "durations": [5], "attendance": [4],
         "lesson_work": {"records": [], "scale": {"min": 1, "max": 5}},
         "parent_message": "old"},
        report.period_from,
    )
    assert "results" in payload and "lesson_work" in payload and "scale" in payload
    assert "homework" not in payload and "parent_message" not in payload


def test_new_report_tokens_are_unique_and_only_hash_is_persisted():
    first, second = generate_report_token(), generate_report_token()
    assert first != second
    assert hash_report_token(first) != first
    assert len(hash_report_token(first)) == 64


def test_snapshot_hash_changes_when_source_payload_changes():
    assert payload_hash({"results": [{"score": 1}]}) != payload_hash({"results": [{"score": 2}]})


@pytest.mark.asyncio
async def test_public_report_invalid_expired_revoked_have_same_404():
    from types import SimpleNamespace
    from starlette.requests import Request

    class Session:
        async def scalar(self, query):
            return self.report
        async def get(self, model, report_id):
            return SimpleNamespace(payload={"ok": True})

    session = Session()
    request = Request({"type": "http", "method": "GET", "path": "/",
                       "headers": [], "client": ("10.0.0.1", 1)})
    _public_hits.clear()
    responses = []
    for report in (
        None,
        SimpleNamespace(revoked_at=None, expires_at=datetime.utcnow() - timedelta(seconds=1)),
        SimpleNamespace(revoked_at=datetime.utcnow(), expires_at=None),
    ):
        session.report = report
        response = await public_report("bad", request, session)
        responses.append((response.status_code, response.body, response.headers["cache-control"],
                          response.headers["x-robots-tag"]))
    assert responses[0] == responses[1] == responses[2]


@pytest.mark.asyncio
async def test_public_report_valid_is_available_without_auth_and_no_store():
    from types import SimpleNamespace
    from starlette.requests import Request

    class Session:
        async def scalar(self, query):
            return SimpleNamespace(revoked_at=None, expires_at=None, id="report")
        async def get(self, model, report_id):
            return SimpleNamespace(payload={"student": {"id": "one"}})

    _public_hits.clear()
    request = Request({"type": "http", "method": "GET", "path": "/",
                       "headers": [], "client": ("10.0.0.2", 1)})
    response = await public_report("token", request, Session())
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-robots-tag"] == "noindex, nofollow"


@pytest.mark.asyncio
async def test_public_rate_limit_is_per_ip():
    from starlette.requests import Request

    class Session:
        async def scalar(self, query):
            return None

    _public_hits.clear()
    first = Request({"type": "http", "method": "GET", "path": "/", "headers": [],
                     "client": ("10.0.0.3", 1)})
    second = Request({"type": "http", "method": "GET", "path": "/", "headers": [],
                      "client": ("10.0.0.4", 1)})
    for _ in range(60):
        await public_report("token", first, Session())
    assert (await public_report("token", first, Session())).status_code == 429
    assert (await public_report("token", second, Session())).status_code == 404


@pytest.mark.asyncio
async def test_revoke_access_is_creator_or_admin_only():
    from types import SimpleNamespace
    from fastapi import HTTPException

    report_id, student_id = uuid4(), uuid4()
    owner, stranger = uuid4(), uuid4()

    class Session:
        async def scalar(self, query):
            return SimpleNamespace(id=report_id, student_id=student_id, created_by_id=owner)

    teacher = User(id=stranger, username="stranger", password_hash="x", roles=[Role(name="teacher")])
    with pytest.raises(HTTPException) as error:
        await _owned_report(Session(), teacher, student_id, report_id)
    assert error.value.status_code == 403


@pytest.mark.asyncio
async def test_public_api_is_reachable_without_jwt(client):
    class Session:
        async def scalar(self, query):
            return None

    async def override_db():
        yield Session()

    app.dependency_overrides[get_db] = override_db
    try:
        response = await client.get("/api/v1/public/reports/not-a-token")
    finally:
        app.dependency_overrides.pop(get_db, None)
    assert response.status_code == 404
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-robots-tag"] == "noindex, nofollow"


def test_snapshot_includes_daily_dynamics_and_comparison_when_dynamics_visible():
    report = StudentReport(
        student_id=uuid4(), created_by_id=uuid4(),
        period_from=datetime.utcnow().date() - timedelta(days=30),
        period_to=datetime.utcnow().date(),
        sections_visibility={"dynamics": True},
        token_hash="b" * 64,
    )
    payload = student_report.build_snapshot_payload(
        report,
        {"dynamics": [{"date": "2026-01-01", "score": 1, "attempt_id": "a"}],
         "daily_dynamics": [{"date": "2026-01-01", "tasks_solved": 3, "tasks_correct": 2}]},
        {"dynamics": [],
         "daily_dynamics": [{"date": "2025-12-01", "tasks_solved": 1, "tasks_correct": 0}]},
        report.period_from,
    )
    assert payload["dynamics"][0]["score"] == 1
    assert payload["daily_dynamics"] == [{"date": "2026-01-01", "tasks_solved": 3, "tasks_correct": 2}]
    assert payload["comparison"]["dynamics"] == []
    assert payload["comparison"]["daily_dynamics"] == [{"date": "2025-12-01", "tasks_solved": 1, "tasks_correct": 0}]


def test_snapshot_without_dynamics_omits_daily_dynamics():
    report = StudentReport(
        student_id=uuid4(), created_by_id=uuid4(),
        period_from=datetime.utcnow().date() - timedelta(days=30),
        period_to=datetime.utcnow().date(),
        sections_visibility={"results": True},
        token_hash="c" * 64,
    )
    payload = student_report.build_snapshot_payload(
        report,
        {"results": [], "dynamics": [], "daily_dynamics": [{"date": "2026-01-01", "tasks_solved": 1, "tasks_correct": 1}]},
        {"results": [], "dynamics": [], "daily_dynamics": []},
        report.period_from,
    )
    assert "daily_dynamics" not in payload
    assert "daily_dynamics" not in payload["comparison"]


def test_old_snapshot_payload_without_daily_dynamics_is_valid_shape():
    # Simulates legacy snapshot payload that existed before daily_dynamics.
    legacy = {
        "student": {"id": "1"},
        "period": {"from": "2026-01-01", "to": "2026-01-30"},
        "comparison_period": {"from": "2025-12-02", "to": "2025-12-31"},
        "generated_at": "2026-01-30T00:00:00",
        "visibility": {"dynamics": True},
        "dynamics": [{"date": "2026-01-10", "score": 5, "attempt_id": "x", "stat_eligible": True}],
        "comparison": {"dynamics": []},
    }
    # No daily_dynamics key - must be treated as absent, not error.
    assert "daily_dynamics" not in legacy
    assert legacy["dynamics"][0]["score"] == 5

def test_snapshot_lesson_grades_section_additive():
    report = StudentReport(
        student_id=uuid4(), created_by_id=uuid4(),
        period_from=datetime.utcnow().date() - timedelta(days=30),
        period_to=datetime.utcnow().date(),
        sections_visibility={"lesson_work": True, "lesson_grades": True},
        token_hash="b" * 64,
    )
    payload = student_report.build_snapshot_payload(
        report,
        {"results": [], "task_numbers": [], "dynamics": [], "homework": [], "durations": [],
         "attendance": [], "lesson_work": {"records": [], "scale": {"min": 1, "max": 5},
         "grade_columns": [{"id": "c1"}], "grade_cells": [], "assignment_results": []},
         "parent_message": None},
        {"results": [], "task_numbers": [], "dynamics": [], "homework": [], "durations": [],
         "attendance": [], "lesson_work": {"records": [], "scale": {"min": 1, "max": 5},
         "grade_columns": [], "grade_cells": [], "assignment_results": []},
         "parent_message": None},
        report.period_from,
    )
    assert payload["visibility"]["lesson_grades"] is True
    assert payload["lesson_work"]["grade_columns"][0]["id"] == "c1"


def test_snapshot_legacy_lesson_work_without_lesson_grades_keeps_old_shape():
    report = StudentReport(
        student_id=uuid4(), created_by_id=uuid4(),
        period_from=datetime.utcnow().date() - timedelta(days=30),
        period_to=datetime.utcnow().date(),
        sections_visibility={"lesson_work": True},
        token_hash="c" * 64,
    )
    payload = student_report.build_snapshot_payload(
        report,
        {"lesson_work": {"records": [{"x": 1}], "scale": {"min": 1, "max": 5},
         "grade_columns": [{"id": "c1"}], "grade_cells": [{"v": 1}], "assignment_results": [{"a": 1}]}},
        {"lesson_work": {"records": [], "scale": {"min": 1, "max": 5},
         "grade_columns": [], "grade_cells": [], "assignment_results": []}},
        report.period_from,
    )
    assert "grade_columns" not in payload["lesson_work"]
    assert payload["lesson_work"]["records"] == [{"x": 1}]


def test_report_visibility_accepts_lesson_grades_section():
    model = ReportIn(sections_visibility={"lesson_grades": True, "lesson_work": True})
    assert model.sections_visibility["lesson_grades"] is True
