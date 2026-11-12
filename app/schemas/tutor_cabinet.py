"""Схемы кабинета репетитора (MVP, фаза 1)."""
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel, Field


StudentStatus = Literal["active", "paused", "finished"]
GoalStatus = Literal["active", "done", "cancelled"]
PlanStatus = Literal["planned", "in_progress", "done", "cancelled"]
LessonStatus = Literal["planned", "done", "no_show", "cancelled"]
PaidStatus = Literal["unpaid", "paid", "included"]
StudentTaskStatus = Literal["assigned", "submitted", "reviewed", "cancelled"]
StudentTaskKind = Literal["weekly", "lesson", "other"]
ReportSection = Literal["progress", "goals", "lessons", "homework"]
ResourceKind = Literal["link", "file", "board", "video"]


class StudentResource(BaseModel):
    title: str = Field(..., min_length=1, max_length=150)
    url: str = Field(..., min_length=1, max_length=1000)
    kind: ResourceKind = "link"


class TutorProfileUpdate(BaseModel):
    """Частичное обновление кабинетных полей профиля ученика."""

    display_name: Optional[str] = Field(None, max_length=150)
    subject_code: Optional[str] = Field(None, max_length=50)
    status: Optional[StudentStatus] = None
    start_level: Optional[str] = Field(None, max_length=100)
    lesson_format: Optional[str] = Field(None, max_length=200)
    parent_name: Optional[str] = Field(None, max_length=150)
    parent_phone: Optional[str] = Field(None, max_length=50)
    parent_summary: Optional[str] = None
    meeting_url: Optional[str] = Field(None, max_length=1000)
    board_url: Optional[str] = Field(None, max_length=1000)
    resources: Optional[list[StudentResource]] = None
    teacher_note: Optional[str] = None
    started_at: Optional[date] = None


class CabinetProfile(BaseModel):
    id: uuid.UUID
    display_name: Optional[str] = None
    username: Optional[str] = None
    subject_code: Optional[str] = None
    subject_name: Optional[str] = None
    status: StudentStatus = "active"
    start_level: Optional[str] = None
    lesson_format: Optional[str] = None
    parent_name: Optional[str] = None
    parent_phone: Optional[str] = None
    parent_summary: Optional[str] = None
    meeting_url: Optional[str] = None
    board_url: Optional[str] = None
    resources: list[StudentResource] = Field(default_factory=list)
    started_at: Optional[date] = None


class TeacherCabinetProfile(CabinetProfile):
    teacher_note: Optional[str] = None


class GoalCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=255)
    current_value: Optional[str] = Field(None, max_length=100)
    target_value: Optional[str] = Field(None, max_length=100)
    unit: Optional[str] = Field(None, max_length=32)
    deadline: Optional[date] = None
    status: GoalStatus = "active"
    order: int = Field(0, ge=0)


class GoalUpdate(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=255)
    current_value: Optional[str] = Field(None, max_length=100)
    target_value: Optional[str] = Field(None, max_length=100)
    unit: Optional[str] = Field(None, max_length=32)
    deadline: Optional[date] = None
    status: Optional[GoalStatus] = None
    order: Optional[int] = Field(None, ge=0)


class GoalResponse(BaseModel):
    id: int
    student_id: uuid.UUID
    title: str
    current_value: Optional[str] = None
    target_value: Optional[str] = None
    unit: Optional[str] = None
    deadline: Optional[date] = None
    status: GoalStatus = "active"
    order: int = 0
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class ProgressCreate(BaseModel):
    metric_key: str = Field(..., min_length=1, max_length=64)
    label: str = Field(..., min_length=1, max_length=150)
    unit: Optional[str] = Field(None, max_length=32)
    direction: Literal["up", "down"] = "up"
    target_value: Optional[float] = None
    value: float
    measured_at: date
    note: Optional[str] = None


class ProgressResponse(BaseModel):
    id: int
    student_id: uuid.UUID
    metric_key: str
    label: str
    unit: Optional[str] = None
    direction: Literal["up", "down"] = "up"
    target_value: Optional[float] = None
    value: float
    measured_at: date
    note: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


class ProgressPoint(BaseModel):
    value: float
    measured_at: date


class ProgressSeries(BaseModel):
    metric_key: str
    label: str
    unit: Optional[str] = None
    direction: Literal["up", "down"] = "up"
    target_value: Optional[float] = None
    latest: Optional[ProgressPoint] = None
    previous: Optional[ProgressPoint] = None


class PlanItemCreate(BaseModel):
    month: date
    title: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = None
    goal_id: Optional[int] = Field(None, ge=1)
    status: PlanStatus = "planned"
    order: int = Field(0, ge=0)


class PlanItemUpdate(BaseModel):
    month: Optional[date] = None
    title: Optional[str] = Field(None, min_length=1, max_length=255)
    description: Optional[str] = None
    goal_id: Optional[int] = Field(None, ge=1)
    status: Optional[PlanStatus] = None
    order: Optional[int] = Field(None, ge=0)


class PlanItemResponse(BaseModel):
    id: int
    student_id: uuid.UUID
    month: date
    title: str
    description: Optional[str] = None
    goal_id: Optional[int] = None
    goal_title: Optional[str] = None
    status: PlanStatus = "planned"
    order: int = 0
    created_at: datetime
    updated_at: datetime


class PackageCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=150)
    lessons_total: int = Field(..., gt=0)
    amount: Optional[Decimal] = Field(None, max_digits=10, decimal_places=2)
    paid_at: Optional[datetime] = None
    starts_on: Optional[date] = None
    ends_on: Optional[date] = None
    status: Literal["active", "finished", "cancelled"] = "active"
    note: Optional[str] = None


class PackageUpdate(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=150)
    lessons_total: Optional[int] = Field(None, gt=0)
    amount: Optional[Decimal] = Field(None, max_digits=10, decimal_places=2)
    paid_at: Optional[datetime] = None
    starts_on: Optional[date] = None
    ends_on: Optional[date] = None
    status: Optional[Literal["active", "finished", "cancelled"]] = None
    note: Optional[str] = None


class PackageResponse(BaseModel):
    id: int
    student_id: uuid.UUID
    title: str
    lessons_total: int
    lessons_used: int = 0
    lessons_remaining: int = 0
    amount: Optional[Decimal] = None
    paid_at: Optional[datetime] = None
    starts_on: Optional[date] = None
    ends_on: Optional[date] = None
    status: Literal["active", "finished", "cancelled"] = "active"
    note: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class LessonRecordUpdate(BaseModel):
    topic: Optional[str] = Field(None, max_length=255)
    status: LessonStatus = "planned"
    paid_status: PaidStatus = "unpaid"
    package_id: Optional[int] = Field(None, ge=1)
    price: Optional[Decimal] = Field(None, max_digits=10, decimal_places=2)
    paid_at: Optional[datetime] = None
    homework_text: Optional[str] = None
    mastery: Optional[int] = Field(None, ge=1, le=5)
    teacher_note: Optional[str] = None


class LessonResponse(BaseModel):
    id: Optional[int] = None
    event_id: int
    occurrence_start: datetime
    title: str
    starts_at: datetime
    ends_at: Optional[datetime] = None
    meeting_url: Optional[str] = None
    topic: Optional[str] = None
    status: LessonStatus = "planned"
    paid_status: PaidStatus = "unpaid"
    package_id: Optional[int] = None
    price: Optional[Decimal] = None
    paid_at: Optional[datetime] = None
    homework_text: Optional[str] = None
    mastery: Optional[int] = None
    teacher_note: Optional[str] = None


class StudentTaskCreate(BaseModel):
    lesson_id: Optional[int] = Field(None, ge=1)
    kind: StudentTaskKind = "weekly"
    title: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = None
    steps: list[str] = Field(default_factory=list)
    due_at: Optional[datetime] = None
    status: StudentTaskStatus = "assigned"


class StudentTaskUpdate(BaseModel):
    lesson_id: Optional[int] = Field(None, ge=1)
    kind: Optional[StudentTaskKind] = None
    title: Optional[str] = Field(None, min_length=1, max_length=255)
    description: Optional[str] = None
    steps: Optional[list[str]] = None
    due_at: Optional[datetime] = None
    status: Optional[StudentTaskStatus] = None
    feedback: Optional[str] = None


class StudentTaskResponse(BaseModel):
    id: int
    student_id: uuid.UUID
    lesson_id: Optional[int] = None
    kind: StudentTaskKind = "weekly"
    title: str
    description: Optional[str] = None
    steps: list[str] = Field(default_factory=list)
    due_at: Optional[datetime] = None
    status: StudentTaskStatus = "assigned"
    submission_text: Optional[str] = None
    feedback: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    submitted_at: Optional[datetime] = None
    reviewed_at: Optional[datetime] = None


class StudentTaskSubmit(BaseModel):
    submission_text: str = Field(..., min_length=1, max_length=50000)


class ReportShareLinkCreate(BaseModel):
    label: Optional[str] = Field(None, max_length=150)
    sections: list[ReportSection] = Field(
        default_factory=lambda: ["progress", "goals", "lessons", "homework"]
    )
    expires_in_days: int = Field(30, ge=1, le=180)


class ReportShareLinkResponse(BaseModel):
    id: int
    student_id: uuid.UUID
    label: Optional[str] = None
    sections: list[ReportSection]
    expires_at: Optional[datetime] = None
    revoked_at: Optional[datetime] = None
    last_accessed_at: Optional[datetime] = None
    access_count: int = 0
    created_at: datetime

    class Config:
        from_attributes = True


class ReportShareLinkCreated(ReportShareLinkResponse):
    token: str
    url: str


class PublicGoal(BaseModel):
    title: str
    current_value: Optional[str] = None
    target_value: Optional[str] = None
    unit: Optional[str] = None
    deadline: Optional[date] = None
    status: GoalStatus = "active"


class PublicReportStudent(BaseModel):
    display_name: str
    subject_name: Optional[str] = None


class PublicReportLesson(BaseModel):
    starts_at: datetime
    title: str
    topic: Optional[str] = None
    status: LessonStatus = "planned"


class PublicReportLessons(BaseModel):
    attended: int = 0
    missed: int = 0
    next: list[PublicReportLesson] = Field(default_factory=list)


class PublicReportHomework(BaseModel):
    done: int = 0
    pending: int = 0


class PublicReport(BaseModel):
    student: PublicReportStudent
    parent_summary: Optional[str] = None
    progress: list[ProgressSeries] = Field(default_factory=list)
    goals: list[PublicGoal] = Field(default_factory=list)
    lessons: Optional[PublicReportLessons] = None
    homework: Optional[PublicReportHomework] = None
    updated_at: Optional[datetime] = None


class TutorOverviewStudent(BaseModel):
    id: uuid.UUID
    display_name: str
    username: str
    subject_name: Optional[str] = None
    status: StudentStatus = "active"
    next_lesson_at: Optional[datetime] = None
    unpaid_lessons: int = 0
    overdue_tasks: int = 0
    days_without_progress: Optional[int] = None


class TutorOverview(BaseModel):
    students: list[TutorOverviewStudent] = Field(default_factory=list)
    today_lessons: int = 0
    unpaid_lessons: int = 0
    overdue_tasks: int = 0
    students_without_progress: int = 0


class CabinetResponse(BaseModel):
    student: TeacherCabinetProfile
    goals: list[GoalResponse] = Field(default_factory=list)
    progress: list[ProgressSeries] = Field(default_factory=list)
    plan: list[PlanItemResponse] = Field(default_factory=list)
    next_lessons: list[LessonResponse] = Field(default_factory=list)
    unpaid_lessons: list[LessonResponse] = Field(default_factory=list)
    packages: list[PackageResponse] = Field(default_factory=list)
    tasks: list[StudentTaskResponse] = Field(default_factory=list)
    report_links: list[ReportShareLinkResponse] = Field(default_factory=list)


class StudentCabinetResponse(BaseModel):
    student: CabinetProfile
    goals: list[GoalResponse] = Field(default_factory=list)
    progress: list[ProgressSeries] = Field(default_factory=list)
    plan: list[PlanItemResponse] = Field(default_factory=list)
    next_lessons: list[LessonResponse] = Field(default_factory=list)
    packages: list[PackageResponse] = Field(default_factory=list)
    tasks: list[StudentTaskResponse] = Field(default_factory=list)
