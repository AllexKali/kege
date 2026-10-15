"""Тесты ручного создания администратора (``create_superuser``).

Раньше скрипт выдавал роль ``teacher`` вместо ``admin`` — эти тесты фиксируют
правильное поведение и идемпотентность.
"""
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.database import AsyncSessionLocal
from app.models.models import Role, User
from create_superuser import create_admin, ensure_roles


async def _roles_of(username: str) -> set[str]:
    async with AsyncSessionLocal() as session:
        user = (
            await session.execute(
                select(User).options(selectinload(User.roles)).where(User.username == username)
            )
        ).scalar_one()
        return {role.name for role in user.roles}


async def test_create_admin_assigns_admin_role():
    assert await create_admin("rootadmin", "strong-pass-123") is True
    assert await _roles_of("rootadmin") == {"admin"}


async def test_create_admin_is_idempotent():
    assert await create_admin("rootadmin", "strong-pass-123") is True
    # повторный вызов не создаёт дубликат и не перезаписывает пароль
    assert await create_admin("rootadmin", "another-pass") is False
    assert await _roles_of("rootadmin") == {"admin"}


async def test_ensure_roles_restores_missing_roles():
    async with AsyncSessionLocal() as session:
        teacher = (
            await session.execute(select(Role).where(Role.name == "teacher"))
        ).scalar_one()
        await session.delete(teacher)
        await session.commit()

        created = await ensure_roles(session)

    assert "teacher" in created
