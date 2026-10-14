"""Проверки доступа учителя к данным конкретного ученика.

Правило для учителя (не администратора) — «создал ученика ИЛИ он в моей группе»:

* доступ есть, если учитель создал учётную запись ученика
  (``User.created_by_id == teacher.id``);
* доступ есть, если ученик состоит хотя бы в одной группе учителя
  (``Group.teacher_id == teacher.id``).

Администратор имеет доступ к любому ученику.

Правило используется в аналитике и при просмотре попыток, чтобы учитель не мог
читать данные чужих учеников по прямому id (IDOR).
"""
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import Group, User, group_students


def is_admin(user: User) -> bool:
    """Есть ли у пользователя роль администратора."""
    return "admin" in [role.name for role in user.roles]


async def can_access_student(
    session: AsyncSession, current_user: User, student_id: uuid.UUID
) -> bool:
    """Может ли ``current_user`` видеть данные ученика ``student_id``.

    Ученику доступ к себе обычно проверяется отдельно (``student_id == current_user.id``),
    но и здесь он вернёт True, если ученик создан/состоит в группе самого пользователя.
    """
    if is_admin(current_user):
        return True

    if current_user.id == student_id:
        return True

    # 1. Ученик создан этим учителем.
    owned = await session.scalar(
        select(User.id).where(
            User.id == student_id,
            User.created_by_id == current_user.id,
        )
    )
    if owned is not None:
        return True

    # 2. Ученик состоит в одной из групп учителя.
    in_group = await session.scalar(
        select(group_students.c.student_id)
        .join(Group, Group.id == group_students.c.group_id)
        .where(
            group_students.c.student_id == student_id,
            Group.teacher_id == current_user.id,
        )
        .limit(1)
    )
    return in_group is not None
