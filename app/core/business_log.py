"""Структурные бизнес-события для Grafana/Loki.

Помимо технических логов (доступ, ошибки) приложение пишет «события» — короткие
записи с машиночитаемым полем ``event``: вход, импорт КИМ, старт/сдача попытки,
проверка ответа. По этому полю в Grafana строятся отдельные панели, а сами поля
события (``username``, ``kim_number``, ``score`` и т.п.) попадают в JSON строки.

Пример::

    from app.core.business_log import log_event

    log_event("login_failure", "неудачный вход", level=logging.WARNING,
              username=form.username, reason="bad_credentials")

в журнал попадёт::

    {"ts": "...", "level": "warning", "logger": "app.events",
     "message": "неудачный вход", "event": "login_failure",
     "username": "ivan", "reason": "bad_credentials"}

Уровень журнала задаёт важность: ``INFO`` — обычное действие, ``WARNING`` —
отказ (неверный пароль, лимит попыток, недоступный внешний сервис), ``ERROR» —
сбой. Все ключи берутся из ``extra`` и попадают в JSON (см. ``JsonFormatter``).
"""
import logging

logger = logging.getLogger("app.events")


def log_event(
    event: str,
    message: str = "",
    *,
    level: int = logging.INFO,
    **fields: object,
) -> None:
    """Записать бизнес-событие.

    :param event: машиночитаемый код события (например, ``login_failure``).
    :param message: человекочитаемое описание; если пусто — используется ``event``.
    :param level: уровень журнала (``logging.INFO/WARNING/ERROR``).
    :param fields: произвольные дополнительные поля (уйдут в JSON как есть).
    """
    logger.log(level, message or event, extra={"event": event, **fields})
