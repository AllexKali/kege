import asyncio
import sys
import os

sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from app.core.database import AsyncSessionLocal
from app.models.models import User, Role  # Проверьте пути к моделям, если они отличаются
from app.core.security import get_password_hash  # Функция хэширования пароля в FastAPI
from sqlalchemy import select

async def create_superuser():
    print("=== Создание первого суперпользователя ===")
    username = input("Введите логин администратора: ").strip()
    password = input("Введите пароль: ").strip()

    if not username or not password:
        print("Логин и пароль не могут быть пустыми!")
        return

    async with AsyncSessionLocal() as session:
        # Проверяем, нет ли уже такого пользователя
        result = await session.execute(select(User).where(User.username == username))
        existing_user = result.scalars().first()

        if existing_user:
            print(f"Пользователь с логином '{username}' уже существует!")
            return

        # Проверяем/создаем роли teacher и admin
        for role_name in ["teacher", "admin"]:
            role_result = await session.execute(select(Role).where(Role.name == role_name))
            role = role_result.scalars().first()
            if not role:
                print(f"Создаем роль '{role_name}' в базе данных...")
                role = Role(name=role_name)
                session.add(role)
        
        await session.commit()

        # Получаем роль teacher/admin для привязки
        role_result = await session.execute(select(Role).where(Role.name == "teacher"))
        teacher_role = role_result.scalars().first()

        # Создаем пользователя
        hashed_password = get_password_hash(password)
        new_user = User(
            username=username,
            password_hash=hashed_password,
            is_active=True
        )

        if teacher_role:
            new_user.roles.append(teacher_role)

        session.add(new_user)
        await session.commit()
        print(f"\n Успешно создан суперпользователь '{username}' с правами учителя/администратора!")

if __name__ == "__main__":
    asyncio.run(create_superuser())