from typing import Optional
import uuid
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import delete, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from app.core.business_log import log_event
from app.core.database import get_db
from app.core.security import generate_password, get_password_hash_async
from app.models.models import (
    Assignment,
    Group,
    Role,
    StudentProfile,
    Subject,
    TestAttempt,
    User,
    UserSubject,
    group_students,
    user_roles,
)
from app.schemas.user import (
    BulkCreateResponse,
    BulkCreateStudents,
    BulkCreatedItem,
    CreatedUserResponse,
    StudentCredentials,
    StudentCredentialsList,
    SubjectResponse,
    UserCreate,
    UserListResponse,
    UserResponse,
    UserSubjectsResponse,
    UserSubjectsUpdate,
    UserUpdate,
)
from app.api.deps import require_role

router = APIRouter(prefix="/api/v1/users", tags=["Users"])


async def _subjects_by_user(
    session: AsyncSession, user_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[str]]:
    """Предметы пользователей: {user_id: [код, ...]} (для колонки «Предметы»)."""
    if not user_ids:
        return {}
    rows = (
        await session.execute(
            select(UserSubject.user_id, UserSubject.subject_code)
            .where(UserSubject.user_id.in_(user_ids))
            .order_by(UserSubject.subject_code)
        )
    ).all()
    result: dict[uuid.UUID, list[str]] = {}
    for user_id, code in rows:
        result.setdefault(user_id, []).append(code)
    return result


async def _validate_subject_codes(session: AsyncSession, codes: list[str]) -> list[str]:
    """Проверяет существование кодов предметов; возвращает нормализованный список."""
    unique = list(dict.fromkeys(codes))
    if not unique:
        return []
    found = set(
        (
            await session.execute(select(Subject.code).where(Subject.code.in_(unique)))
        ).scalars().all()
    )
    unknown = [code for code in unique if code not in found]
    if unknown:
        raise HTTPException(
            status_code=400,
            detail=f"Неизвестные предметы: {', '.join(unknown)}",
        )
    return unique


@router.get("/", response_model=UserListResponse)
async def list_users(
    role: Optional[str] = Query(None, description="Фильтр по роли: student / teacher / admin"),
    search: Optional[str] = Query(None, description="Поиск по логину (подстрока)"),
    limit: int = Query(50, ge=1, le=200, description="Сколько записей вернуть"),
    offset: int = Query(0, ge=0, description="Смещение для пагинации"),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),  # Список видят учителя и админы
):
    """
    Список пользователей с фильтрами и пагинацией.

    Примеры:
    - `GET /api/v1/users/` — все пользователи
    - `GET /api/v1/users/?role=student` — только ученики
    - `GET /api/v1/users/?search=iv&limit=20&offset=0` — поиск по логину
    """
    base = select(User)
    # Учитель видит только созданных им пользователей; администратор — всех.
    if not _is_admin(current_user):
        base = base.where(User.created_by_id == current_user.id)
    if role:
        base = base.join(User.roles).where(Role.name == role)
    if search:
        base = base.where(User.username.ilike(f"%{search}%"))

    # Общее количество подходящих записей (до пагинации)
    total = (
        await session.execute(select(func.count()).select_from(base.subquery()))
    ).scalar_one()

    stmt = (
        base.options(selectinload(User.roles))
        .order_by(User.username)
        .limit(limit)
        .offset(offset)
    )
    result = await session.execute(stmt)
    users = result.scalars().all()

    subjects_map = await _subjects_by_user(session, [u.id for u in users])
    items = [
        UserResponse.model_validate(u).model_copy(update={"subjects": subjects_map.get(u.id, [])})
        for u in users
    ]

    return UserListResponse(total=total, items=items)


@router.get("/credentials", response_model=StudentCredentialsList)
async def list_student_credentials(
    group_id: Optional[int] = Query(None, description="Ограничить учениками конкретной группы"),
    search: Optional[str] = Query(None, description="Поиск по логину (подстрока)"),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """
    Список логинов созданных учеников (для выдачи логинов и сброса паролей).

    Пароли в открытом виде не хранятся: `must_change_password` показывает, что пароль
    выдал учитель и ученик ещё не сменил его сам. Новый пароль выдаётся один раз —
    в ответе на создание ученика или на `PATCH /api/v1/users/{id}` (сброс).
    Если `group_id` указан — возвращаются только ученики этой группы
    (при этом проверяется, что группа принадлежит вызывающему учителю).
    """
    stmt = select(User).join(user_roles, user_roles.c.user_id == User.id).join(
        Role, Role.id == user_roles.c.role_id
    ).where(Role.name == "student").options(
        selectinload(User.roles),
        selectinload(User.student_profile).selectinload(StudentProfile.source),
        selectinload(User.student_profile).selectinload(StudentProfile.private_group),
    )

    # Учитель видит логины и пароли только созданных им учеников.
    if not _is_admin(current_user):
        stmt = stmt.where(User.created_by_id == current_user.id)

    if group_id is not None:
        group = (await session.execute(select(Group).where(Group.id == group_id))).scalar_one_or_none()
        if not group:
            raise HTTPException(status_code=404, detail="Группа не найдена")
        if group.teacher_id != current_user.id and not _is_admin(current_user):
            raise HTTPException(status_code=403, detail="Вы не можете управлять чужой группой")
        stmt = stmt.join(group_students, group_students.c.student_id == User.id).where(
            group_students.c.group_id == group_id
        )

    if search:
        stmt = stmt.where(User.username.ilike(f"%{search}%"))

    users = (await session.execute(stmt.order_by(User.username))).scalars().unique().all()
    items = []
    for u in users:
        profile = u.student_profile
        items.append(
            StudentCredentials(
                id=u.id,
                username=u.username,
                is_active=u.is_active,
                must_change_password=u.must_change_password,
                category=profile.category if profile else "regular",
                payment_type=profile.payment_type if profile else None,
                source_name=(
                    profile.source.name
                    if profile and profile.source
                    else None
                ),
                private_group_id=profile.private_group_id if profile else None,
            )
        )
    return StudentCredentialsList(total=len(items), items=items)


@router.get("/{user_id}", response_model=UserResponse)
async def get_user(
    user_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Карточка пользователя по ID."""
    stmt = select(User).options(selectinload(User.roles)).where(User.id == user_id)
    result = await session.execute(stmt)
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    # Учитель видит только себя и созданных им учеников; администратор — всех.
    if (
        not _is_admin(current_user)
        and user.id != current_user.id
        and user.created_by_id != current_user.id
    ):
        raise HTTPException(
            status_code=403, detail="Учитель может просматривать только созданных им учеников"
        )
    return user


def _policy_kwargs(policy) -> dict:
    """Преобразует PasswordPolicy в именованные аргументы generate_password()."""
    if policy is None:
        return {}
    return {
        "length": policy.length,
        "digits": policy.digits,
        "lowercase": policy.lowercase,
        "uppercase": policy.uppercase,
        "symbols": policy.symbols,
    }


def _resolve_password(explicit, generate: bool, policy) -> str:
    """Возвращает пароль в открытом виде: заданный явно или сгенерированный."""
    if explicit:
        return explicit
    if generate:
        return generate_password(**_policy_kwargs(policy))
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Укажите пароль или включите generate_password=true",
    )


def _created_response(user: User, password: str) -> CreatedUserResponse:
    return CreatedUserResponse(
        id=user.id,
        username=user.username,
        is_active=user.is_active,
        roles=user.roles,
        password=password,
    )


@router.post("/", response_model=CreatedUserResponse, status_code=status.HTTP_201_CREATED)
async def create_user(
    user_in: UserCreate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher"))
):
    """
    Создание нового пользователя.

    Пароль можно задать вручную (`password`) или попросить сгенерировать
    (`generate_password` + `password_policy` с критериями).

    Политика ролей (самостоятельной регистрации в системе НЕТ):
    - учитель регистрирует только учеников (`student`);
    - супер-администратор (`admin`) — учеников и учителей (`teacher`).
    """
    caller_roles = {role.name for role in current_user.roles}
    is_admin = "admin" in caller_roles

    # Учитель не имеет права создавать учителей и администраторов
    if user_in.role != "student" and not is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Только супер-администратор может регистрировать учителей",
        )

    plain_password = _resolve_password(user_in.password, user_in.generate_password, user_in.password_policy)

    # Проверяем, существует ли уже такой юзернейм
    existing_user = await session.execute(select(User).where(User.username == user_in.username))
    if existing_user.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="Пользователь с таким именем уже существует")

    # Ищем запрашиваемую роль в базе (например, 'student')
    role_result = await session.execute(select(Role).where(Role.name == user_in.role))
    role = role_result.scalar_one_or_none()
    if not role:
        raise HTTPException(status_code=400, detail=f"Роль '{user_in.role}' не найдена в системе")

    # Предметы учителя проверяем заранее, до создания пользователя.
    # Если не заданы — по умолчанию выдаём информатику (обратная совместимость).
    subject_codes: list[str] = []
    if user_in.role == "teacher":
        if user_in.subjects is None:
            subject_codes = ["informatics"]
        else:
            subject_codes = await _validate_subject_codes(session, user_in.subjects)

    # Создаём пользователя. Пароль возвращается в ответе один раз (в базе — только хеш);
    # must_change_password подсказывает ученику сменить выданный пароль.
    new_user = User(
        username=user_in.username,
        password_hash=await get_password_hash_async(plain_password),
        must_change_password=True,
        created_by_id=current_user.id,
        is_active=True
    )
    new_user.roles.append(role)

    session.add(new_user)
    await session.flush()  # получаем user.id

    for code in subject_codes:
        session.add(
            UserSubject(user_id=new_user.id, subject_code=code, assigned_by=current_user.id)
        )

    await session.commit()

    # Перезагружаем пользователя вместе с ролями, чтобы сериализация ответа
    # не вызвала ленивую загрузку (MissingGreenlet) в async-контексте.
    reload_stmt = select(User).options(selectinload(User.roles)).where(User.id == new_user.id)
    reload_res = await session.execute(reload_stmt)
    return _created_response(reload_res.scalar_one(), plain_password)


@router.post("/bulk", response_model=BulkCreateResponse, status_code=status.HTTP_201_CREATED)
async def bulk_create_students(
    data: BulkCreateStudents,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """
    Массовое создание учеников (или других ролей — только супер-админ).

    Пароль для каждого берётся из запроса, иначе генерируется по `password_policy`.
    Возвращает список логинов и паролей, чтобы учитель мог их раздать.
    """
    is_admin = _is_admin(current_user)
    if data.role != "student" and not is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Только супер-администратор может регистрировать учителей",
        )

    role = (await session.execute(select(Role).where(Role.name == data.role))).scalar_one_or_none()
    if not role:
        raise HTTPException(status_code=400, detail=f"Роль '{data.role}' не найдена в системе")

    # Все логины должны быть уникальны и не заняты
    usernames = [s.username for s in data.students]
    if len(set(usernames)) != len(usernames):
        raise HTTPException(status_code=400, detail="Список содержит повторяющиеся логины")

    taken = (
        await session.execute(select(User.username).where(User.username.in_(usernames)))
    ).scalars().all()
    if taken:
        raise HTTPException(
            status_code=400,
            detail=f"Логины уже заняты: {', '.join(sorted(taken))}",
        )

    created: list[BulkCreatedItem] = []
    for entry in data.students:
        plain_password = _resolve_password(entry.password, data.generate_password, data.password_policy)
        user = User(
            username=entry.username,
            password_hash=await get_password_hash_async(plain_password),
            must_change_password=True,
            created_by_id=current_user.id,
            is_active=True,
        )
        user.roles.append(role)
        session.add(user)
        await session.flush()  # получаем user.id до commit
        created.append(
            BulkCreatedItem(id=user.id, username=user.username, role=data.role, password=plain_password)
        )

    await session.commit()
    return BulkCreateResponse(created_count=len(created), items=created)


# ------------------------------------------------------------- управление пользователем


async def _count_active_admins(session: AsyncSession, exclude_id: Optional[uuid.UUID] = None) -> int:
    """Количество активных супер-администраторов (чтобы не потерять последнего)."""
    stmt = (
        select(func.count())
        .select_from(User)
        .join(user_roles, user_roles.c.user_id == User.id)
        .join(Role, Role.id == user_roles.c.role_id)
        .where(Role.name == "admin", User.is_active.is_(True))
    )
    if exclude_id is not None:
        stmt = stmt.where(User.id != exclude_id)
    return (await session.execute(stmt)).scalar_one()


def _is_admin(user: User) -> bool:
    return any(role.name == "admin" for role in user.roles)


def _is_staff(user: User) -> bool:
    return any(role.name in ("teacher", "admin") for role in user.roles)


@router.patch("/{user_id}", response_model=UserResponse)
async def update_user(
    user_id: uuid.UUID,
    data: UserUpdate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """
    Редактирование пользователя: смена логина, роли, активация/блокировка, сброс пароля.

    Права:
    - учитель может управлять только учениками и не может выдать роль teacher/admin;
    - супер-администратор управляет всеми, но не может разжаловать/заблокировать себя,
      если он последний активный админ.
    """
    target = (
        await session.execute(select(User).options(selectinload(User.roles)).where(User.id == user_id))
    ).scalar_one_or_none()
    if not target:
        raise HTTPException(status_code=404, detail="Пользователь не найден")

    admin = _is_admin(current_user)

    # Учитель управляет только созданными им учениками.
    if not admin and target.created_by_id != current_user.id:
        raise HTTPException(status_code=403, detail="Учитель может управлять только созданными им учениками")

    # Учитель не имеет доступа к учителям и администраторам
    if not admin and _is_staff(target):
        raise HTTPException(status_code=403, detail="Учитель может управлять только учениками")

    # Смена логина (только администратор)
    if data.username is not None and data.username.strip() != target.username:
        if not admin:
            raise HTTPException(status_code=403, detail="Только администратор может изменять логин")
        new_username = data.username.strip()
        if not new_username:
            raise HTTPException(status_code=400, detail="Логин не может быть пустым")
        exists = await session.execute(
            select(User).where(User.username == new_username, User.id != target.id)
        )
        if exists.scalar_one_or_none():
            raise HTTPException(status_code=400, detail="Пользователь с таким именем уже существует")
        target.username = new_username

    # Только супер-админ может назначать роли teacher/admin
    if data.role is not None:
        if not admin and data.role != "student":
            raise HTTPException(status_code=403, detail="Только супер-администратор может выдавать роли teacher/admin")
        new_role = (await session.execute(select(Role).where(Role.name == data.role))).scalar_one_or_none()
        if not new_role:
            raise HTTPException(status_code=400, detail=f"Роль '{data.role}' не найдена в системе")

    # Защита от потери последнего администратора
    loses_admin = ("admin" in {r.name for r in target.roles}) and (
        (data.role is not None and data.role != "admin") or data.is_active is False
    )
    if loses_admin and await _count_active_admins(session, exclude_id=target.id) == 0:
        raise HTTPException(status_code=400, detail="Нельзя разжаловать или заблокировать последнего супер-администратора")

    if data.role is not None:
        target.roles = [new_role]
    if data.is_active is not None:
        target.is_active = data.is_active
    if data.password is not None:
        target.password_hash = await get_password_hash_async(data.password)
        # Учитель/админ задал новый пароль — ученику следует сменить его при входе
        target.must_change_password = True

    await session.commit()

    reload_res = await session.execute(
        select(User).options(selectinload(User.roles)).where(User.id == target.id)
    )
    return reload_res.scalar_one()


@router.delete("/{user_id}")
async def delete_user(
    user_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """
    Удаление или блокировка пользователя.

    Если у пользователя нет истории (попыток, назначений, своих групп) — он удаляется.
    Если история есть, аккаунт нельзя удалить без потери данных, поэтому он блокируется
    (`is_active=False`), а членство в группах снимается.
    """
    target = (
        await session.execute(select(User).options(selectinload(User.roles)).where(User.id == user_id))
    ).scalar_one_or_none()
    if not target:
        raise HTTPException(status_code=404, detail="Пользователь не найден")

    if target.id == current_user.id:
        raise HTTPException(status_code=400, detail="Нельзя удалить самого себя")

    admin = _is_admin(current_user)

    # Учитель удаляет только созданных им учеников.
    if not admin and target.created_by_id != current_user.id:
        raise HTTPException(status_code=403, detail="Учитель может удалять только созданных им учеников")

    if not admin and _is_staff(target):
        raise HTTPException(status_code=403, detail="Учитель может удалять только учеников")

    if "admin" in {r.name for r in target.roles} and await _count_active_admins(session, exclude_id=target.id) == 0:
        raise HTTPException(status_code=400, detail="Нельзя удалить последнего супер-администратора")

    # Считаем «следы» пользователя — из-за них возможно только блокирование
    attempts = (await session.execute(
        select(func.count()).select_from(TestAttempt).where(TestAttempt.student_id == target.id)
    )).scalar_one()
    authored_assignments = (await session.execute(
        select(func.count()).select_from(Assignment).where(Assignment.assigned_by == target.id)
    )).scalar_one()
    targeted_assignments = (await session.execute(
        select(func.count()).select_from(Assignment).where(Assignment.student_id == target.id)
    )).scalar_one()
    owned_groups = (await session.execute(
        select(func.count()).select_from(Group).where(Group.teacher_id == target.id)
    )).scalar_one()

    # В любом случае снимаем членство в группах
    await session.execute(delete(group_students).where(group_students.c.student_id == target.id))

    if attempts or authored_assignments or targeted_assignments or owned_groups:
        target.is_active = False
        await session.commit()
        return {
            "message": "У пользователя есть история — аккаунт заблокирован, а не удалён",
            "deleted": False,
            "is_active": False,
        }

    # Безопасное полное удаление
    await session.execute(delete(user_roles).where(user_roles.c.user_id == target.id))
    await session.execute(delete(User).where(User.id == target.id))
    await session.commit()
    return {"message": "Пользователь удалён", "deleted": True, "is_active": False}


# ------------------------------------------------------------- предметы учителя


async def _load_teacher_or_404(
    session: AsyncSession, user_id: uuid.UUID
) -> User:
    """Находит пользователя и проверяет, что он учитель (предметы — только учителям)."""
    target = (
        await session.execute(
            select(User).options(selectinload(User.roles)).where(User.id == user_id)
        )
    ).scalar_one_or_none()
    if not target:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    if not _is_staff(target):
        raise HTTPException(status_code=400, detail="Предметы назначаются только учителям")
    if _is_admin(target):
        raise HTTPException(
            status_code=400,
            detail="Администратору доступны все предметы — назначать их не нужно",
        )
    return target


@router.get("/{user_id}/subjects", response_model=UserSubjectsResponse)
async def get_user_subjects(
    user_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("admin")),
):
    """Список предметов учителя (только администратор)."""
    target = await _load_teacher_or_404(session, user_id)
    codes = (
        await session.execute(
            select(UserSubject.subject_code)
            .where(UserSubject.user_id == target.id)
            .order_by(UserSubject.subject_code)
        )
    ).scalars().all()
    return UserSubjectsResponse(user_id=target.id, subjects=list(codes))


@router.put("/{user_id}/subjects", response_model=UserSubjectsResponse)
async def set_user_subjects(
    user_id: uuid.UUID,
    payload: UserSubjectsUpdate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("admin")),
):
    """Заменяет набор предметов учителя (только администратор).

    Отзыв предмета не удаляет данные: варианты, назначения и попытки сохраняются,
    но создавать новое по этому предмету учитель больше не сможет (ТЗ, раздел 4.4).
    """
    target = await _load_teacher_or_404(session, user_id)
    codes = await _validate_subject_codes(session, payload.subjects)

    await session.execute(delete(UserSubject).where(UserSubject.user_id == target.id))
    for code in codes:
        session.add(
            UserSubject(user_id=target.id, subject_code=code, assigned_by=current_user.id)
        )
    await session.commit()

    # Бизнес-событие для Grafana: смена набора предметов учителя (Этап 1).
    log_event(
        "teacher_subjects_changed",
        "изменён набор предметов учителя",
        username=current_user.username,
        target_username=target.username,
        subjects=",".join(codes),
    )
    return UserSubjectsResponse(user_id=target.id, subjects=codes)