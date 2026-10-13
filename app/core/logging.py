"""Структурное (JSON) логирование backend.

Каждая запись журнала — одна строка JSON::

    {"ts": "2026-10-13T12:00:00.000000+00:00", "level": "info",
     "logger": "uvicorn.access", "message": "127.0.0.1:5000 - \"GET /health HTTP/1.1\" 200"}

Такой формат читает Grafana Alloy (стадия ``stage.json``) и складывает в Loki,
а поле ``level`` становится меткой — по ней в Grafana строится фильтр по уровням
(``info`` / ``warning`` / ``error`` и т.д.).

Форматтер подключается не из кода, а из конфига uvicorn
(``app/core/logging_config.json``, флаг ``uvicorn --log-config``), поэтому здесь
нет ручной настройки корневого логгера — так uvicorn и приложение пишут
одинаково структурированные строки.
"""
import json
import logging
from datetime import datetime, timezone

# Служебные атрибуты LogRecord, которые не нужно выносить в JSON отдельными полями.
_RESERVED_ATTRS = set(logging.makeLogRecord({}).__dict__) | {"message", "asctime"}


class JsonFormatter(logging.Formatter):
    """Форматтер, превращающий запись журнала в компактный JSON."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": record.getMessage(),
        }

        # Дополнительные поля из logger.info("...", extra={"key": value}).
        for key, value in record.__dict__.items():
            if key not in _RESERVED_ATTRS and not key.startswith("_"):
                payload[key] = value

        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)

        return json.dumps(payload, ensure_ascii=False, default=str)
