"""Тесты структурных бизнес-событий (``app.core.business_log``).

Событие — это обычная запись логгера ``app.events`` с машиночитаемым полем
``event`` и произвольными полями. Именно по этим полям строятся панели в
Grafana («Вход и пароли», «Импорт КИМ», «Попытки и ответы»).
"""
import json
import logging
from typing import Callable, List

from app.core.business_log import log_event
from app.core.logging import JsonFormatter


class _CapturingHandler(logging.Handler):
    """Собирает отформатированные JSON-строки в список."""

    def __init__(self) -> None:
        super().__init__()
        self.records: List[str] = []
        self.setFormatter(JsonFormatter())

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(self.format(record))


def _capture(call: Callable[[], None]) -> List[dict]:
    """Выполняет ``call`` и возвращает JSON-записи логгера ``app.events``."""
    logger = logging.getLogger("app.events")
    handler = _CapturingHandler()
    previous_level = logger.level
    previous_propagate = logger.propagate
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    try:
        call()
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous_level)
        logger.propagate = previous_propagate
    return [json.loads(line) for line in handler.records]


def test_log_event_writes_event_and_fields() -> None:
    payloads = _capture(
        lambda: log_event(
            "login_failure",
            "неудачный вход",
            level=logging.WARNING,
            username="ivan",
            reason="bad_credentials",
        )
    )

    assert len(payloads) == 1
    payload = payloads[0]
    assert payload["event"] == "login_failure"
    assert payload["message"] == "неудачный вход"
    assert payload["level"] == "warning"
    assert payload["logger"] == "app.events"
    assert payload["username"] == "ivan"
    assert payload["reason"] == "bad_credentials"


def test_log_event_defaults_to_info_with_event_as_message() -> None:
    payload = _capture(lambda: log_event("kim_imported"))[0]

    assert payload["event"] == "kim_imported"
    assert payload["message"] == "kim_imported"
    assert payload["level"] == "info"
