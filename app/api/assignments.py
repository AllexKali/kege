from datetime import datetime
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.api.deps import get_current_user, require_role
from app.models.models import Assignment, Group, TestTemplate, User, group_students
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/v1/assignments", tags=["Assignments"])

# --- Pydantic схемы ---
class AssignmentCreate(BaseModel):
    test_template_id: int = Field(..., description="ID варианта (TestTemplate) для назначения")
    group_id: int = Field(..., description="ID группы, которой назначается вариант")
    deadline: Optional[datetime] = Field(None, description="Срок выполнения (дедлайн)")


class AssignmentResponse(BaseModel):
    id: int
    test_template_id: int
    group_id: Optional[int]
    student_id: Optional[str]
    assigned_by: str
    deadline: Optional[datetime]
    created_at: Optional[datetime] = None

    class Config:
        from_attributes = True


# --- Эндпоинты ---

@router.post("/", response_model=AssignmentResponse, status_code=status.HTTP_201_CREATED)
async def create_assignment(
    assignment_in: AssignmentCreate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher"))  # Назначать могут только учителя
):
    """Назначение варианта (теста) учебной группе"""
    
    # 1. Проверяем, существует ли шаблон теста (вариант)
    template_stmt = select(TestTemplate).where(TestTemplate.id == assignment_in.test_template_id)
    template_res = await session.execute(template_stmt)
    if not template_res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Вариант (TestTemplate) не найден")

    # 2. Проверяем, существует ли группа и принадлежит ли она учителю
    group_stmt = select(Group).where(Group.id == assignment_in.group_id)
    group_res = await session.execute(group_stmt)
    group = group_res.scalar_one_or_none()

    if not group:
        raise HTTPException(status_code=404, detail="Группа не найдена")
    
    if group.teacher_id != current_user.id:
        raise HTTPException(status_code=403, detail="Вы не можете назначать тесты на чужие группы")

    # 3. Создаем назначение
    new_assignment = Assignment(
        test_template_id=assignment_in.test_template_id,
        group_id=assignment_in.group_id,
        assigned_by=current_user.id,
        deadline=assignment_in.deadline
    )

    session.add(new_assignment)
    await session.commit()
    await session.refresh(new_assignment)

    return new_assignment


@router.get("/")
async def get_assignments(
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Получение списка назначений:
    - Учитель видит все назначения, которые он создал.
    - Ученик видит тесты, назначенные на его группы.
    """
    user_roles = [role.name for role in current_user.roles]

    if "teacher" in user_roles or "admin" in user_roles:
        # Учитель видит созданные им назначения
        stmt = select(Assignment).where(Assignment.assigned_by == current_user.id)
    else:
        # Ученик видит назначения для групп, в которых он состоит
        # Находим ID групп текущего ученика через таблицу group_students
        subq = select(group_students.c.group_id).where(group_students.c.student_id == current_user.id)
        stmt = select(Assignment).where(Assignment.group_id.in_(subq))

    result = await session.execute(stmt)
    assignments = result.scalars().all()
    return assignments