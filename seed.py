"""
Скрипт первичной инициализации БД (идемпотентный).

Создаёт базовые роли (admin, teacher, student) и первого администратора,
если их ещё нет. Запуск:

    docker-compose exec web python seed.py
    # или локально:
    python seed.py
"""
import asyncio
import os

from sqlalchemy.future import select

from app.core.database import AsyncSessionLocal
from app.core.security import get_password_hash
from app.models.models import Role, User

DEFAULT_ROLES = ["admin", "teacher", "student"]

ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "admin123")


async def seed() -> None:
    async with AsyncSessionLocal() as session:
        # 1. Создаём роли
        created_roles = []
        for role_name in DEFAULT_ROLES:
            res = await session.execute(select(Role).where(Role.name == role_name))
            if not res.scalars().first():
                session.add(Role(name=role_name))
                created_roles.append(role_name)
        await session.commit()

        if created_roles:
            print(f"[SEED] Созданы роли: {', '.join(created_roles)}")
        else:
            print("[SEED] Роли уже существуют")

        # 2. Создаём первого администратора
        res = await session.execute(select(User).where(User.username == ADMIN_USERNAME))
        existing_admin = res.scalars().first()

        if existing_admin:
            print(f"[SEED] Пользователь '{ADMIN_USERNAME}' уже существует")
            return

        admin_role = (
            await session.execute(select(Role).where(Role.name == "admin"))
        ).scalars().first()

        admin = User(
            username=ADMIN_USERNAME,
            password_hash=get_password_hash(ADMIN_PASSWORD),
            is_active=True,
        )
        admin.roles.append(admin_role)
        session.add(admin)
        await session.commit()

        print(f"[SEED] Создан администратор: {ADMIN_USERNAME} / {ADMIN_PASSWORD}")
        print("[SEED] Смените пароль после первого входа!")


if __name__ == "__main__":
    asyncio.run(seed())
