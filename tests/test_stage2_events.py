"""Этапы 1–2: бизнес-события и их подключение к Grafana.

Проверяем, что новые действия (конструктор, JSON-импорт, медиа, общие условия,
смена предметов учителя) пишут машиночитаемое поле ``event`` в логгер
``app.events`` — именно по нему строятся панели Grafana (`monitoring/`).
Отдельный тест следит, чтобы имена событий не «отклеивались» от дашборда.
"""
import contextlib
import json
import logging
from pathlib import Path
from typing import List

import pytest

from app.core.config import settings
from app.core.logging import JsonFormatter

DASHBOARD = Path(__file__).resolve().parents[1] / "monitoring" / "grafana" / "dashboards" / "kege-logs.json"

# События, добавленные на этапах 1–2, и панель, на которой они должны быть.
STAGE_EVENTS = {
    "teacher_subjects_changed",
    "variant_created",
    "task_created",
    "variant_imported_json",
    "variant_import_failed",
    "stimulus_created",
    "stimulus_deleted",
    "media_uploaded",
    "media_rejected",
}

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


class _CapturingHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.records: List[str] = []
        self.setFormatter(JsonFormatter())

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(self.format(record))


@contextlib.contextmanager
def capture_events():
    logger = logging.getLogger("app.events")
    handler = _CapturingHandler()
    previous_level = logger.level
    previous_propagate = logger.propagate
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    try:
        yield handler
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous_level)
        logger.propagate = previous_propagate


def _events(handler) -> List[dict]:
    return [json.loads(line) for line in handler.records]


def _find(handler, event: str) -> List[dict]:
    return [item for item in _events(handler) if item.get("event") == event]


@pytest.fixture
def media_root(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "MEDIA_ROOT", str(tmp_path))
    return tmp_path


# --------------------------------------------------------- события через API


async def test_variant_and_task_events(client, admin_headers):
    with capture_events() as handler:
        variant = await client.post(
            "/api/v1/tasks/variants",
            json={"subject": "history", "title": "События"},
            headers=admin_headers,
        )
        assert variant.status_code == 201, variant.text
        variant_id = variant.json()["id"]

        created = await client.post(
            f"/api/v1/tasks/variants/{variant_id}/tasks",
            json={"exam_number": 1, "answer_type": "matching", "key": "23", "text": "t"},
            headers=admin_headers,
        )
        assert created.status_code == 201, created.text

    variant_event = _find(handler, "variant_created")[0]
    assert variant_event["subject"] == "history"
    assert variant_event["kind"] == "exam"

    task_event = _find(handler, "task_created")[0]
    assert task_event["subject"] == "history"
    assert task_event["answer_type"] == "matching"
    assert task_event["template_id"] == variant_id


async def test_json_import_events(client, admin_headers):
    doc = {
        "format": "kege-variant/1",
        "subject": "history",
        "title": "Из JSON",
        "kind": "exam",
        "tasks": [
            {"exam_number": 1, "answer_type": "matching", "key": "23", "text": "t"},
        ],
    }
    with capture_events() as handler:
        ok = await client.post("/api/v1/tasks/variants/import-json", json=doc, headers=admin_headers)
        assert ok.status_code == 201, ok.text

        bad = dict(doc)
        bad["format"] = "kege-variant/2"
        failed = await client.post(
            "/api/v1/tasks/variants/import-json", json=bad, headers=admin_headers
        )
        assert failed.status_code == 422

    imported = _find(handler, "variant_imported_json")[0]
    assert imported["tasks_count"] == 1
    assert imported["subject"] == "history"

    failed_event = _find(handler, "variant_import_failed")[0]
    assert failed_event["level"] == "warning"


async def test_stimulus_events(client, admin_headers):
    with capture_events() as handler:
        created = await client.post(
            "/api/v1/stimuli",
            json={"subject": "history", "kind": "text", "content": "x"},
            headers=admin_headers,
        )
        assert created.status_code == 201, created.text
        stimulus_id = created.json()["id"]

        deleted = await client.delete(f"/api/v1/stimuli/{stimulus_id}", headers=admin_headers)
        assert deleted.status_code == 204

    assert _find(handler, "stimulus_created")[0]["kind"] == "text"
    assert _find(handler, "stimulus_deleted")[0]["stimulus_id"] == stimulus_id


async def test_media_events(client, admin_headers, media_root):
    with capture_events() as handler:
        ok = await client.post(
            "/api/v1/media",
            files={"file": ("a.png", PNG, "image/png")},
            headers=admin_headers,
        )
        assert ok.status_code == 201, ok.text

        rejected = await client.post(
            "/api/v1/media",
            files={"file": ("a.txt", b"hi", "text/plain")},
            headers=admin_headers,
        )
        assert rejected.status_code == 201, rejected.text

        rejected = await client.post(
            "/api/v1/media",
            files={"file": ("a.exe", b"hi", "application/x-msdownload")},
            headers=admin_headers,
        )
        assert rejected.status_code == 400, rejected.text

    uploaded = _find(handler, "media_uploaded")[0]
    assert uploaded["content_type"] == "image/png"
    assert uploaded["size"] == len(PNG)

    rejected_event = _find(handler, "media_rejected")[0]
    assert rejected_event["level"] == "warning"
    assert rejected_event["file_name"] == "a.exe"


async def test_teacher_subjects_changed_event(client, admin_headers, teacher_headers):
    from tests.conftest import get_user_id

    teacher_id = await get_user_id("teacher")
    with capture_events() as handler:
        resp = await client.put(
            f"/api/v1/users/{teacher_id}/subjects",
            json={"subjects": ["history", "social_studies"]},
            headers=admin_headers,
        )
        assert resp.status_code == 200, resp.text

    event = _find(handler, "teacher_subjects_changed")[0]
    assert event["target_username"] == "teacher"
    assert set(event["subjects"].split(",")) == {"history", "social_studies"}


# --------------------------------------------------------- связка с Grafana


def test_dashboard_exposes_all_backend_logs_without_event_allowlist():
    """New backend events remain visible without editing dashboard queries."""
    dashboard = json.loads(DASHBOARD.read_text(encoding="utf-8"))
    service_variable = next(
        variable for variable in dashboard["templating"]["list"]
        if variable["name"] == "service"
    )
    level_variable = next(
        variable for variable in dashboard["templating"]["list"]
        if variable["name"] == "level"
    )
    log_queries = [
        target.get("expr", "")
        for panel in dashboard["panels"]
        if panel.get("type") == "logs"
        for target in panel.get("targets", [])
    ]

    assert service_variable["definition"] == "label_values(service)"
    assert level_variable["definition"] == "label_values(level)"
    assert any(
        'service=~"$service"' in expr
        and 'level=~"$level"' in expr
        and "| json" not in expr
        and "event=" not in expr
        for expr in log_queries
    ), "Grafana must expose the complete selected log stream without an event allowlist"


def test_monitoring_readme_documents_stage_events():
    readme = (DASHBOARD.parents[2] / "README.md").read_text(encoding="utf-8")
    missing = sorted(event for event in STAGE_EVENTS if event not in readme)
    assert not missing, f"события не описаны в monitoring/README.md: {missing}"
