import uuid
from datetime import date, datetime
from typing import List, Optional
from enum import Enum as PyEnum

from sqlalchemy import (
    String, Text, Integer, Boolean, Date, DateTime, ForeignKey, Enum, Float, Numeric,
    Table, Column, ForeignKeyConstraint, UniqueConstraint, Index, func, text,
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
    # --- кабинет репетитора (фаза 1) ---
    display_name: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    subject_code: Mapped[Optional[str]] = mapped_column(
        String(50), ForeignKey("subjects.code", ondelete="SET NULL"), nullable=True, index=True
    )
    status: Mapped[str] = mapped_column(
        String(16), default="active", server_default="active", nullable=False
    )
    start_level: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    lesson_format: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    parent_name: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    parent_phone: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    parent_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    meeting_url: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)
    board_url: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)
    resources: Mapped[list] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb"), nullable=False
    )
    teacher_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    started_at: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    student: Mapped[User] = relationship("User", back_populates="student_profile")
    source: Mapped[Optional[StudentSource]] = relationship("StudentSource")
    private_group: Mapped[Optional[Group]] = relationship("Group")
    subject: Mapped[Optional[Subject]] = relationship("Subject", lazy="joined")


# ----------------------------------------------------------------------
# 2c. КАБИНЕТ РЕПЕТИТОРА: ЦЕЛИ, ПРОГРЕСС, МАРШРУТ, ОПЛАТА, УРОКИ, ДЗ
# ----------------------------------------------------------------------

class StudentGoal(Base):
    """Цель ученика в кабинете репетитора."""

    __tablename__ = "student_goals"
    __table_args__ = (
        Index("ix_student_goals_student_status_order", "student_id", "status", "order"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    student_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    current_value: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    target_value: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    unit: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    deadline: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(
        String(16), default="active", server_default="active", nullable=False
    )
    order: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )


class StudentProgressEntry(Base):
    """Один замер метрики прогресса ученика."""

    __tablename__ = "student_progress_entries"
    __table_args__ = (
        UniqueConstraint(
            "student_id", "metric_key", "measured_at",
            name="uq_student_progress_student_metric_date",
        ),
        Index("ix_student_progress_student_measured", "student_id", "measured_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    student_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    metric_key: Mapped[str] = mapped_column(String(64), nullable=False)
    label: Mapped[str] = mapped_column(String(150), nullable=False)
    unit: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    direction: Mapped[str] = mapped_column(
        String(8), default="up", server_default="up", nullable=False
    )
    target_value: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    measured_at: Mapped[date] = mapped_column(Date, nullable=False)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class StudentPlanItem(Base):
    """Пункт маршрута ученика на конкретный месяц."""

    __tablename__ = "student_plan_items"
    __table_args__ = (
        Index("ix_student_plan_student_month_order", "student_id", "month", "order"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    student_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    month: Mapped[date] = mapped_column(Date, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    goal_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("student_goals.id", ondelete="SET NULL"), nullable=True, index=True
    )
    status: Mapped[str] = mapped_column(
        String(16), default="planned", server_default="planned", nullable=False
    )
    order: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    goal: Mapped[Optional[StudentGoal]] = relationship("StudentGoal", lazy="joined")


class StudentPackage(Base):
    """Пакет уроков, купленный учеником."""

    __tablename__ = "student_packages"
    __table_args__ = (
        Index("ix_student_packages_student_status", "student_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    student_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(150), nullable=False)
    lessons_total: Mapped[int] = mapped_column(Integer, nullable=False)
    amount: Mapped[Optional[float]] = mapped_column(Numeric(10, 2), nullable=True)
    paid_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    starts_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    ends_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(
        String(16), default="active", server_default="active", nullable=False
    )
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )


class LessonRecord(Base):
    """Накладная на конкретное вхождение события календаря."""

    __tablename__ = "lesson_records"
    __table_args__ = (
        UniqueConstraint(
            "event_id", "occurrence_start", name="uq_lesson_records_event_occurrence"
        ),
        Index("ix_lesson_records_paid_occurrence", "paid_status", "occurrence_start"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("calendar_events.id", ondelete="CASCADE"), nullable=False, index=True
    )
    occurrence_start: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    topic: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(
        String(16), default="planned", server_default="planned", nullable=False
    )
    paid_status: Mapped[str] = mapped_column(
        String(16), default="unpaid", server_default="unpaid", nullable=False
    )
    package_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("student_packages.id", ondelete="SET NULL"), nullable=True, index=True
    )
    price: Mapped[Optional[float]] = mapped_column(Numeric(10, 2), nullable=True)
    paid_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    homework_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    mastery: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    teacher_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    event: Mapped["CalendarEvent"] = relationship("CalendarEvent")
    package: Mapped[Optional[StudentPackage]] = relationship("StudentPackage")


class StudentTask(Base):
    """Недельное или разовое задание ученику."""

    __tablename__ = "student_tasks"
    __table_args__ = (
        Index("ix_student_tasks_student_status_due", "student_id", "status", "due_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    student_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    lesson_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("lesson_records.id", ondelete="SET NULL"), nullable=True, index=True
    )
    kind: Mapped[str] = mapped_column(
        String(16), default="weekly", server_default="weekly", nullable=False
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    steps: Mapped[list] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb"), nullable=False
    )
    due_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(
        String(16), default="assigned", server_default="assigned", nullable=False
    )
    submission_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    feedback: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )
    submitted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    lesson: Mapped[Optional[LessonRecord]] = relationship("LessonRecord")


class ReportShareLink(Base):
    """Отзываемая ссылка на публичный отчёт для родителя."""

    __tablename__ = "report_share_links"
    __table_args__ = (
        Index("ix_report_share_links_student_revoked", "student_id", "revoked_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    student_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_by_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    token_hash: Mapped[str] = mapped_column(
        String(64), unique=True, index=True, nullable=False
    )
    label: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    sections: Mapped[list] = mapped_column(
        JSONB, default=list, server_default=text(
            "'[\"progress\", \"goals\", \"lessons\", \"homework\"]'::jsonb"
        ), nullable=False,
    )
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    last_accessed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    access_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    pin_hash: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    student: Mapped[User] = relationship("User", foreign_keys=[student_id])
    created_by: Mapped[Optional[User]] = relationship("User", foreign_keys=[created_by_id])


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
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    external_task_id: Mapped[Optional[int]] = mapped_column(Integer, index=True, nullable=True)  # taskId из JSON (kompege); None для ручных заданий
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
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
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

    Файл лежит в томе Docker (``settings.MEDIA_ROOT``); в БД — метаданные и
    относительный путь. Раздача — через ``/api/v1/media/{id}`` с проверкой
    доступа к варианту. ``variant_id`` задаёт контекст принадлежности.
    """

    __tablename__ = "media_assets"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    size: Mapped[int] = mapped_column(Integer, nullable=False)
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


# ----------------------------------------------------------------------
# 5. НАЗНАЧЕНИЯ И ПОПЫТКИ РЕШЕНИЯ
# ----------------------------------------------------------------------

class Assignment(Base):
    __tablename__ = "assignments"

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
    starts_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    ends_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    meeting_url: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)
    comment: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    color: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)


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

    answers: Mapped[List["StudentAnswer"]] = relationship("StudentAnswer", back_populates="attempt", cascade="all, delete-orphan")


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
    answered_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)

    attempt: Mapped[TestAttempt] = relationship(TestAttempt, back_populates="answers")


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

    criterion_scores: Mapped[List["ReviewCriterionScore"]] = relationship(
        "ReviewCriterionScore", back_populates="review", cascade="all, delete-orphan"
    )
    annotations: Mapped[List["ReviewAnnotation"]] = relationship(
        "ReviewAnnotation", back_populates="review", cascade="all, delete-orphan"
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
    """Замечание журнала снятых баллов (ТЗ, раздел 10.3).

    Преподаватель выделяет фрагмент ответа (``field`` + ``start``/``end`` +
    ``quote``) либо добавляет замечание без фрагмента. Указывает критерий,
    необязательный элемент эталона, сколько баллов снято (``points_delta``) и
    причину из заготовок или свободным текстом.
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
    # Фрагмент ответа: поле (подпись подполя), позиции [start, end) и цитата.
    field: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    start: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    end: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    quote: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    review: Mapped["Review"] = relationship("Review", back_populates="annotations")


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
