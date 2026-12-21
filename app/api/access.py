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

from app.models.models import (
    Group,
    Subject,
    Task,
    TestAttempt,
    User,
    UserSubject,
    group_students,
)


def is_admin(user: User) -> bool:
    """Есть ли у пользователя роль администратора."""
    return "admin" in [role.name for role in user.roles]


async def teacher_subject_codes(session: AsyncSession, user: User) -> set[str]:
    """Коды предметов, назначенных пользователю.

    Администратору доступны все активные предметы. Учителю — только назначенные
    через ``user_subjects`` (даже если они деактивированы, чтобы можно было
    доработать существующие варианты; фильтрация по ``is_active`` — для новых).
    """
    if is_admin(user):
        rows = await session.execute(select(Subject.code).where(Subject.is_active.is_(True)))
        return set(rows.scalars().all())

    rows = await session.execute(
        select(UserSubject.subject_code).where(UserSubject.user_id == user.id)
    )
    return set(rows.scalars().all())


async def has_subject(session: AsyncSession, user: User, code: str) -> bool:
    """Доступен ли пользователю предмет ``code``.

    Администратору — любой существующий предмет; учителю — назначенный.
    """
    if is_admin(user):
        return True
    if not code:
        return False
    found = await session.scalar(
        select(UserSubject.id).where(
            UserSubject.user_id == user.id,
            UserSubject.subject_code == code,
        )
    )
    return found is not None


async def can_access_variant(
    session: AsyncSession, current_user: User, template
) -> bool:
    """Есть ли у пользователя доступ к варианту (шаблону теста).

    Администратор — любой вариант; учитель — общий или свой личный; ученик —
    вариант, по которому у него уже есть попытка прохождения. Используется для
    раздачи медиа и архивов (ТЗ, раздел 7).
    """
    roles = {role.name for role in current_user.roles}
    if "admin" in roles:
        return True
    if "teacher" in roles:
        return bool(template.is_public) or template.author_id == current_user.id
    if "student" in roles:
        attempt = await session.scalar(
            select(TestAttempt.id)
            .where(
                TestAttempt.test_template_id == template.id,
                TestAttempt.student_id == current_user.id,
            )
            .limit(1)
        )
        return attempt is not None
    return False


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


async def can_access_group(
    session: AsyncSession, current_user: User, group_id: int
) -> bool:
    """Может ли пользователь работать с группой ``group_id``.

    Администратор имеет доступ к любой группе; учитель — только к своим
    (``Group.teacher_id == current_user.id``). Используется кабинетом
    репетитора, чтобы не дать IDOR по чужому ``group_id``.
    """
    if is_admin(current_user):
        return True
    found = await session.scalar(
        select(Group.id).where(Group.id == group_id, Group.teacher_id == current_user.id)
    )
    return found is not None


def can_manage_stimulus(user: User, stimulus) -> bool:
    """Может ли ``user`` менять состав/содержимое общего условия ``stimulus``.

    Только автор группы или администратор: привязка/отвязка заданий меняет
    состав группы, поэтому чужие группы (в том числе общедоступные) править
    нельзя (ТЗ, раздел 8).
    """
    return is_admin(user) or (
        stimulus is not None and stimulus.author_id == user.id
    )


async def can_manage_task(
    session: AsyncSession, current_user: User, task: Task
) -> bool:
    """Может ли ``current_user`` удалять задание и менять его вложения.

    База знаний общая по предмету (ТЗ, раздел 8): учитель с доступом к предмету
    правит только свои собственные задания (``author_id`` равен его id).
    Задания других авторов и задания без автора (легаси/импорт, ТЗ, раздел 8)
    остаются за администратором: нахождение чужого задания в своём варианте или
    публичность варианта права на правку не даёт. Администратор — любое задание.
    Правило не обходит изоляцию предметов (ТЗ, разделы 4.2, 14, 16).
    """
    if is_admin(current_user):
        return True
    if task.author_id is None or task.author_id != current_user.id:
        return False
    return await has_subject(session, current_user, task.subject)


async def can_edit_task(
    session: AsyncSession, current_user: User, task: Task
) -> bool:
    """Может ли ``current_user`` менять содержимое задания (текст, ключ, рубрику).

    Дополнительно к :func:`can_manage_task` задания открытого банка ФИПИ
    (``external_guid``) — общий курируемый пул предмета: любой учитель с
    доступом к предмету может заполнить ответ и поправить условие, иначе
    импортированные администратором черновики было бы некому оживить.
    Удаление задания и вложения по-прежнему требует авторства
    (:func:`can_manage_task`).
    """
    if await can_manage_task(session, current_user, task):
        return True
    return bool(task.external_guid) and await has_subject(
        session, current_user, task.subject
    )
