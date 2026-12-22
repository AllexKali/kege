import secrets
from datetime import date, datetime, timedelta
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import delete, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

import uuid
from app.core.database import get_db
from app.api.deps import get_current_user, require_role
from app.models.models import (
    Assignment, CalendarEvent, CalendarEventOverride, CalendarHomework, CalendarLessonRecord,
    Group, StudentAnswer, TeacherGradeScale, TestAttempt, TestTemplateTask, User,
)
from app.api.calendar import _event_occurrences
from app.services.attempt_scoring import (
    effective_attempt_score,
    load_graded_scores_by_attempt,
)
from app.services.homework_stats import (
    journal_attempt_fields,
    load_last_physical_attempts,
    load_last_stat_eligible_attempts,
    load_solved_task_ids,
)
from app.services.stat_eligibility import normalize_mode
from app.services.journal_grade_columns import build_grade_columns_payload
from pydantic import BaseModel, Field, model_validator

router = APIRouter(prefix="/api/v1/groups", tags=["Groups"])

# --- Pydantic схемы для групп ---
class GroupCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=150, description="Название группы (например, 11 класс Информатика)")

class GroupJoin(BaseModel):
    invite_code: str = Field(..., min_length=4, max_length=20, description="Инвайт-код для вступления")

class GroupResponse(BaseModel):
    id: int
    name: str
    invite_code: str
    teacher_id: uuid.UUID

    class Config:
        from_attributes = True


class GroupStudent(BaseModel):
    """Ученик в составе группы (без sensitive-полей)."""
    id: uuid.UUID
    username: str

    class Config:
        from_attributes = True


class GroupDetailResponse(BaseModel):
    """Группа с полным списком учеников."""
    id: int
    name: str
    invite_code: str
    teacher_id: uuid.UUID
    students: List[GroupStudent] = []

    class Config:
        from_attributes = True


# --- Эндпоинты ---

@router.post("/", response_model=GroupResponse, status_code=status.HTTP_201_CREATED)
async def create_group(
    group_in: GroupCreate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher"))  # Создавать могут только учителя
):
    """Создание новой учебной группы преподавателем"""
    # Генерируем уникальный короткий инвайт-код (например: 8 символов)
    invite_code = secrets.token_urlsafe(6)

    new_group = Group(
        name=group_in.name,
        teacher_id=current_user.id,
        invite_code=invite_code
    )

    session.add(new_group)
    await session.commit()
    await session.refresh(new_group)

    return new_group


@router.post("/join")
async def join_group(
    join_data: GroupJoin,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)  # Любой авторизованный пользователь (ученик)
):
    """Присоединение к группе по инвайт-коду"""
    # Ищем группу по коду
    stmt = select(Group).options(selectinload(Group.students)).where(Group.invite_code == join_data.invite_code)
    result = await session.execute(stmt)
    group = result.scalar_one_or_none()

    if not group:
        raise HTTPException(status_code=404, detail="Группа с таким инвайт-кодом не найдена")

    # Проверяем, не состоит ли ученик уже в этой группе
    if current_user in group.students:
        raise HTTPException(status_code=400, detail="Вы уже состоите в этой группе")

    # Добавляем студента в группу
    group.students.append(current_user)
    await session.commit()

    return {"message": f"Вы успешно присоединились к группе '{group.name}'"}

class AddStudentDirectly(BaseModel):
    username: Optional[str] = Field(None, min_length=1, description="Логин ученика (приоритетный способ)")
    student_id: Optional[uuid.UUID] = Field(None, description="ID ученика (альтернатива username)")

    @model_validator(mode="after")
    def check_identifier(self):
        if not self.username and not self.student_id:
            raise ValueError("Укажите username или student_id")
        return self


@router.get("/{group_id}", response_model=GroupDetailResponse)
async def get_group_details(
    group_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Детали группы вместе со списком учеников.

    Доступ: владелец-учитель, админ или ученик — участник этой группы.
    """
    stmt = select(Group).options(selectinload(Group.students)).where(Group.id == group_id)
    group = (await session.execute(stmt)).scalar_one_or_none()
    if not group:
        raise HTTPException(status_code=404, detail="Группа не найдена")

    user_roles = [role.name for role in current_user.roles]
    is_owner = group.teacher_id == current_user.id
    is_admin = "admin" in user_roles

    # Состав группы доступен только преподавателю-владельцу и администратору.
    # Ученики видят лишь названия своих групп (GET /groups/), без списка участников.
    if not (is_owner or is_admin):
        raise HTTPException(status_code=403, detail="Состав группы доступен только преподавателю группы")

    return group


@router.post("/{group_id}/students")
async def add_student_to_group(
    group_id: int,
    data: AddStudentDirectly,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher"))  # Только преподаватель группы
):
    """
    Прямое добавление ученика в группу преподавателем.

    Ученика можно указать по `username` (удобно для учителя) или по `student_id`.
    """
    
    # 1. Проверяем, существует ли группа и принадлежит ли она этому учителю
    group_stmt = select(Group).options(selectinload(Group.students)).where(Group.id == group_id)
    group_result = await session.execute(group_stmt)
    group = group_result.scalar_one_or_none()

    if not group:
        raise HTTPException(status_code=404, detail="Группа не найдена")

    if group.teacher_id != current_user.id and "admin" not in [r.name for r in current_user.roles]:
        raise HTTPException(status_code=403, detail="Вы не можете управлять чужой группой")

    # 2. Ищем ученика — по username (приоритет) либо по id
    if data.username:
        student_stmt = select(User).where(User.username == data.username)
    else:
        student_stmt = select(User).where(User.id == data.student_id)
    student = (await session.execute(student_stmt)).scalar_one_or_none()

    if not student:
        raise HTTPException(status_code=404, detail="Ученик не найден")

    # 3. Проверяем, не состоит ли он уже в группе
    if student in group.students:
        raise HTTPException(status_code=400, detail="Этот ученик уже состоит в группе")

    # 4. Добавляем ученика
    group.students.append(student)
    await session.commit()

    return {"message": f"Ученик '{student.username}' успешно добавлен в группу '{group.name}'"}


@router.delete("/{group_id}/students/{student_id}")
async def remove_student_from_group(
    group_id: int,
    student_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Исключение ученика из группы (владелец группы или супер-администратор)."""
    group_stmt = select(Group).options(selectinload(Group.students)).where(Group.id == group_id)
    group = (await session.execute(group_stmt)).scalar_one_or_none()
    if not group:
        raise HTTPException(status_code=404, detail="Группа не найдена")

    if group.teacher_id != current_user.id and "admin" not in [r.name for r in current_user.roles]:
        raise HTTPException(status_code=403, detail="Вы не можете управлять чужой группой")

    student = next((s for s in group.students if s.id == student_id), None)
    if not student:
        raise HTTPException(status_code=404, detail="Этот ученик не состоит в группе")

    group.students.remove(student)
    await session.commit()

    return {"message": f"Ученик '{student.username}' исключён из группы '{group.name}'"}


class GroupUpdate(BaseModel):
    name: str = Field(..., min_length=1, max_length=150, description="Новое название группы")


@router.patch("/{group_id}", response_model=GroupResponse)
async def update_group(
    group_id: int,
    data: GroupUpdate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Переименование группы (владелец или супер-администратор)."""
    group = (await session.execute(select(Group).where(Group.id == group_id))).scalar_one_or_none()
    if not group:
        raise HTTPException(status_code=404, detail="Группа не найдена")

    if group.teacher_id != current_user.id and "admin" not in [r.name for r in current_user.roles]:
        raise HTTPException(status_code=403, detail="Вы не можете управлять чужой группой")

    group.name = data.name
    await session.commit()
    await session.refresh(group)
    return group


@router.delete("/{group_id}")
async def delete_group(
    group_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """
    Удаление группы (владелец или супер-администратор).

    Каскадно удаляются членство учеников и назначения этой группы;
    история попыток сохраняется (у попыток обнуляется `assignment_id`).
    """
    group = (await session.execute(select(Group).where(Group.id == group_id))).scalar_one_or_none()
    if not group:
        raise HTTPException(status_code=404, detail="Группа не найдена")

    if group.teacher_id != current_user.id and "admin" not in [r.name for r in current_user.roles]:
        raise HTTPException(status_code=403, detail="Вы не можете управлять чужой группой")

    name = group.name
    await session.execute(delete(Group).where(Group.id == group_id))
    await session.commit()
    return {"message": f"Группа '{name}' удалена", "deleted": True, "group_id": group_id}


@router.get("/{group_id}/journal")
async def get_group_journal(
    group_id: int,
    date_from: date | None = None,
    date_to: date | None = None,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Журнал группы: ученики, занятия периода и отметки посещаемости/оценок."""
    group_stmt = select(Group).options(selectinload(Group.students)).where(Group.id == group_id)
    group = (await session.execute(group_stmt)).scalar_one_or_none()
    if not group:
        raise HTTPException(status_code=404, detail="Группа не найдена")
    if group.teacher_id != current_user.id and "admin" not in [r.name for r in current_user.roles]:
        raise HTTPException(status_code=403, detail="Вы не можете просматривать эту группу")

    date_to = date_to or datetime.utcnow().date()
    # Включительный период: последние 30 календарных дней включают date_to.
    date_from = date_from or (date_to - timedelta(days=29))
    if date_from > date_to:
        raise HTTPException(status_code=422, detail="Некорректный период")
    start = datetime.combine(date_from, datetime.min.time())
    end = datetime.combine(date_to + timedelta(days=1), datetime.min.time())

    students = sorted(group.students, key=lambda s: (s.username or "").lower())
    student_ids = [s.id for s in students]

    events = (await session.execute(
        select(CalendarEvent).where(CalendarEvent.group_id == group_id).order_by(CalendarEvent.starts_at)
    )).scalars().all()
    event_ids = [e.id for e in events]

    overrides_by_event: dict[int, dict[datetime, CalendarEventOverride]] = {}
    if event_ids:
        overrides = (await session.execute(
            select(CalendarEventOverride).where(CalendarEventOverride.event_id.in_(event_ids))
        )).scalars().all()
        for ov in overrides:
            overrides_by_event.setdefault(ov.event_id, {})[ov.occurrence_start] = ov

    lessons: list[dict] = []
    for event in events:
        for occurrence_start, occurrence_end in _event_occurrences(event, start, end):
            ov = overrides_by_event.get(event.id, {}).get(occurrence_start)
            if ov and ov.is_cancelled:
                continue
            actual_start = ov.starts_at if ov and ov.starts_at is not None else occurrence_start
            actual_end = ov.ends_at if ov and ov.ends_at is not None else occurrence_end
            title = (ov.title if ov and ov.title is not None else event.title) or event.event_type
            lessons.append({
                "event_id": event.id,
                "occurrence_start": actual_start.isoformat(),
                "original_occurrence_start": occurrence_start.isoformat(),
                "ends_at": actual_end.isoformat() if actual_end else None,
                "title": title,
                "event_type": event.event_type,
            })
    lessons.sort(key=lambda x: x["occurrence_start"])

    records = []
    if student_ids and event_ids:
        rows = (await session.execute(
            select(CalendarLessonRecord).where(
                CalendarLessonRecord.calendar_event_id.in_(event_ids),
                CalendarLessonRecord.student_id.in_(student_ids),
            )
        )).scalars().all()
        lesson_keys = {(l["event_id"], l["original_occurrence_start"]) for l in lessons}
        for row in rows:
            key = (row.calendar_event_id, row.occurrence_start.isoformat())
            if key not in lesson_keys:
                continue
            records.append({
                "student_id": str(row.student_id),
                "calendar_event_id": row.calendar_event_id,
                "occurrence_start": row.occurrence_start.isoformat(),
                "attendance": row.attendance,
                "grade": row.grade,
            })

    homework: list[dict] = []
    homework_status: list[dict] = []
    if event_ids:
        lesson_keys = {(l["event_id"], l["original_occurrence_start"]) for l in lessons}
        hw_rows = (await session.execute(
            select(CalendarHomework).where(CalendarHomework.event_id.in_(event_ids)).order_by(CalendarHomework.sort_order, CalendarHomework.id)
        )).scalars().all()
        active_homework: list[CalendarHomework] = []
        for hw in hw_rows:
            key = (hw.event_id, hw.occurrence_start.isoformat())
            if key not in lesson_keys:
                continue
            homework.append({
                "id": hw.id,
                "event_id": hw.event_id,
                "occurrence_start": hw.occurrence_start.isoformat(),
                "assignment_id": hw.assignment_id,
                "variant_id": hw.variant_id,
                "title": hw.title,
            })
            if hw.assignment_id and student_ids:
                active_homework.append(hw)

        assignment_ids = sorted({
            hw.assignment_id for hw in active_homework if hw.assignment_id is not None
        })
        assignments_by_id: dict[int, Assignment] = {}
        total_tasks_by_template: dict[int, int] = {}
        if assignment_ids:
            assignments = (await session.execute(
                select(Assignment).where(Assignment.id.in_(assignment_ids))
            )).scalars().all()
            assignments_by_id = {assignment.id: assignment for assignment in assignments}
            template_ids = {assignment.test_template_id for assignment in assignments}
            if template_ids:
                total_rows = (await session.execute(
                    select(TestTemplateTask.test_template_id, func.count())
                    .where(TestTemplateTask.test_template_id.in_(template_ids))
                    .group_by(TestTemplateTask.test_template_id)
                )).all()
                total_tasks_by_template = {
                    template_id: int(count) for template_id, count in total_rows
                }

        # Общая с индивидуальным журналом mode-aware логика: trainer-черновик
        # участвует в прогрессе/ДЗ, live-only exam/simulation не перекрывает
        # сданный результат.
        last_eligible = await load_last_stat_eligible_attempts(
            session, assignment_ids, student_ids
        )
        last_physical = await load_last_physical_attempts(
            session, assignment_ids, student_ids
        )
        selected_attempt_ids = [attempt.id for attempt in last_eligible.values()]
        solved_task_ids = await load_solved_task_ids(session, selected_attempt_ids)
        graded_scores = await load_graded_scores_by_attempt(
            session,
            [attempt.id for attempt in last_eligible.values() if attempt.finished_at is None],
        )

        for hw in active_homework:
            assignment = assignments_by_id.get(hw.assignment_id)
            if not assignment:
                continue
            total_tasks = total_tasks_by_template.get(assignment.test_template_id, 0)
            mode = normalize_mode(assignment.mode)
            for student in students:
                attempt = last_eligible.get((assignment.id, student.id))
                physical_attempt = last_physical.get((assignment.id, student.id))
                solved_tasks = len(solved_task_ids.get(attempt.id, ())) if attempt else 0
                submitted = False
                on_time = False
                if attempt:
                    due = hw.occurrence_start
                    completed = total_tasks > 0 and solved_tasks >= total_tasks
                    # Срок ДЗ — дата занятия в календаре; выполнено — по количеству решённых заданий.
                    submitted = completed
                    if completed:
                        on_time = attempt.finished_at <= due if attempt.finished_at else True
                    else:
                        on_time = False
                # Статус — по последней физической попытке (включая live-only),
                # прогресс/содержимое/балл — по последней stat-eligible.
                attempt_fields = journal_attempt_fields(physical_attempt, mode)
                homework_status.append({
                    "homework_id": hw.id,
                    "student_id": str(student.id),
                    "total_tasks": int(total_tasks),
                    "solved_tasks": int(solved_tasks),
                    "submitted": submitted,
                    "on_time": on_time,
                    "score": effective_attempt_score(
                        attempt, mode, graded_scores.get(attempt.id)
                    ) if attempt is not None else None,
                    **attempt_fields,
                })

    scale = await session.scalar(select(TeacherGradeScale).where(TeacherGradeScale.teacher_id == group.teacher_id))
    scale_min = scale.min_value if scale else 1
    scale_max = scale.max_value if scale else 5
    lesson_dt_keys = {
        (int(l["event_id"]), datetime.fromisoformat(l["original_occurrence_start"]))
        for l in lessons
    }
    grade_payload = await build_grade_columns_payload(
        session,
        lesson_dt_keys,
        student_ids,
        scale_min,
        scale_max,
    )
    return {
        "group": {"id": group.id, "name": group.name},
        "period_from": date_from.isoformat(),
        "period_to": date_to.isoformat(),
        "scale": {"min_value": scale_min, "max_value": scale_max},
        "students": [{"id": str(s.id), "username": s.username} for s in students],
        "lessons": lessons,
        "records": records,
        "homework": homework,
        "homework_status": homework_status,
        **grade_payload,
    }


@router.get("/", response_model=List[GroupResponse])
async def get_my_groups(
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Получение списка групп (для учителя — созданные им, для ученика — в которых он состоит)"""
    user_roles = [role.name for role in current_user.roles]

    if "teacher" in user_roles or "admin" in user_roles:
        stmt = select(Group).options(selectinload(Group.students)).where(Group.teacher_id == current_user.id)
        result = await session.execute(stmt)
        return result.scalars().all()
    else:
        # Для ученика подгружаем группы через связь
        stmt = select(User).options(selectinload(User.groups)).where(User.id == current_user.id)
        result = await session.execute(stmt)
        user = result.scalar_one_or_none()
        return user.groups if user else []


