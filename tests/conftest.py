"""
Общие фикстуры для тестов.

ВАЖНО: переменные окружения задаются ДО импорта приложения, чтобы
app.core.config.Settings собрался с тестовыми значениями.
Тесты работают с отдельной тестовой БД kege_test на том же Postgres
(поднимите docker-compose: `docker-compose up -d db`).
"""
import logging
import os

# ---------------------------------------------------------------- env (до импорта приложения!)
# Значения можно переопределить через TEST_* переменные; иначе берём из окружения
# (в контейнере POSTGRES_HOST=db), иначе — локальные значения по умолчанию.
os.environ.setdefault("SECRET_KEY", "test-secret-key-pytest-0123456789abcdef")
os.environ["POSTGRES_HOST"] = os.environ.get("TEST_POSTGRES_HOST") or os.environ.get("POSTGRES_HOST", "localhost")
os.environ["POSTGRES_PORT"] = os.environ.get("TEST_POSTGRES_PORT") or os.environ.get("POSTGRES_PORT", "5432")
os.environ["POSTGRES_USER"] = os.environ.get("TEST_POSTGRES_USER") or os.environ.get("POSTGRES_USER", "postgres")
os.environ["POSTGRES_PASSWORD"] = os.environ.get("TEST_POSTGRES_PASSWORD") or os.environ.get("POSTGRES_PASSWORD", "postgres")
os.environ["POSTGRES_DB"] = os.environ.get("TEST_POSTGRES_DB", "kege_test")

# Глушим SQL-эхо от SQLAlchemy в выводе pytest
logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)

# ----------------------------------------------------------------- импорты приложения
import asyncpg
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.main import app
from app.core.database import AsyncSessionLocal, engine
from app.core.login_throttle import ip_throttle, login_throttle
from app.core.security import get_password_hash
from app.models.models import Base, Role, Subject, User, UserSubject
from app.subjects import reset_profiles

# На Windows asyncpg несовместим с ProactorEventLoop — переключаемся на Selector.
import asyncio
import sys
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

TEST_DB = os.environ["POSTGRES_DB"]
ROLE_NAMES = ("admin", "teacher", "student")
# Справочник предметов повторяет миграцию f2a3b4c5d6e7 (тестовая схема
# создаётся через Base.metadata, а не alembic).
SUBJECTS = (
    ("informatics", "Информатика"),
    ("history", "История"),
    ("social_studies", "Обществознание"),
)


async def _ensure_test_db() -> None:
    """Создаёт тестовую БД, если её ещё нет (создание БД нельзя делать в транзакции)."""
    conn = await asyncpg.connect(
        user=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
        database="postgres",
        host=os.environ["POSTGRES_HOST"],
        port=int(os.environ["POSTGRES_PORT"]),
    )
    try:
        exists = await conn.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", TEST_DB)
        if not exists:
            await conn.execute(f'CREATE DATABASE "{TEST_DB}"')
    finally:
        await conn.close()


@pytest_asyncio.fixture(autouse=True)
async def reset_db():
    """
    Перед каждым тестом: чистая схема БД + базовые роли.
    Это гарантирует изоляцию тестов друг от друга.
    """
    # Сбрасываем пул соединений: каждый тест получает свой event loop,
    # и соединения из пула, созданные в предыдущем loop, невалидны.
    await engine.dispose()

    await _ensure_test_db()

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSessionLocal() as session:
        for name in ROLE_NAMES:
            session.add(Role(name=name))
        for code, name in SUBJECTS:
            session.add(Subject(code=code, name=name, is_active=True))
        await session.commit()

    # Реестр профилей — процессный кэш: между тестами возвращаем встроенные
    # профили, чтобы переопределения из предыдущего теста не протекали.
    reset_profiles()

    yield

    await engine.dispose()


@pytest_asyncio.fixture(autouse=True)
async def reset_login_throttle():
    """Изоляция счётчиков защиты от перебора между тестами."""
    login_throttle.clear()
    ip_throttle.clear()
    yield
    login_throttle.clear()
    ip_throttle.clear()


@pytest_asyncio.fixture
async def client():
    """HTTP-клиент, вызывающий FastAPI-приложение в том же процессе (без сети)."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


# ---------------------------------------------------------------- хелперы аутентификации

@pytest_asyncio.fixture
async def make_user():
    """Фабрика: создание пользователя с ролью напрямую в БД. Возвращает (username, password)."""
    async def _make(username: str, password: str, role_name: str) -> tuple[str, str]:
        async with AsyncSessionLocal() as session:
            role = (await session.execute(select(Role).where(Role.name == role_name))).scalar_one()
            user = User(username=username, password_hash=get_password_hash(password), is_active=True)
            user.roles.append(role)
            session.add(user)
            await session.flush()
            # Как и миграция, всем учителям выдаём информатику — обратная
            # совместимость существующих сценариев импорта и назначений.
            if role_name == "teacher":
                session.add(UserSubject(user_id=user.id, subject_code="informatics"))
            await session.commit()
        return username, password
    return _make


@pytest_asyncio.fixture
async def auth_headers(client):
    """Фабрика: логин через API и возврат заголовков Authorization."""
    async def _login(username: str, password: str) -> dict:
        resp = await client.post("/api/v1/auth/login", data={"username": username, "password": password})
        assert resp.status_code == 200, f"login failed: {resp.text}"
        return {"Authorization": f"Bearer {resp.json()['access_token']}"}
    return _login


@pytest_asyncio.fixture
async def admin_headers(make_user, auth_headers):
    u, p = await make_user("admin", "adminpass", "admin")
    return await auth_headers(u, p)


@pytest_asyncio.fixture
async def teacher_headers(make_user, auth_headers):
    u, p = await make_user("teacher", "teacherpass", "teacher")
    return await auth_headers(u, p)


@pytest_asyncio.fixture
async def teacher2_headers(make_user, auth_headers):
    u, p = await make_user("teacher2", "teacherpass", "teacher")
    return await auth_headers(u, p)


@pytest_asyncio.fixture
async def student_headers(make_user, auth_headers):
    u, p = await make_user("student", "studentpass", "student")
    return await auth_headers(u, p)


# ---------------------------------------------------------------- хелперы предметной области

async def get_user_id(username: str) -> str:
    """ID пользователя по username (для запросов вида /students/{student_id})."""
    async with AsyncSessionLocal() as session:
        user = (await session.execute(select(User).where(User.username == username))).scalar_one()
        return str(user.id)


async def create_group(client, headers, name="11 класс Информатика") -> int:
    """Создаёт группу и возвращает её id."""
    resp = await client.post("/api/v1/groups/", json={"name": name}, headers=headers)
    assert resp.status_code == 201, f"create group failed: {resp.status_code} {resp.text}"
    return resp.json()["id"]


async def get_group_invite_code(client, headers, group_id: int) -> str:
    """Возвращает invite_code группы."""
    resp = await client.get("/api/v1/groups/", headers=headers)
    assert resp.status_code == 200, resp.text
    for g in resp.json():
        if g["id"] == group_id:
            return g["invite_code"]
    raise AssertionError(f"group {group_id} not found in list")


async def create_assignment(client, headers, template_id: int, group_id: int) -> int:
    """Создаёт назначение теста на группу и возвращает его id."""
    resp = await client.post(
        "/api/v1/assignments/",
        json={"test_template_id": template_id, "group_id": group_id},
        headers=headers,
    )
    assert resp.status_code == 201, f"create assignment failed: {resp.status_code} {resp.text}"
    return resp.json()["id"]


# ---------------------------------------------------------------- мок импорта КИМ

# Фейковый ответ kompege.ru: 2 задания, у первого есть файл.
FAKE_TASKS = [
    {
        "taskId": 1001,
        "number": 1,
        "text": "<p>Задание 1</p>",
        "key": "42",
        "comment": "источник",
        "solution": "<p>решение 1</p>",
        "files": [{"url": "/files/a.ods", "name": "a.ods"}],
    },
    {
        "taskId": 1002,
        "number": 2,
        "text": "<p>Задание 2</p>",
        "key": "ABC",
        "comment": "источник",
        "solution": "<p>решение 2</p>",
        "files": [],
    },
]


@pytest_asyncio.fixture
async def seeded_variant(client, admin_headers, monkeypatch):
    """
    Мокает сетевой вызов kompege.ru и импортирует вариант через API.
    Возвращает dict с test_template_id и исходными задачами.
    """
    async def fake_fetch_kim_data(kim_number):
        return FAKE_TASKS

    monkeypatch.setattr("app.services.kege_importer.fetch_kim_variant", fake_fetch_kim_data)

    resp = await client.post("/api/v1/tasks/import/777?is_public=true", headers=admin_headers)
    assert resp.status_code == 201, resp.text
    return {"test_template_id": resp.json()["test_template_id"], "tasks": FAKE_TASKS}


@pytest_asyncio.fixture
async def enrolled_assignment(client, teacher_headers, student_headers, seeded_variant):
    """
    Полный сценарий: группа -> назначение -> ученик вступил в группу.
    Возвращает ids и исходные задачи.
    """
    group_id = await create_group(client, teacher_headers)
    assignment_id = await create_assignment(
        client, teacher_headers, seeded_variant["test_template_id"], group_id
    )

    lst = await client.get("/api/v1/groups/", headers=teacher_headers)
    code = next(g["invite_code"] for g in lst.json() if g["id"] == group_id)
    join = await client.post("/api/v1/groups/join", json={"invite_code": code}, headers=student_headers)
    assert join.status_code == 200, join.text

    return {
        "group_id": group_id,
        "assignment_id": assignment_id,
        "test_template_id": seeded_variant["test_template_id"],
        "tasks": seeded_variant["tasks"],
    }