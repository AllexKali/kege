"""Тесты структурного (JSON) логирования backend.

Проверяют формат строк, который читает Grafana Alloy (поле ``level``) и ценность
самого конфига uvicorn ``app/core/logging_config.json``.
"""
import json
import logging
import sys
from pathlib import Path

from app.core.logging import JsonFormatter


def _make_record(level: int, msg: str) -> logging.LogRecord:
    return logging.LogRecord(
        name="app.test",
        level=level,
        pathname=__file__,
        lineno=1,
        msg=msg,
        args=(),
        exc_info=None,
    )


def test_json_formatter_basic_fields():
    payload = json.loads(JsonFormatter().format(_make_record(logging.ERROR, "что-то сломалось")))

    assert payload["level"] == "error"
    assert payload["logger"] == "app.test"
    assert payload["message"] == "что-то сломалось"
    assert "ts" in payload


def test_json_formatter_lowercases_level_and_keeps_extra():
    record = _make_record(logging.WARNING, "проблема")
    record.user_id = 7  # как logger.warning("...", extra={"user_id": 7})

    payload = json.loads(JsonFormatter().format(record))

    assert payload["level"] == "warning"
    assert payload["user_id"] == 7


def test_json_formatter_keeps_one_line_per_record():
    # Alloy и Loki разбирают лог построчно, поэтому перевод строки в сообщении
    # должен экранироваться, а запись — оставаться одной физической строкой.
    record = _make_record(logging.INFO, "первая\nвторая\tстрока \"в кавычках\"")

    line = JsonFormatter().format(record)

    assert "\n" not in line and "\r" not in line
    assert json.loads(line)["message"] == "первая\nвторая\tстрока \"в кавычках\""


def test_json_formatter_includes_exception():
    try:
        raise ValueError("boom")
    except ValueError:
        record = logging.LogRecord(
            name="app.test",
            level=logging.ERROR,
            pathname=__file__,
            lineno=1,
            msg="ошибка",
            args=(),
            exc_info=sys.exc_info(),
        )

    payload = json.loads(JsonFormatter().format(record))

    assert payload["level"] == "error"
    assert "ValueError" in payload["exc_info"]
    assert "boom" in payload["exc_info"]


def test_logging_config_points_to_json_formatter():
    cfg_path = Path(__file__).resolve().parents[1] / "app" / "core" / "logging_config.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))

    assert cfg["formatters"]["json"]["()"] == "app.core.logging.JsonFormatter"
    assert cfg["root"]["handlers"] == ["default"]
    for name in ("uvicorn", "uvicorn.access", "uvicorn.error"):
        assert cfg["loggers"][name]["handlers"] == ["default"]
