import uuid
from datetime import date, datetime
from typing import List, Optional
from enum import Enum as PyEnum

from sqlalchemy import (
    String, Text, Integer, BigInteger, Boolean, Date, DateTime, ForeignKey, Enum, Float, Numeric,
    Table, Column, CheckConstraint, ForeignKeyConstraint, UniqueConstraint, Index, func, text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.dialects.postgresql import UUID, JSONB


class Base(DeclarativeBase):
    pass


# ----------------------------------------------------------------------
# 1. ПОЛЬЗОВАТЕЛИ И РОЛИ (RBAC без ПДн)
# ----------------------------------------------------------------------

# Таблица связи Пользователи <-> Роли (M2M)
user_roles = Table(
    "user_roles",
    Base.metadata,
    Column("user_id", UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("role_id", Integer, ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True),
)


class Role(Base):
    __tablename__ = "roles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)  # 'admin', 'teacher', 'student'

    users: Mapped[List["User"]] = relationship("User", secondary=user_roles, back_populates="roles")


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    username: Mapped[str] = mapped_column(String(100), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    # Пароли в открытом виде не хранятся — только bcrypt-хеш (password_hash).
    # Флаг означает: пароль выдал учитель, ученик ещё не сменил его сам.
    # Сбрасывается, когда ученик меняет пароль через /auth/change-password.
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Кто создал учётную запись (учитель). Учитель видит и управляет только
    # созданными им учениками; администратор — всеми.
    created_by_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)

    roles: Mapped[List[Role]] = relationship(Role, secondary=user_roles, back_populates="users")
    managed_groups: Mapped[List["Group"]] = relationship("Group", back_populates="teacher")
    groups: Mapped[List["Group"]] = relationship("Group", secondary="group_students", back_populates="students")
    student_profile: Mapped[Optional["StudentProfile"]] = relationship(
        "StudentProfile", back_populates="student", uselist=False, cascade="all, delete-orphan"
    )


class Notification(Base):
    """Уведомление пользователя о результате проверки или ответе учителя."""

    __tablename__ = "notifications"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    body: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    entity_type: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    entity_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    read_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, nullable=False, index=True
    )


# ----------------------------------------------------------------------
# 1b. ПРЕДМЕТЫ И ПРЕДМЕТЫ УЧИТЕЛЯ
#
# Профили предметов (структура экзамена, стратегии проверки) живут в коде
# (app/subjects/). В БД — только справочник subjects и назначение предметов
# учителям (user_subjects). Администратору доступны все предметы без записей
# в user_subjects.
# ----------------------------------------------------------------------

class Subject(Base):
    """Справочник предметов (код, название, признак активности)."""

    __tablename__ = "subjects"

    code: Mapped[str] = mapped_column(String(50), primary_key=True)  # 'informatics' / 'history' / ...
    name: Mapped[str] = mapped_column(String(100), nullable=False)   # 'Информатика', 'История', ...
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true", nullable=False)


class SubjectProfileRecord(Base):
    """Профиль предмета, созданного администратором (структура экзамена в БД).

    Встроенные предметы (информатика, история, обществознание) описаны в коде
    (``app.subjects``). Для новых предметов структура хранится здесь: части,
    максимумы и список номеров заданий. При старте приложения записи
    регистрируются в общем реестре профилей.
    """

    __tablename__ = "subject_profiles"

    code: Mapped[str] = mapped_column(
        String(50), ForeignKey("subjects.code", ondelete="CASCADE"), primary_key=True
    )
    part1_max: Mapped[float] = mapped_column(Float, default=0, server_default="0", nullable=False)
    part2_max: Mapped[float] = mapped_column(Float, default=0, server_default="0", nullable=False)
    default_source: Mapped[str] = mapped_column(
        String(16), default="manual", server_default="manual", nullable=False
    )
    manual_review: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    # [{"exam_number": 1, "part": 1, "max_score": 2, "answer_types": ["text"], "group": null}]
    task_specs: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    subject: Mapped["Subject"] = relationship("Subject", lazy="joined")


class SubjectTaskSetting(Base):
    """Переопределение максимума баллов за номер задания (администратор).

    Хранится отдельно от профиля, чтобы встроенные профили в коде оставались
    значениями по умолчанию. Если записи нет — действует ``TaskSpec.max_score``
    профиля; если есть — значение переопределяет его для новых и существующих
    заданий этого номера.
    """

    __tablename__ = "subject_task_settings"
    __table_args__ = (
        UniqueConstraint(
            "subject", "exam_number",
            name="uq_subject_task_settings_subject_exam_number",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    subject: Mapped[str] = mapped_column(
        String(50), ForeignKey("subjects.code", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    exam_number: Mapped[int] = mapped_column(Integer, nullable=False)
    max_score: Mapped[float] = mapped_column(Float, nullable=False)


class UserSubject(Base):
    """Предмет, назначенный учителю администратором.

    Ученикам предметы не назначаются — их доступ определяется назначениями
    вариантов. Отзыв предмета (удаление записи) не удаляет данные: варианты,
    назначения и попытки сохраняются, но создавать новое по предмету нельзя.
    """

    __tablename__ = "user_subjects"
    __table_args__ = (
        UniqueConstraint("user_id", "subject_code", name="uq_user_subjects_user_subject"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    subject_code: Mapped[str] = mapped_column(
        String(50), ForeignKey("subjects.code", ondelete="CASCADE"), nullable=False, index=True
    )
    # Кто назначил предмет (администратор).
    assigned_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    assigned_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


# ----------------------------------------------------------------------
# 2. УЧЕБНЫЕ ГРУППЫ
# ----------------------------------------------------------------------

group_students = Table(
    "group_students",
    Base.metadata,
    Column("group_id", Integer, ForeignKey("groups.id", ondelete="CASCADE"), primary_key=True),
    Column("student_id", UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("joined_at", DateTime, default=datetime.utcnow, nullable=False),
)


class Group(Base):
    __tablename__ = "groups"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    teacher_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    invite_code: Mapped[str] = mapped_column(String(20), unique=True, index=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)

    teacher: Mapped[User] = relationship(User, back_populates="managed_groups")
    students: Mapped[List[User]] = relationship(User, secondary=group_students, back_populates="groups")


# ----------------------------------------------------------------------
# 2b. КАБИНЕТ РЕПЕТИТОРА: ИСТОЧНИКИ И ПРОФИЛЬ УЧЕНИКА
# ----------------------------------------------------------------------

class StudentSource(Base):
    """Источник, откуда ученик пришёл к преподавателю.

    Учитель ведёт свой список источников (школа, рекомендация, площадка),
    администратор может создавать общие источники. Удаление источника не
    удаляет профиль ученика — ссылка просто обнуляется.
    """

    __tablename__ = "student_sources"
    __table_args__ = (
        UniqueConstraint("created_by_id", "name", name="uq_student_sources_owner_name"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # NULL — общий источник, созданный администратором и видимый всем учителям.
    created_by_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)

    creator: Mapped[Optional[User]] = relationship("User")


class StudentProfile(Base):
    """Профиль ученика в кабинете репетитора (one-to-one с ``users``).

    ``category``:
    - ``regular`` — «мой студент» (например, занимается в группе/на курсе);
    - ``private`` — частный ученик.

    Для частного ученика дополнительно хранятся основание занятий и формат
    оплаты: за занятие, абонемент или участие в группе частных учеников.
    """

    __tablename__ = "student_profiles"

    student_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    source_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("student_sources.id", ondelete="SET NULL"), nullable=True, index=True
    )
    source_note: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    category: Mapped[str] = mapped_column(
        String(16), default="regular", server_default="regular", nullable=False
    )
    private_basis: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    payment_type: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    payment_note: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    private_group_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("groups.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    student: Mapped[User] = relationship("User", back_populates="student_profile")
    source: Mapped[Optional[StudentSource]] = relationship("StudentSource")
    private_group: Mapped[Optional[Group]] = relationship("Group")


# ----------------------------------------------------------------------
# 3. БАНК ЗАДАЧ И ФАЙЛЫ 
# ----------------------------------------------------------------------

class Task(Base):
    __tablename__ = "tasks"
    # Задачи 19, 20, 21 в КИМ идут под одним taskId, но имеют разные условия и
    # ответы (ответы 20 и 21 лежат в subTask задачи 19). Поэтому taskId в отрыве
    # от номера НЕ уникален — уникальна пара (taskId, номер КЕГЭ).
    # Для заданий, созданных вручную (конструктор), external_task_id пуст —
    # NULL-значения в уникальном ограничении Postgres не конфликтуют.
    # (id, subject) нужен как цель для составного FK из test_template_tasks.
    __table_args__ = (
        UniqueConstraint("external_task_id", "number", name="uq_tasks_external_task_id_number"),
        UniqueConstraint("id", "subject", name="uq_tasks_id_subject"),
        UniqueConstraint("kb_number", "subject", name="uq_tasks_kb_number_subject"),
        # Стабильный идентификатор задания из внешнего банка (например,
        # GUID ФИПИ). Уникален внутри предмета и нужен, чтобы повторный импорт
        # переиспользовал задание из базы знаний, а не создавал дубль.
        UniqueConstraint("subject", "external_guid", name="uq_tasks_subject_external_guid"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    external_task_id: Mapped[Optional[int]] = mapped_column(Integer, index=True, nullable=True)  # taskId из JSON (kompege); None для ручных заданий
    # GUID задания во внешнем банке (ФИПИ): ключ дедупликации импорта.
    external_guid: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    number: Mapped[int] = mapped_column(Integer, index=True, nullable=False)                 # Номер КЕГЭ (1-27)
    # Порядковый номер задания в базе знаний (ТЗ, раздел 8): «№17» рядом с
    # номером КЕГЭ. Уникален внутри предмета; присваивается при создании.
    kb_number: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)                                   # HTML условие
    key: Mapped[str] = mapped_column(String(255), nullable=False)                            # Правильный ответ
    comment: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)               # Автор / Источник
    difficulty: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    solve_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)                   # Авторское решение
    is_hidden: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Опубликовано ли задание. Импортированные задания без ответов остаются
    # черновиками: их нельзя включить в опубликованный вариант, пока учитель
    # не заполнит ключ (см. app.schemas.answer_spec.KEY_REQUIRED_TYPES).
    is_published: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)

    # --- Предметная модель (мультисубъектная платформа, ТЗ разделы 4, 5, 13) ---
    # Предмет копируется из варианта при добавлении задания; на уровне API
    # проверяется совпадение с предметом варианта (422 при нарушении).
    subject: Mapped[str] = mapped_column(
        String(50), ForeignKey("subjects.code", ondelete="RESTRICT"),
        default="informatics", server_default="informatics", nullable=False, index=True,
    )
    # Номер задания в экзамене по профилю предмета (для информатики совпадает с number).
    exam_number: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    # Часть экзамена: 1 — краткий ответ (авто), 2 — развёрнутый (ручная проверка).
    part: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    # Максимум первичных баллов за задание. None — не задан явно (легаси-путь).
    max_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    # Тип ответа из реестра виджетов: text / table / matching / gap_table /
    # sequence_order / multi_select / short_text / extended.
    answer_type: Mapped[str] = mapped_column(
        String(32), default="text", server_default="text", nullable=False
    )
    is_free_response: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    # Параметры ответа (JSONB): rows/options/key и т.п. — см. ТЗ, раздел 5.1.
    answer_spec: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    # Конфигурация проверки (JSONB): {"strategy": "positional", "errors_to_score": {...}}.
    # Стратегия выбирается по имени из реестра grading.py; без конфигурации
    # действует легаси-путь проверки информатики.
    scoring_config: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    # Дополнительные каналы сдачи (файлы, код, комментарий) — см.
    # docs/student-submissions.md. Отдельно от answer_spec: это «как сдавать»,
    # а не разметка основного виджета ответа.
    submission_config: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)

    # Общее условие группы заданий (текст источника, схема, таблица, фрагменты).
    stimulus_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("stimuli.id", ondelete="SET NULL"), nullable=True, index=True
    )

    # Автор задания в базе знаний: учитель, создавший задание вручную.
    # NULL — импортированное/легаси задание, видимое (на чтение) всем учителям
    # предмета (база знаний общая по предмету, ТЗ раздел 8).
    author_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )

    files: Mapped[List["TaskFile"]] = relationship("TaskFile", back_populates="task", cascade="all, delete-orphan")
    stimulus: Mapped[Optional["Stimulus"]] = relationship("Stimulus", back_populates="tasks")


class Stimulus(Base):
    """Общее условие для группы заданий (ТЗ, раздел 7).

    Текст хранится в Markdown; изображения привязываются через ``media_assets``
    (в условии допускаются ссылки на медиа). Один стимул переиспользуется
    несколькими заданиями одного предмета (например, ист. 13–15 — один источник).
    """

    __tablename__ = "stimuli"

    __table_args__ = (
        UniqueConstraint("kb_number", "subject", name="uq_stimuli_kb_number_subject"),
        UniqueConstraint("subject", "external_guid", name="uq_stimuli_subject_external_guid"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # Хэш общего условия во внешнем банке (ФИПИ): ключ дедупликации импорта.
    external_guid: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    # Порядковый номер группы номеров в базе знаний («Группа №3»); уникален
    # внутри предмета, присваивается при создании.
    kb_number: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    subject: Mapped[str] = mapped_column(
        String(50), ForeignKey("subjects.code", ondelete="RESTRICT"),
        default="informatics", server_default="informatics", nullable=False, index=True,
    )
    # text / image / scheme / table / fragments (ТЗ, раздел 7).
    kind: Mapped[str] = mapped_column(String(16), default="text", server_default="text", nullable=False)
    title: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    # Подпись номерной группы («19–21», «9–12»). NULL — подпись выводится
    # из номеров участников (или метки профиля предмета).
    numbers: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    content: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)  # Markdown
    author_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    is_public: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)

    # При удалении стимула задания не удаляются: БД сама обнуляет stimulus_id
    # (``ondelete=SET NULL``), поэтому ORM-коллекцию не подгружаем
    # (``passive_deletes=True`` — без лишних SELECT + UPDATE).
    tasks: Mapped[List["Task"]] = relationship(
        "Task", back_populates="stimulus", passive_deletes=True
    )


class MediaAsset(Base):
    """Загруженный медиафайл собственного хранилища (ТЗ, раздел 7).

    Файл лежит на локальном томе (``settings.MEDIA_ROOT``) или в S3-совместимом
    объектном хранилище; бэкенд и путь/ключ хранятся в этой же записи. В БД —
    метаданные, раздача — через ``/api/v1/media/{id}`` с проверкой доступа.
    ``variant_id`` задаёт контекст принадлежности.
    """

    __tablename__ = "media_assets"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    storage_path: Mapped[str] = mapped_column(String(500), nullable=False)
    subject: Mapped[Optional[str]] = mapped_column(
        String(50), ForeignKey("subjects.code", ondelete="SET NULL"), nullable=True
    )
    author_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # Вариант, к которому относится файл (проверка доступа при раздаче).
    variant_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("test_templates.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # Файл сдачи ученика: принадлежит конкретному ответу. Для таких файлов
    # доступ проверяется по ответу, а не по варианту (иначе чужую работу
    # увидел бы любой ученик с попыткой по тому же варианту).
    answer_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("student_answers.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )
    # Ссылка на домашнее задание кабинета репетитора (опционально).
    tutor_homework_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tutor_homework.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )
    # content — файл условия/варианта, answer — вложение сдачи.
    scope: Mapped[str] = mapped_column(
        String(16), default="content", server_default="content", nullable=False, index=True
    )
    # sha256 содержимого: дедупликация и проверка целостности.
    checksum: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    # local — том Docker; s3 — объектное хранилище (Beget и аналоги).
    storage_backend: Mapped[str] = mapped_column(
        String(16), default="local", server_default="local", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class Rubric(Base):
    """Рубрика задания с развёрнутым ответом (Часть 2, ТЗ разделы 9.2, 13).

    Одна рубрика на задание ``extended``. Критерии (``RubricCriterion``)
    описывают, как эксперт выставляет баллы: набор элементов эталона со шкалой
    (``checklist``) либо снятие баллов с максимума за замечания (``deduction``).
    Сумма ``max_points`` критериев равна ``max_score`` задания.
    """

    __tablename__ = "rubrics"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # Одно задание — одна рубрика (уникальность защищает от дублей).
    task_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tasks.id", ondelete="CASCADE"),
        nullable=False, unique=True, index=True,
    )
    subject: Mapped[str] = mapped_column(
        String(50), ForeignKey("subjects.code", ondelete="RESTRICT"),
        default="informatics", server_default="informatics", nullable=False, index=True,
    )
    author_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # Эталонный ответ (Markdown). Показывается эксперту и, при `show_answers`, ученику.
    reference_answer: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Указания по оцениванию для эксперта.
    guidance: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Типовые причины снятия баллов (список строк-заготовок для журнала замечаний).
    typical_reasons: Mapped[Optional[list]] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    criteria: Mapped[List["RubricCriterion"]] = relationship(
        "RubricCriterion", back_populates="rubric",
        cascade="all, delete-orphan", order_by="RubricCriterion.order",
    )


class RubricCriterion(Base):
    """Критерий рубрики (ТЗ, раздел 9.2).

    ``mode='checklist'`` — эксперт отмечает элементы эталона, баллы берутся из
    ``scale`` по числу верных элементов. ``mode='deduction'`` — старт с
    ``max_points``, баллы снимаются замечаниями (журнал замечаний, ТЗ раздел 10.3).
    """

    __tablename__ = "rubric_criteria"
    __table_args__ = (
        UniqueConstraint("rubric_id", "order", name="uq_rubric_criteria_rubric_order"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    rubric_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("rubrics.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    # Порядок критерия в рубрике (24.1, 24.2, …).
    order: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    # Код критерия из демоварианта (24.1, 25.2 и т.п.), необязательный.
    code: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    max_points: Mapped[float] = mapped_column(Float, default=1.0, server_default="1", nullable=False)
    # checklist | deduction.
    mode: Mapped[str] = mapped_column(
        String(16), default="checklist", server_default="checklist", nullable=False
    )
    # Элементы эталона (checklist): [{"label": "...", "accepted": ["..."]}, ...].
    elements: Mapped[Optional[list]] = mapped_column(JSONB, nullable=True)
    # Шкала «число верных элементов → баллы»: {"3": 2, "2": 1, "0": 0}.
    scale: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    # Правило «элемент не засчитывается при неверной позиции рядом с верной».
    cancel_on_wrong: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    # Штрафные правила: {"wrong_extra": -1, "wrong_extra_max": 0, "threshold": 2}.
    penalty: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    # Пояснение для эксперта по этому критерию.
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    rubric: Mapped["Rubric"] = relationship("Rubric", back_populates="criteria")


class TaskFile(Base):
    __tablename__ = "task_files"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    task_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)         # Напр. "9.ods"
    relative_url: Mapped[str] = mapped_column(String(500), nullable=False) # "/files/c_vO-Q9as.ods"
    # Файл задания может быть внешним (kompege) или загруженным в наше
    # хранилище. Во втором случае media_asset_id указывает на ``media_assets``,
    # а relative_url остаётся ссылкой для совместимости со старыми ответами.
    media_asset_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("media_assets.id", ondelete="CASCADE"),
        nullable=True, index=True,
    )

    task: Mapped[Task] = relationship(Task, back_populates="files")
    # ``joined`` — чтобы раздача/архив не делали ленивую загрузку в async-сессии.
    # ``delete-orphan`` удаляет запись медиа вместе с вложением задания; сам файл
    # с диска удаляет вызывающий код (media API или удаление вложения).
    media_asset: Mapped[Optional["MediaAsset"]] = relationship(
        "MediaAsset", lazy="joined", cascade="all, delete-orphan", single_parent=True,
    )


# ----------------------------------------------------------------------
# 4. ВАРИАНТЫ (ТЕСТЫ) И ИХ СОСТАВ
# ----------------------------------------------------------------------

class TestTemplateTask(Base):
    """Таблица связи Вариант <-> Задача с сохранением порядка

    ``subject`` копируется из варианта при добавлении задания и защищён
    составными внешними ключами (ТЗ, раздел 4.2.2): ссылка существует, только
    если предмет задания совпадает и с предметом варианта. Это дублирует
    проверку на уровне API и не даёт смешать предметы даже напрямую в БД.
    """
    __tablename__ = "test_template_tasks"

    test_template_id: Mapped[int] = mapped_column(Integer, ForeignKey("test_templates.id", ondelete="CASCADE"), primary_key=True)
    task_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True)
    order: Mapped[int] = mapped_column(Integer, primary_key=True)  # Порядковый номер в варианте (1..27) включен в составной PK
    subject: Mapped[str] = mapped_column(
        String(50), default="informatics", server_default="informatics", nullable=False
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["test_template_id", "subject"],
            ["test_templates.id", "test_templates.subject"],
            name="fk_test_template_tasks_variant_subject",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["task_id", "subject"],
            ["tasks.id", "tasks.subject"],
            name="fk_test_template_tasks_task_subject",
            ondelete="CASCADE",
        ),
    )

class TestTemplate(Base):
    __tablename__ = "test_templates"

    # (id, subject) нужен как цель для составного FK из test_template_tasks.
    __table_args__ = (
        UniqueConstraint("id", "subject", name="uq_test_templates_id_subject"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    external_kim: Mapped[Optional[int]] = mapped_column(Integer, unique=True, index=True, nullable=True) # Номер КИМ
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    author_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    is_public: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Опубликованный вариант можно назначать ученикам. Черновик (например,
    # импорт без ответов) назначать нельзя, пока учитель не заполнит ключи
    # и не опубликует вариант.
    is_published: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)

    # --- Предметная модель (ТЗ, раздел 4) ---
    # Предмет задаётся при создании и дальше не меняется (PATCH с другим
    # значением даёт 422). Задания можно добавлять только в вариант своего
    # предмета — проверка на уровне API, предмет задания копируется из варианта.
    subject: Mapped[str] = mapped_column(
        String(50), ForeignKey("subjects.code", ondelete="RESTRICT"),
        default="informatics", server_default="informatics", nullable=False, index=True,
    )
    # 'exam' — полный вариант по профилю; 'topic' — тематическая подборка
    # (допускается любое подмножество номеров, в том числе повторы номеров).
    kind: Mapped[str] = mapped_column(
        String(16), default="exam", server_default="exam", nullable=False
    )
    # Год экзамена (для шкалы перевода баллов).
    year: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # Источник: kompege / manual / json_import.
    source: Mapped[str] = mapped_column(
        String(16), default="kompege", server_default="kompege", nullable=False
    )
    # Дополнительные каналы сдачи по умолчанию для заданий варианта
    # (docs/student-submissions.md). Задание может переопределить секции
    # ``comment`` / ``files`` / ``code``; снимок фиксируется на старте попытки.
    submission_config: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)


# ----------------------------------------------------------------------
# 5. НАЗНАЧЕНИЯ И ПОПЫТКИ РЕШЕНИЯ
# ----------------------------------------------------------------------

class Assignment(Base):
    __tablename__ = "assignments"
    # Аналитика варианта выбирает назначения по варианту и цели (группа/ученик).
    __table_args__ = (
        Index(
            "ix_assignments_template_group_student",
            "test_template_id", "group_id", "student_id",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    test_template_id: Mapped[int] = mapped_column(Integer, ForeignKey("test_templates.id", ondelete="CASCADE"), nullable=False)
    group_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("groups.id", ondelete="CASCADE"), nullable=True)
    student_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=True)
    assigned_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, server_default=func.now(), nullable=False)
    start_time: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    # Индекс нужен фоновому закрытию попыток: оно ищет назначения с истёкшим
    # сроком. Без него каждый тик сканировал всю таблицу назначений.
    deadline: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)
    # РњСЏРіРєРёР№ СЂРµРєРѕРјРµРЅРґСѓРµРјС‹Р№ СЃСЂРѕРє; hard deadline РѕСЃС‚Р°С‘С‚СЃСЏ РіСЂР°РЅРёС†РµР№ РґРѕСЃС‚СѓРїР°.
    soft_deadline: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)
    # Длительность экзамена в минутах. None — таймер считается по крайней мере
    # срока (deadline) или по длительности предмета по умолчанию.
    duration_minutes: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # Сколько попыток разрешено ученику (None — без ограничений)
    max_attempts: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # Показывать ли ученику правильные ответы после сдачи
    show_answers: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true", nullable=False)
    # Показывать ли ученику авторское решение (solve_text) после сдачи.
    # Не зависит от show_answers: решение можно показать, скрыв ключ.
    show_solution: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    # С какой завершённой попытки показывать решение (1 — сразу после первой).
    solution_from_attempt: Mapped[int] = mapped_column(
        Integer, default=1, server_default="1", nullable=False
    )
    # Показывать ли ученику результаты ручной проверки Части 2 (ТЗ, раздел 10.4)
    show_review: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true", nullable=False)
    # Разрешить ученику менять ответы Части 2 после сдачи (ТЗ, раздел 11, опционально)
    allow_resubmit_part2: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    # Режим прохождения: "trainer" (проверка после каждого задания) или "exam" (ответы в конце)
    mode: Mapped[str] = mapped_column(String(16), default="exam", server_default="exam", nullable=False)
    # Показывать ли ученику вводный слайд с соглашениями об обозначениях.
    show_intro: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    # Полная имитация бланка регистрации (только для режима simulation).
    full_simulation: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )


class CalendarEvent(Base):
    """Урок/занятие, созданное преподавателем для группы или ученика."""

    __tablename__ = "calendar_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    group_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("groups.id", ondelete="CASCADE"), nullable=True, index=True
    )
    student_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    # Тип события: занятие, проверочная, ДЗ, тренажёр, «Другое» или свой тип.
    event_type: Mapped[str] = mapped_column(
        String(50), default="Занятие", server_default="Занятие", nullable=False
    )
    starts_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    ends_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    meeting_url: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)
    comment: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    color: Mapped[str] = mapped_column(String(16), default="blue", server_default="blue", nullable=False)
    recurrence_interval: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    recurrence_unit: Mapped[Optional[str]] = mapped_column(String(8), nullable=True)
    recurrence_until: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    recurrence_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, server_default=func.now(), nullable=False)


class CalendarEventOverride(Base):
    """Cancellation or edited values for one occurrence in a calendar series."""

    __tablename__ = "calendar_event_overrides"
    __table_args__ = (
        UniqueConstraint("event_id", "occurrence_start", name="uq_calendar_event_override_occurrence"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("calendar_events.id", ondelete="CASCADE"), nullable=False, index=True
    )
    occurrence_start: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    is_cancelled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    title: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    event_type: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    starts_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    ends_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    meeting_url: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)
    comment: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    color: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)


class CalendarHomework(Base):
    """Домашнее задание к конкретному вхождению занятия.

    Вхождения серии различаются парой ``(event_id, occurrence_start)`` — так же,
    как ``CalendarEventOverride``. Поэтому у каждого занятия повторяющегося
    события своё ДЗ, а не одно на всю серию.

    ДЗ может ссылаться на готовое назначение (``assignment_id``) или на личный
    вариант преподавателя (``variant_id``). Ссылки взаимоисключающие; вместо
    них можно задать произвольное название и комментарий.
    """

    __tablename__ = "calendar_homework"
    __table_args__ = (
        CheckConstraint(
            "assignment_id IS NULL OR variant_id IS NULL",
            name="ck_calendar_homework_one_target",
        ),
        Index(
            "ix_calendar_homework_event_occurrence",
            "event_id",
            "occurrence_start",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("calendar_events.id", ondelete="CASCADE"), nullable=False, index=True
    )
    occurrence_start: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    assignment_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("assignments.id", ondelete="SET NULL"), nullable=True, index=True
    )
    variant_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("test_templates.id", ondelete="SET NULL"), nullable=True, index=True
    )
    title: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    comment: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    sort_order: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, server_default=func.now(), nullable=False
    )


class TeacherGradeScale(Base):
    """Шкала оценки работы ученика на занятии, принадлежащая учителю."""

    __tablename__ = "teacher_grade_scales"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    teacher_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    min_value: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    max_value: Mapped[int] = mapped_column(Integer, default=5, server_default="5", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class CalendarLessonRecord(Base):
    """Посещение и оценка ученика для конкретного вхождения занятия."""

    __tablename__ = "calendar_lesson_records"
    __table_args__ = (
        UniqueConstraint("calendar_event_id", "occurrence_start", "student_id",
                         name="uq_calendar_lesson_record_occurrence_student"),
        CheckConstraint(
            "attendance IN ('present', 'absent', 'late', 'excused')",
            name="ck_calendar_lesson_record_attendance",
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    calendar_event_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("calendar_events.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    occurrence_start: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    student_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    teacher_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    attendance: Mapped[str] = mapped_column(String(16), default="present", server_default="present", nullable=False)
    grade: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class ParentMessage(Base):
    """Одно актуальное сообщение учителя родителю."""

    __tablename__ = "parent_messages"
    __table_args__ = (UniqueConstraint("teacher_id", "student_id", name="uq_parent_message_teacher_student"),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    student_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    teacher_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class StudentReport(Base):
    """Публикация неизменяемого отчёта ученика."""

    __tablename__ = "student_reports"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    student_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True)
    created_by_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True)
    period_from: Mapped[date] = mapped_column(Date, nullable=False)
    period_to: Mapped[date] = mapped_column(Date, nullable=False)
    sections_visibility: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    hidden_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class StudentReportSnapshot(Base):
    """Снимок отчёта. Изменение и удаление запрещены триггером БД."""

    __tablename__ = "student_report_snapshots"
    report_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("student_reports.id", ondelete="RESTRICT"), primary_key=True
    )
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    payload_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class TestAttempt(Base):
    __tablename__ = "test_attempts"
    # Индексы под реальные запросы прохождения:
    #   * продолжить/посчитать попытки ученика по назначению;
    #   * история попыток ученика (новые сверху);
    #   * фоновое закрытие только незавершённых попыток.
    # Без них при росте числа попыток каждый save/submit и каждая проверка
    # дедлайна делали полный скан таблицы.
    __table_args__ = (
        Index(
            "ix_test_attempts_assignment_student_finished",
            "assignment_id",
            "student_id",
            "finished_at",
            "started_at",
        ),
        Index("ix_test_attempts_student_started", "student_id", "started_at"),
        Index(
            "ix_test_attempts_unfinished_assignment",
            "assignment_id",
            postgresql_where=text("finished_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    assignment_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("assignments.id", ondelete="SET NULL"), nullable=True)
    test_template_id: Mapped[int] = mapped_column(Integer, ForeignKey("test_templates.id", ondelete="CASCADE"), nullable=False)
    student_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    # Номер попытки ученика по этому назначению (1, 2, …). Нужен, чтобы
    # показывать решение не раньше заданной попытки и в истории.
    attempt_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    # Контрольная сумма, сформированная на основе сохранённых ответов
    # (КЕГЭ). Формат xx-xx-xx-xx-xx; используется для сверки с бланком.
    checksum: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    # Номер бланка регистрации (13 цифр) для полной имитации (simulation).
    registration_blank_number: Mapped[Optional[str]] = mapped_column(String(13), nullable=True)

    answers: Mapped[List["StudentAnswer"]] = relationship("StudentAnswer", back_populates="attempt", cascade="all, delete-orphan")


class AttemptTaskConfig(Base):
    """Снимок конфига сдачи на момент старта попытки.

    Задание можно отредактировать, пока ученик пишет. Снимок фиксирует, какие
    каналы сдачи (файлы, код, комментарий) были разрешены в начале попытки,
    чтобы правила не менялись на середине и у уже сданной работы.
    """

    __tablename__ = "attempt_task_configs"

    attempt_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("test_attempts.id", ondelete="CASCADE"),
        primary_key=True,
    )
    task_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tasks.id", ondelete="CASCADE"),
        primary_key=True,
    )
    submission_config: Mapped[dict] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class StudentAnswer(Base):
    __tablename__ = "student_answers"
    # Все запросы ответов идут парой (attempt_id, task_id): загрузка черновика,
    # подсчёт баллов, проверка одного задания. Составной индекс закрывает их
    # и заодно служит индексом по attempt_id (левый префикс).
    __table_args__ = (
        # Один ответ на задание в рамках попытки. Уникальный индекс нужен не только
        # для целостности, но и для атомарного upsert при одновременных сохранениях.
        Index(
            "uq_student_answers_attempt_task",
            "attempt_id",
            "task_id",
            unique=True,
        ),
        # Статус ответа участвует в фильтрах аналитики (pending/graded).
        Index(
            "ix_student_answers_attempt_task_status",
            "attempt_id",
            "task_id",
            "status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    attempt_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("test_attempts.id", ondelete="CASCADE"), nullable=False)
    task_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False)
    user_answer: Mapped[str] = mapped_column(String(255), nullable=False)
    is_correct: Mapped[bool] = mapped_column(Boolean, nullable=False)
    # Итог проверки: "correct" / "partial" (для заданий 26/27) / "incorrect"
    status: Mapped[str] = mapped_column(String(16), default="incorrect", server_default="incorrect", nullable=False)
    # Начисленные баллы (0/1/2) — учитывают частичные ответы
    points: Mapped[float] = mapped_column(Float, default=0.0, server_default="0", nullable=False)
    # Number of trainer-mode submissions checked for this task in this attempt.
    check_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    # Структурированный ответ (JSONB) для сложных типов (Часть 2, matching,
    # multi_select и др.). ``user_answer`` остаётся текстовым представлением
    # для обратной совместимости и кратких ответов.
    payload: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    # Дополнительные каналы сдачи (docs/student-submissions.md):
    # пояснение/вопрос ученика, исходный код и язык. Короткий ответ и структура
    # Части 2 остаются в user_answer/payload.
    comment: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    code: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    code_language: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    answered_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)

    attempt: Mapped[TestAttempt] = relationship(TestAttempt, back_populates="answers")
    attachments: Mapped[List["AnswerAttachment"]] = relationship(
        "AnswerAttachment", back_populates="answer", cascade="all, delete-orphan",
        order_by="AnswerAttachment.sort_order",
    )


class AnswerAttachment(Base):
    """Вложение сдачи ученика (фото решения, PDF, скриншот).

    Связь ответа с файлом ``media_assets``. В отличие от ``TaskFile`` это
    личная сдача: права проверяются по ``answer_id``, а не по варианту.
    """

    __tablename__ = "answer_attachments"
    __table_args__ = (
        UniqueConstraint(
            "answer_id", "media_asset_id", name="uq_answer_attachments_answer_media"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    answer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("student_answers.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    media_asset_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("media_assets.id", ondelete="RESTRICT"),
        nullable=False,
    )
    # solution | screenshot | code | other.
    kind: Mapped[str] = mapped_column(
        String(16), default="other", server_default="other", nullable=False
    )
    caption: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)

    answer: Mapped[StudentAnswer] = relationship(StudentAnswer, back_populates="attachments")
    media_asset: Mapped[MediaAsset] = relationship(MediaAsset, lazy="joined")


class Review(Base):
    """Проверка развёрнутого ответа преподавателем (ТЗ, разделы 10, 13).

    Одна проверка на ответ ``StudentAnswer`` Части 2. Черновик (``draft``)
    можно свободно править, завершённая проверка (``done``) фиксирует журнал
    замечаний и итоговый балл. Повторное открытие (``reopen``) увеличивает
    ``reopen_count`` и пишется в историю (ТЗ, раздел 10.3).
    """

    __tablename__ = "reviews"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # Один ответ — одна проверка (уникальность защищает от дублей).
    student_answer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("student_answers.id", ondelete="CASCADE"),
        nullable=False, unique=True, index=True,
    )
    reviewer_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # draft — черновик, done — проверка завершена.
    status: Mapped[str] = mapped_column(
        String(16), default="draft", server_default="draft", nullable=False
    )
    # Итоговый балл по заданию (сумма баллов по критериям).
    total_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    comment: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    # Сколько раз проверку открывали заново после завершения (история, раздел 10.3).
    reopen_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    last_reopened_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)

    criterion_scores: Mapped[List["ReviewCriterionScore"]] = relationship(
        "ReviewCriterionScore", back_populates="review", cascade="all, delete-orphan"
    )
    annotations: Mapped[List["ReviewAnnotation"]] = relationship(
        "ReviewAnnotation", back_populates="review", cascade="all, delete-orphan"
    )
    events: Mapped[List["ReviewEvent"]] = relationship(
        "ReviewEvent", back_populates="review", cascade="all, delete-orphan",
        order_by="ReviewEvent.created_at",
    )


class ReviewCriterionScore(Base):
    """Баллы проверки по одному критерию рубрики (ТЗ, раздел 13).

    Хранит снимок кода/названия/максимума критерия: рубрику можно переписать
    (``PUT /tasks/{id}/rubric`` заменяет критерии), а выставленные баллы должны
    пережить это. ``criterion_id`` — ссылка на исходный критерий (обнуляется,
    если критерий удалён).
    """

    __tablename__ = "review_criterion_scores"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    review_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("reviews.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    criterion_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("rubric_criteria.id", ondelete="SET NULL"), nullable=True
    )
    criterion_code: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    criterion_title: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    max_points: Mapped[float] = mapped_column(Float, default=0.0, server_default="0", nullable=False)
    points: Mapped[float] = mapped_column(Float, default=0.0, server_default="0", nullable=False)
    # Отмеченные элементы эталона (checklist): индексы в `elements` критерия.
    checked_elements: Mapped[Optional[list]] = mapped_column(JSONB, nullable=True)

    review: Mapped["Review"] = relationship("Review", back_populates="criterion_scores")


class ReviewAnnotation(Base):
    """Комментарий к фрагменту ответа и/или основание снятия баллов.

    Преподаватель может независимо оставить комментарий, снять баллы или
    выполнить оба действия для одного выделения.
    """

    __tablename__ = "review_annotations"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    review_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("reviews.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    criterion_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("rubric_criteria.id", ondelete="SET NULL"), nullable=True
    )
    # Снимок названия критерия и элемента на момент замечания.
    criterion_title: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    element_index: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    element_label: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    # Сколько баллов снято замечанием (положительное число — снято).
    points_delta: Mapped[float] = mapped_column(Float, default=0.0, server_default="0", nullable=False)
    # Причина из типовых заготовок или свободный текст.
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Отдельный комментарий учителя к выделенному фрагменту.
    comment: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Фрагмент ответа: поле (подпись подполя), позиции [start, end) и цитата.
    field: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    start: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    end: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    quote: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    quote_stale: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Привязка к вложению (фото/скриншот ответа): область рамки в
    # нормализованных координатах [0..1] внутри изображения.
    attachment_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("answer_attachments.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    image_x: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    image_y: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    image_width: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    image_height: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    review: Mapped["Review"] = relationship("Review", back_populates="annotations")


class ReviewEvent(Base):
    """Неизменяемая история действий над проверкой и её замечаниями."""

    __tablename__ = "review_events"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    review_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("reviews.id", ondelete="CASCADE"), nullable=False, index=True
    )
    actor_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    event_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    annotation_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("review_annotations.id", ondelete="SET NULL"), nullable=True
    )
    payload: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, server_default=text("now()"), nullable=False, index=True
    )

    review: Mapped["Review"] = relationship("Review", back_populates="events")


# ----------------------------------------------------------------------
# ШКАЛА ПЕРЕВОДА БАЛЛОВ (ТЗ, разделы 4.2, 13, 18.5)
#
# Для предмета и года хранится таблица «первичный балл → тестовый балл». Она
# позволяет аналитике и разбору попытки показать итог в тестовых баллах
# (например, 100-балльная шкала информатики). Шкала настраивается через API
# (``GET/PUT /api/v1/score-scales``); профили предметов живут в коде.
# ----------------------------------------------------------------------

class ScoreScale(Base):
    """Строка шкалы перевода первичного балла в тестовый (ТЗ, раздел 13)."""

    __tablename__ = "score_scales"
    __table_args__ = (
        UniqueConstraint(
            "subject", "year", "primary_score",
            name="uq_score_scales_subject_year_primary",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    subject: Mapped[str] = mapped_column(
        String(50), ForeignKey("subjects.code", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    # Год экзамена, к которому относится шкала (например, 2027).
    year: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    # Первичный балл (0..max) и соответствующий ему тестовый балл (0..100).
    primary_score: Mapped[int] = mapped_column(Integer, nullable=False)
    test_score: Mapped[int] = mapped_column(Integer, nullable=False)


class ScoreScaleSetting(Base):
    """Настройки шкалы перевода для пары (предмет, год).

    Максимум первичного балла у предметов может отличаться и меняться от года к
    году, поэтому он хранится рядом со шкалой, а не вычисляется только из
    профиля. Если настройки нет, API использует максимум из профиля предмета.
    """

    __tablename__ = "score_scale_settings"
    __table_args__ = (
        UniqueConstraint(
            "subject", "year",
            name="uq_score_scale_settings_subject_year",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    subject: Mapped[str] = mapped_column(
        String(50), ForeignKey("subjects.code", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    year: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    max_primary_score: Mapped[int] = mapped_column(Integer, nullable=False)


# ----------------------------------------------------------------------
# КАБИНЕТ РЕПЕТИТОРА (MVP)
#
# Все записи кабинета принадлежат преподавателю (``teacher_id``). Балансы не
# хранятся: они вычисляются сервисом app.services.tutor_balance по оплатам и
# занятиям. Таблицы ниже не затрагивают assignments, test_attempts, grading и
# аналитику платформы.
# ----------------------------------------------------------------------

class TutorSettings(Base):
    """Личные правила преподавателя: срок оплат и статусы, списывающие занятие."""

    __tablename__ = "tutor_settings"
    __table_args__ = (
        UniqueConstraint("teacher_id", name="uq_tutor_settings_teacher"),
        CheckConstraint(
            "expired_payment_policy IN ('warning_only', 'block_deduction', 'ignore_in_balance')",
            name="ck_tutor_settings_expired_policy",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    teacher_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    expired_payment_policy: Mapped[str] = mapped_column(
        String(24),
        default="warning_only",
        server_default="warning_only",
        nullable=False,
    )
    # JSONB-массив статусов занятий, которые списывают 1 занятие с баланса.
    deducting_statuses: Mapped[list] = mapped_column(
        JSONB,
        default=lambda: ["проведено", "неявка_поздняя_отмена"],
        server_default=text("""'["проведено", "неявка_поздняя_отмена"]'::jsonb"""),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, server_default=text("now()"), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow,
        server_default=text("now()"), nullable=False,
    )


class TutorPackage(Base):
    """Шаблон абонемента преподавателя.

    Значения пакета копируются в оплату при создании/выборе пакета; последующее
    изменение или деактивация пакета не меняет уже записанные оплаты.
    """

    __tablename__ = "tutor_packages"
    __table_args__ = (
        CheckConstraint(
            "balance_type IN ('individual', 'group')",
            name="ck_tutor_packages_balance_type",
        ),
        CheckConstraint(
            "validity_type IN ('unlimited', 'days', 'months')",
            name="ck_tutor_packages_validity_type",
        ),
        CheckConstraint(
            "lessons_count > 0",
            name="ck_tutor_packages_lessons_count",
        ),
        CheckConstraint(
            "(validity_type = 'unlimited' AND validity_value IS NULL) OR "
            "(validity_type IN ('days', 'months') AND validity_value > 0)",
            name="ck_tutor_packages_validity_value",
        ),
        Index("ix_tutor_packages_teacher_active", "teacher_id", "is_active"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    teacher_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    balance_type: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    lessons_count: Mapped[int] = mapped_column(Integer, nullable=False)
    package_price: Mapped[Optional[float]] = mapped_column(Numeric(12, 2), nullable=True)
    participant_price: Mapped[Optional[float]] = mapped_column(Numeric(12, 2), nullable=True)
    duration_minutes: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    validity_type: Mapped[str] = mapped_column(
        String(16), default="unlimited", server_default="unlimited", nullable=False
    )
    validity_value: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, server_default=text("now()"), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow,
        server_default=text("now()"), nullable=False,
    )


class TutorPayment(Base):
    """Оплата/абонемент на индивидуальный или групповой баланс.

    Оплаты не привязываются к списанию по FIFO: несколько оплат просто
    суммируются. ``package_id`` может обнулиться при удалении пакета, но
    скопированные в оплату значения при этом сохраняются.
    """

    __tablename__ = "tutor_payments"
    __table_args__ = (
        CheckConstraint(
            "(student_id IS NULL) <> (group_id IS NULL)",
            name="ck_tutor_payments_single_target",
        ),
        CheckConstraint("lessons_count > 0", name="ck_tutor_payments_lessons_count"),
        Index("ix_tutor_payments_teacher_paid_at", "teacher_id", "paid_at"),
        Index("ix_tutor_payments_student_paid_at", "student_id", "paid_at"),
        Index("ix_tutor_payments_group_paid_at", "group_id", "paid_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    teacher_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    student_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True
    )
    group_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("groups.id", ondelete="CASCADE"), nullable=True, index=True
    )
    package_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tutor_packages.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # Снимок названия пакета: после удаления пакета оплата остаётся читаемой.
    package_name: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    paid_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, nullable=False
    )
    lessons_count: Mapped[int] = mapped_column(Integer, nullable=False)
    amount: Mapped[Optional[float]] = mapped_column(Numeric(12, 2), nullable=True)
    valid_until: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)
    comment: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, server_default=text("now()"), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow,
        server_default=text("now()"), nullable=False,
    )


class TutorLesson(Base):
    """Занятие кабинета репетитора.

    Списание баланса не хранится: оно выводится из статуса, типа и цели занятия
    при каждом запросе баланса (см. ``app.services.tutor_balance``).
    """

    __tablename__ = "tutor_lessons"
    __table_args__ = (
        CheckConstraint(
            "(student_id IS NULL) <> (group_id IS NULL)",
            name="ck_tutor_lessons_single_target",
        ),
        CheckConstraint(
            "lesson_type IN ('репетиторское', 'нерепетиторское')",
            name="ck_tutor_lessons_type",
        ),
        CheckConstraint(
            "status IN ('запланировано', 'проведено', 'отменено', 'неявка_поздняя_отмена')",
            name="ck_tutor_lessons_status",
        ),
        CheckConstraint("duration_minutes > 0", name="ck_tutor_lessons_duration"),
        Index("ix_tutor_lessons_teacher_starts_at", "teacher_id", "starts_at"),
        Index("ix_tutor_lessons_student_starts_at", "student_id", "starts_at"),
        Index("ix_tutor_lessons_group_starts_at", "group_id", "starts_at"),
        Index("ix_tutor_lessons_teacher_status", "teacher_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    teacher_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    student_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True
    )
    group_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("groups.id", ondelete="CASCADE"), nullable=True, index=True
    )
    starts_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    lesson_type: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    topic: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    comment: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, server_default=text("now()"), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow,
        server_default=text("now()"), nullable=False,
    )

    attendance: Mapped[List["TutorAttendance"]] = relationship(
        "TutorAttendance", back_populates="lesson", cascade="all, delete-orphan"
    )


class TutorAttendance(Base):
    """Отметка посещаемости участника группового занятия.

    ``student_id`` обнуляется при удалении ученика, поэтому историческая
    запись сохраняется. Списание с группового баланса от отметок не зависит.
    """

    __tablename__ = "tutor_attendance"
    __table_args__ = (
        UniqueConstraint("lesson_id", "student_id", name="uq_tutor_attendance_lesson_student"),
        CheckConstraint(
            "attendance IN ('не отмечен', 'был', 'не был', "
            "'предупредил_уважительная_причина', 'болеет')",
            name="ck_tutor_attendance_status",
        ),
        Index("ix_tutor_attendance_teacher_student", "teacher_id", "student_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    teacher_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    lesson_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tutor_lessons.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    student_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    attendance: Mapped[str] = mapped_column(
        String(40), default="не отмечен", server_default="не отмечен", nullable=False
    )
    comment: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, server_default=text("now()"), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow,
        server_default=text("now()"), nullable=False,
    )

    lesson: Mapped["TutorLesson"] = relationship("TutorLesson", back_populates="attendance")


class TutorHomework(Base):
    """Домашнее задание кабинета, статус ведёт преподаватель вручную."""

    __tablename__ = "tutor_homework"
    __table_args__ = (
        CheckConstraint(
            "student_id IS NOT NULL OR group_id IS NOT NULL OR lesson_id IS NOT NULL",
            name="ck_tutor_homework_target",
        ),
        CheckConstraint(
            "status IN ('задано', 'сдано', 'проверено')",
            name="ck_tutor_homework_status",
        ),
        Index("ix_tutor_homework_teacher_due_at", "teacher_id", "due_at"),
        Index("ix_tutor_homework_student_status", "student_id", "status"),
        Index("ix_tutor_homework_group_status", "group_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    teacher_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    student_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True
    )
    group_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("groups.id", ondelete="CASCADE"), nullable=True, index=True
    )
    lesson_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tutor_lessons.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    assignment_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("assignments.id", ondelete="SET NULL"), nullable=True, index=True
    )
    text: Mapped[str] = mapped_column(Text, nullable=False)
    due_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(
        String(16), default="задано", server_default="задано", nullable=False
    )
    comment: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow,
        server_default=func.now(), nullable=False,
    )

