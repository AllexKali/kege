"""Защита от перебора паролей на ``/api/v1/auth/login``."""
from app.core.login_throttle import LoginThrottle


# ---------------------------------------------------------------- юнит-тесты

def _throttle(max_attempts=3, window=60, lockout=120, clock=None):
    return LoginThrottle(
        max_attempts=max_attempts,
        window_seconds=window,
        lockout_seconds=lockout,
        clock=clock or (lambda: 0.0),
    )


def test_locks_after_max_attempts():
    throttle = _throttle()
    assert throttle.retry_after("u") == 0
    assert throttle.register_failure("u") == 0
    assert throttle.register_failure("u") == 0
    assert throttle.register_failure("u") > 0  # третья неудача — блокировка
    assert throttle.is_locked("u")


def test_unlocks_after_lockout():
    now = [1000.0]
    throttle = _throttle(lockout=120, clock=lambda: now[0])
    for _ in range(3):
        throttle.register_failure("u")
    assert throttle.is_locked("u")

    now[0] += 121  # срок блокировки истёк
    assert not throttle.is_locked("u")


def test_failures_outside_window_do_not_accumulate():
    now = [0.0]
    throttle = _throttle(window=10, clock=lambda: now[0])
    throttle.register_failure("u")
    throttle.register_failure("u")

    now[0] += 11  # обе попытки вышли за окно наблюдения
    assert throttle.register_failure("u") == 0
    assert not throttle.is_locked("u")


def test_reset_clears_state():
    throttle = _throttle()
    for _ in range(3):
        throttle.register_failure("u")
    throttle.reset("u")
    assert not throttle.is_locked("u")


def test_keys_are_independent():
    throttle = _throttle()
    for _ in range(3):
        throttle.register_failure("alice")
    assert throttle.is_locked("alice")
    assert not throttle.is_locked("bob")


# ---------------------------------------------------------------- API

async def test_login_locks_after_repeated_failures(client, make_user):
    await make_user("lockme", "correct-pass", "student")

    for _ in range(5):
        resp = await client.post(
            "/api/v1/auth/login",
            data={"username": "lockme", "password": "wrong-pass"},
        )
        assert resp.status_code == 401

    # даже с верным паролем вход пока заблокирован
    resp = await client.post(
        "/api/v1/auth/login",
        data={"username": "lockme", "password": "correct-pass"},
    )
    assert resp.status_code == 429
    assert int(resp.headers["Retry-After"]) > 0


async def test_successful_login_resets_counter(client, make_user):
    await make_user("resetme", "correct-pass", "teacher")

    for _ in range(4):
        resp = await client.post(
            "/api/v1/auth/login",
            data={"username": "resetme", "password": "wrong"},
        )
        assert resp.status_code == 401

    ok = await client.post(
        "/api/v1/auth/login",
        data={"username": "resetme", "password": "correct-pass"},
    )
    assert ok.status_code == 200

    # счётчик сброшен: снова можно ошибаться, не получая мгновенную блокировку
    for _ in range(4):
        resp = await client.post(
            "/api/v1/auth/login",
            data={"username": "resetme", "password": "wrong"},
        )
        assert resp.status_code == 401
