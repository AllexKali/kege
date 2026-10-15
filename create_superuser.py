"""Ручное создание администратора (интерактивно).

Обычно этот скрипт не нужен: ``seed.py`` создаёт администратора идемпотентно,
а логин/пароль можно задать переменными ``ADMIN_USERNAME`` / ``ADMIN_PASSWORD``.
Этот скрипт — для случая, когда пароль нужно ввести в консоли руками:

    docker compose exec -T web python create_superuser.py
    # или локально из корня репозитория:
    python create_superuser.py

Раньше скрипт по ошибке выдавал только роль ``teacher`` — теперь создаёт
настоящего администратора (роль ``admin``) и заводит отсутствующие базовые роли.
"""
import asyncio
import os
import sys

from sqlalchemy import select

sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from app.core.database import AsyncSessionLocal  # noqa: E402
from app.core.security import get_password_hash  # noqa: E402
from app.models.models import Role, User  # noqa: E402

DEFAULT_ROLES = ["admin", "teacher", "student"]


async def ensure_roles(session) -> list[str]:
    """Создаёт отсутствующие базовые роли. Возвращает список созданных."""
    created: list[str] = []
    for name in DEFAULT_ROLES:
        exists = (await session.execute(select(Role).where(Role.name == name))).scalars().first()
        if not exists:
            session.add(Role(name=name))
            created.append(name)
    await session.commit()
    return created


async def create_admin(username: str, password: str) -> bool:
    """Создаёт администратора с ролью ``admin``.

    Возвращает ``False``, если пользователь с таким логином уже существует.
    """
    async with AsyncSessionLocal() as session:
        await ensure_roles(session)

        existing = (
            await session.execute(select(User).where(User.username == username))
        ).scalars().first()
        if existing:
            return False

        admin_role = (
            await session.execute(select(Role).where(Role.name == "admin"))
        ).scalars().first()

        user = User(
            username=username,
            password_hash=get_password_hash(password),
            is_active=True,
        )
        user.roles.append(admin_role)
        session.add(user)
        await session.commit()
        return True


async def main() -> None:
    print("=== Создание администратора ===")
    username = input("Введите логин администратора: ").strip()
    password = input("Введите пароль: ").strip()

    if not username or not password:
        print("Логин и пароль не могут быть пустыми!")
        return

    if await create_admin(username, password):
        print(f"Создан администратор '{username}' (роль admin).")
    else:
        print(f"Пользователь с логином '{username}' уже существует!")


if __name__ == "__main__":
    asyncio.run(main())
