"""Защита от перебора паролей на входе (``/api/v1/auth/login``).

Неудачные попытки копятся в памяти процесса. После ``max_attempts`` неудач за
``window_seconds`` ключ (логин или IP) блокируется на ``lockout_seconds``.
Успешный вход сбрасывает счётчик для логина.

Осознанные ограничения: состояние живёт в памяти одного процесса и не
переживает перезапуск. Если приложение запустят в несколько воркеров или
инстансов, понадобится общий стор (например, Redis).
"""
from __future__ import annotations

import time
from collections import defaultdict, deque
from typing import Callable

from starlette.requests import Request

from app.core.config import settings


class LoginThrottle:
    """Счётчик неудачных попыток входа с временной блокировкой."""

    def __init__(
        self,
        *,
        max_attempts: int,
        window_seconds: float,
        lockout_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self.lockout_seconds = lockout_seconds
        self._clock = clock
        self._failures: dict[str, deque[float]] = defaultdict(deque)
        self._locked_until: dict[str, float] = {}

    def retry_after(self, key: str) -> int:
        """Сколько секунд осталось до разблокировки (0 — не заблокирован)."""
        now = self._clock()
        until = self._locked_until.get(key, 0.0)
        if until > now:
            return int(until - now) + 1
        if until:
            # срок блокировки истёк — очищаем состояние ключа
            self._locked_until.pop(key, None)
            self._failures.pop(key, None)
        return 0

    def is_locked(self, key: str) -> bool:
        return self.retry_after(key) > 0

    def register_failure(self, key: str) -> int:
        """Фиксирует неудачу; возвращает секунды блокировки (0 — ещё не заблокирован)."""
        now = self._clock()
        window_start = now - self.window_seconds
        queue = self._failures[key]
        while queue and queue[0] < window_start:
            queue.popleft()
        queue.append(now)

        if len(queue) >= self.max_attempts:
            self._locked_until[key] = now + self.lockout_seconds
            queue.clear()
            return self.retry_after(key)
        return 0

    def reset(self, key: str) -> None:
        """Сбрасывает счётчик и блокировку ключа (например, после успешного входа)."""
        self._failures.pop(key, None)
        self._locked_until.pop(key, None)

    def clear(self) -> None:
        """Полностью очищает состояние (используется в тестах)."""
        self._failures.clear()
        self._locked_until.clear()


# Логин: блокируем конкретную учётную запись после нескольких неудач.
login_throttle = LoginThrottle(
    max_attempts=settings.LOGIN_MAX_ATTEMPTS,
    window_seconds=settings.LOGIN_WINDOW_SECONDS,
    lockout_seconds=settings.LOGIN_LOCKOUT_SECONDS,
)

# IP: более мягкий порог — за одним адресом/NAT может сидеть много учеников.
ip_throttle = LoginThrottle(
    max_attempts=settings.LOGIN_IP_MAX_ATTEMPTS,
    window_seconds=settings.LOGIN_WINDOW_SECONDS,
    lockout_seconds=settings.LOGIN_LOCKOUT_SECONDS,
)


def username_key(username: str) -> str:
    """Ключ блокировки по логину (регистр не важен)."""
    return f"user:{username.strip().lower()}"


def client_key(request: Request) -> str:
    """Ключ блокировки по IP клиента."""
    host = request.client.host if request.client else "unknown"
    return f"ip:{host}"
