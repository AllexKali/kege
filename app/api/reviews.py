"""Ручная проверка Части 2: очередь, экран проверки и журнал замечаний.

ТЗ, разделы 10 и 14:

* ``GET  /api/v1/reviews/queue`` — активная очередь и архив проверок, включая
  сохранённые ответы незавершённых попыток (фильтры по группе, назначению,
  варианту, ученику, номеру задания, предмету);
* ``GET  /api/v1/reviews/{answer_id}`` — состояние экрана проверки
  (условие, ответ ученика, рубрика, текущий черновик);
* ``PUT  /api/v1/reviews/{answer_id}`` — сохранить черновик;
* ``POST /api/v1/reviews/{answer_id}/complete`` — завершить проверку;
* ``POST /api/v1/reviews/{answer_id}/reopen`` — открыть завершённую проверку заново;
* ``POST/PATCH/DELETE /api/v1/reviews/{answer_id}/annotations`` — журнал замечаний.

Доступ: администратор — любая работа; учитель — ответы своих учеников по
предметам, к которым у него есть доступ (``can_access_student`` + ``has_subject``).
Ученик проверять не может (результаты видит через разбор попытки).
"""
import uuid
import html
import re
from datetime import datetime
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import delete, exists, func, or_, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from app.api.access import can_access_student, has_subject, is_admin, teacher_subject_codes
from app.api.attempts import _attachment_out, _stimulus_view, _task_max_points
from app.api.deps import require_role
from app.api.rubrics import _load_rubric, _rubric_response
from app.core.business_log import log_event
from app.core.database import get_db
from app.core.grading import STATUS_AWAITING_REVIEW, STATUS_CORRECT, STATUS_INCORRECT, STATUS_PARTIAL
from app.models.models import (
    AnswerAttachment,
    Assignment,
    Group,
    Review,
    ReviewAnnotation,
    ReviewCriterionScore,
    StudentAnswer,
    Task,
    TestAttempt,
    TestTemplate,
    TestTemplateTask,
    Notification,
    User,
    group_students,
)
from app.schemas.review import (
    AnnotationIn,
    AnnotationOut,
    CriterionScoreOut,
    ReviewAnswerInfo,
    ReviewDetailResponse,
    ReviewOut,
    ReviewQueueItem,
    ReviewQueueResponse,
    ReviewSaveIn,
    ReviewTaskInfo,
)

router = APIRouter(prefix="/api/v1/reviews", tags=["Reviews"])

_STATUS_DRAFT = "draft"
_STATUS_DONE = "done"

# JSONB-путь находит хотя бы одно непустое скалярное значение в
# структурированном ответе; строки из одних пробелов считаются пустыми.
_PAYLOAD_CONTENT_PATH = (
    'strict $.** ? (@.type() != "object" && @.type() != "array" '
    '&& @ != null && (@.type() != "string" || @ like_regex "\\\\S"))'
)


def _has_text(column):
    """SQL-условие «в колонке есть непустой текст»."""
    return func.nullif(func.btrim(column), "").isnot(None)


# --- доступ и загрузка -------------------------------------------------------

def _is_staff(user: User) -> bool:
    names = {role.name for role in user.roles}
    return "teacher" in names or "admin" in names


async def _load_answer(session: AsyncSession, answer_id: uuid.UUID) -> StudentAnswer:
    answer = (
        await session.execute(select(StudentAnswer).where(StudentAnswer.id == answer_id))
    ).scalar_one_or_none()
    if answer is None:
        raise HTTPException(status_code=404, detail="Ответ не найден")
    return answer


async def _load_answer_task(session: AsyncSession, answer: StudentAnswer) -> Task:
    task = (
        await session.execute(select(Task).where(Task.id == answer.task_id))
    ).scalar_one_or_none()
    if task is None:
        raise HTTPException(status_code=404, detail="Задание не найдено")
    return task


async def _assert_annotation_attachment(
    session: AsyncSession, answer: StudentAnswer, item: AnnotationIn
) -> None:
    if item.attachment_id is None:
        return
    exists = (
        await session.execute(
            select(AnswerAttachment.id).where(
                AnswerAttachment.id == item.attachment_id,
                AnswerAttachment.answer_id == answer.id,
            )
        )
    ).scalar_one_or_none()
    if exists is None:
        raise HTTPException(status_code=422, detail="Вложение не принадлежит ответу")


def _reject_part1_deduction(task: Task, item: AnnotationIn) -> None:
    """В Части 1 балл ставит автопроверка; учитель может только комментировать."""
    if task.part == 1 and item.points_delta > 0:
        raise HTTPException(
            status_code=422,
            detail=(
                "В задании Части 1 балл выставляется автоматически: "
                "можно оставить комментарий без снятия баллов"
            ),
        )


async def _assert_reviewer(session: AsyncSession, user: User, answer: StudentAnswer) -> None:
    """Проверяет право преподавателя проверять этот ответ (ТЗ, раздел 14)."""
    if not _is_staff(user):
        raise HTTPException(status_code=403, detail="Проверять может только преподаватель")
    if is_admin(user):
        return

    task = (await session.execute(select(Task).where(Task.id == answer.task_id))).scalar_one_or_none()
    attempt = (
        await session.execute(select(TestAttempt).where(TestAttempt.id == answer.attempt_id))
    ).scalar_one_or_none()
    if task is None or attempt is None:
        raise HTTPException(status_code=404, detail="Ответ не найден")

    if not await has_subject(session, user, task.subject):
        raise HTTPException(status_code=403, detail="Нет доступа к предмету задания")
    if not await can_access_student(session, user, attempt.student_id):
        raise HTTPException(status_code=403, detail="Нет доступа к этому ученику")


# --- сериализация ------------------------------------------------------------

async def _review_for_answer(session: AsyncSession, answer_id: uuid.UUID) -> Optional[Review]:
    """Проверка ответа вместе с баллами и журналом (перечитывает из БД)."""
    return (
        await session.execute(
            select(Review)
            .options(
                selectinload(Review.criterion_scores),
                selectinload(Review.annotations),
            )
            .where(Review.student_answer_id == answer_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


def _review_out(review: Optional[Review]) -> Optional[ReviewOut]:
    if review is None:
        return None
    scores = sorted(
        review.criterion_scores,
        key=lambda s: ((s.criterion_code or ""), (s.criterion_title or "")),
    )
    annotations = sorted(review.annotations, key=lambda a: (a.created_at, str(a.id)))
    return ReviewOut(
        id=review.id,
        status=review.status,
        total_score=review.total_score,
        comment=review.comment,
        reviewer_id=review.reviewer_id,
        completed_at=review.completed_at,
        reopen_count=review.reopen_count,
        criterion_scores=[
            CriterionScoreOut(
                id=s.id,
                criterion_id=s.criterion_id,
                criterion_code=s.criterion_code,
                criterion_title=s.criterion_title,
                max_points=s.max_points,
                points=s.points,
                checked_elements=[int(x) for x in (s.checked_elements or [])],
            )
            for s in scores
        ],
        annotations=[AnnotationOut.model_validate(a) for a in annotations],
    )


def _validate_annotation(item: AnnotationIn) -> None:
    has_deduction = item.points_delta > 0
    has_comment = bool((item.comment or "").strip())
    if has_deduction and item.criterion_id is None:
        raise HTTPException(status_code=422, detail="Для снятия баллов укажите критерий")
    if has_deduction and not (item.reason or "").strip():
        raise HTTPException(status_code=422, detail="Для снятия баллов укажите причину")
    if not has_deduction and not has_comment:
        raise HTTPException(
            status_code=422,
            detail="Укажите комментарий или положительное количество снимаемых баллов",
        )
    if item.start is not None and item.end is not None and item.end < item.start:
        raise HTTPException(status_code=422, detail="Конец фрагмента раньше начала")

    # Привязка к изображению и к тексту взаимоисключающи: рамка хранит
    # нормализованные координаты, текстовый фрагмент — позиции в подполе.
    has_text_anchor = any(value is not None for value in (item.field, item.start, item.end, item.quote))
    has_image_anchor = item.attachment_id is not None
    if has_text_anchor and has_image_anchor:
        raise HTTPException(
            status_code=422,
            detail="Замечание не может одновременно ссылаться на текст и на область изображения",
        )
    if has_image_anchor:
        if not all(value is not None for value in (item.image_x, item.image_y, item.image_width, item.image_height)):
            raise HTTPException(status_code=422, detail="Для рамки на изображении укажите координаты области")
        if not (0 <= item.image_x <= 1 and 0 <= item.image_y <= 1):  # type: ignore[operator]
            raise HTTPException(status_code=422, detail="Координаты рамки должны быть в диапазоне 0..1")
        if not (0 < item.image_width <= 1 and 0 < item.image_height <= 1):  # type: ignore[operator]
            raise HTTPException(status_code=422, detail="Размеры рамки должны быть больше нуля")
        if item.image_x + item.image_width > 1 + 1e-9 or item.image_y + item.image_height > 1 + 1e-9:  # type: ignore[operator]
            raise HTTPException(status_code=422, detail="Рамка выходит за пределы изображения")


def _notification_body(value: Optional[str], fallback: str) -> str:
    """Преобразует HTML-комментарий редактора в текст уведомления."""
    if not value:
        return fallback
    text = html.unescape(re.sub(r"<[^>]*>", " ", value))
    text = re.sub(r"\s+", " ", text).strip()
    return text or fallback


async def _apply_review_state(
    session: AsyncSession, review: Review, data: ReviewSaveIn
) -> float:
    """Баллы критериев и журнал замечаний: полная замена переданными значениями.

    Возвращает итоговый балл (сумму баллов по критериям). Сумму считаем по
    переданным значениям/свежему запросу, а не по загруженной коллекции
    ``review.criterion_scores``: после массового ``delete()`` она устаревает.
    """
    if data.criterion_scores:
        await session.execute(
            delete(ReviewCriterionScore).where(ReviewCriterionScore.review_id == review.id)
        )
        await session.flush()
        for score in data.criterion_scores:
            if score.max_points and score.points > score.max_points + 1e-9:
                raise HTTPException(
                    status_code=422,
                    detail=(
                        f"Баллы критерия «{score.criterion_title or score.criterion_code or ''}» "
                        f"({score.points:g}) превышают максимум {score.max_points:g}"
                    ),
                )
            session.add(
                ReviewCriterionScore(
                    review_id=review.id,
                    criterion_id=score.criterion_id,
                    criterion_code=score.criterion_code,
                    criterion_title=score.criterion_title,
                    max_points=score.max_points,
                    points=score.points,
                    checked_elements=[int(x) for x in score.checked_elements] or None,
                )
            )
        await session.flush()
        total = float(sum(score.points for score in data.criterion_scores))
    else:
        # Пустой список баллов не трогает уже выставленное (важно для complete).
        total = float(
            (
                await session.execute(
                    select(func.coalesce(func.sum(ReviewCriterionScore.points), 0.0)).where(
                        ReviewCriterionScore.review_id == review.id
                    )
                )
            ).scalar_one()
        )

    review.comment = data.comment
    await session.flush()

    if data.annotations is not None:
        await session.execute(
            delete(ReviewAnnotation).where(ReviewAnnotation.review_id == review.id)
        )
        await session.flush()
        for item in data.annotations:
            _validate_annotation(item)
            session.add(
                ReviewAnnotation(
                    review_id=review.id,
                    criterion_id=item.criterion_id,
                    criterion_title=item.criterion_title,
                    element_index=item.element_index,
                    element_label=item.element_label,
                    points_delta=item.points_delta,
                    reason=item.reason,
                    comment=item.comment,
                    field=item.field,
                    start=item.start,
                    end=item.end,
                    quote=item.quote,
                    attachment_id=item.attachment_id,
                    image_x=item.image_x,
                    image_y=item.image_y,
                    image_width=item.image_width,
                    image_height=item.image_height,
                )
            )
        await session.flush()

    return total


async def _touch_attempt_score(session: AsyncSession, attempt_id: uuid.UUID) -> None:
    await session.flush()
    attempt = (
        await session.execute(select(TestAttempt).where(TestAttempt.id == attempt_id))
    ).scalar_one()
    total = (
        await session.execute(
            select(func.coalesce(func.sum(StudentAnswer.points), 0.0)).where(
                StudentAnswer.attempt_id == attempt_id
            )
        )
    ).scalar_one()
    attempt.score = float(total)


def _apply_review_result(answer: StudentAnswer, task: Task, total: float) -> None:
    """Переносит итог проверки в строку ответа: статус, баллы, верность."""
    max_points = _task_max_points(task)
    answer.points = total
    if total <= 1e-9:
        answer.status = STATUS_INCORRECT
        answer.is_correct = False
    elif total >= max_points - 1e-9:
        answer.status = STATUS_CORRECT
        answer.is_correct = True
    else:
        answer.status = STATUS_PARTIAL
        answer.is_correct = False
    answer.answered_at = datetime.utcnow()


# ------------------------------------------------------------------ очередь ---

def _accessible_students_subquery(user: User):
    """Подзапрос: id учеников, доступных учителю (созданные или из его групп)."""
    created = select(User.id).where(User.created_by_id == user.id)
    in_groups = (
        select(group_students.c.student_id)
        .join(Group, Group.id == group_students.c.group_id)
        .where(Group.teacher_id == user.id)
    )
    return created.union(in_groups)


@router.get("/queue", response_model=ReviewQueueResponse)
async def review_queue(
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
    group_id: Optional[int] = Query(None, description="Фильтр по группе"),
    assignment_id: Optional[int] = Query(None, description="Фильтр по назначению"),
    test_template_id: Optional[int] = Query(None, description="Фильтр по варианту"),
    student_id: Optional[uuid.UUID] = Query(None, description="Фильтр по ученику"),
    task_number: Optional[int] = Query(None, description="Фильтр по номеру задания"),
    subject: Optional[str] = Query(None, description="Фильтр по предмету"),
    only_pending: bool = Query(True, description="Только работы без завершённой проверки"),
    review_state: Optional[Literal["active", "done", "all"]] = Query(
        None,
        description=(
            "Состав очереди: active — без завершённой проверки, done — архив, "
            "all — всё. Приоритетнее устаревшего only_pending"
        ),
    ),
    has_attachments: Optional[bool] = Query(
        None, description="Только сдачи с файлами (true) или без них (false)"
    ),
    has_code: Optional[bool] = Query(
        None, description="Только сдачи с кодом (true) или без кода (false)"
    ),
    has_comment: Optional[bool] = Query(
        None, description="Только сдачи с комментарием-вопросом"
    ),
    limit: int = Query(500, ge=1, le=2000),
):
    """Активная очередь или архив проверок, включая незавершённые попытки."""
    if not _is_staff(current_user):
        raise HTTPException(status_code=403, detail="Очередь проверки доступна преподавателю")

    attachment_exists = exists(
        select(AnswerAttachment.id).where(
            AnswerAttachment.answer_id == StudentAnswer.id
        )
    )
    code_present = _has_text(StudentAnswer.code)
    comment_present = _has_text(StudentAnswer.comment)
    # Пустой черновик проверять нечего: нужен текст, структура, файл, код
    # или комментарий. Фильтр в SQL не даёт пустым строкам раздувать
    # счётчики и исчерпывать limit.
    answer_has_content = or_(
        _has_text(StudentAnswer.user_answer),
        func.jsonb_path_exists(
            StudentAnswer.payload,
            text(f"'{_PAYLOAD_CONTENT_PATH}'::jsonpath"),
        ),
        code_present,
        comment_present,
        attachment_exists,
    )

    stmt = (
        select(
            StudentAnswer,
            TestAttempt,
            Task,
            Assignment,
            User.username,
            Group.name,
            TestTemplateTask.order,
            Review.status,
        )
        .join(TestAttempt, TestAttempt.id == StudentAnswer.attempt_id)
        .join(Task, Task.id == StudentAnswer.task_id)
        .join(
            TestTemplateTask,
            (TestTemplateTask.test_template_id == TestAttempt.test_template_id)
            & (TestTemplateTask.task_id == Task.id),
        )
        .outerjoin(Assignment, Assignment.id == TestAttempt.assignment_id)
        .outerjoin(Group, Group.id == Assignment.group_id)
        .join(User, User.id == TestAttempt.student_id)
        .outerjoin(Review, Review.student_answer_id == StudentAnswer.id)
        # Учитель может проверять ответ сразу после промежуточного сохранения,
        # не дожидаясь финальной сдачи попытки.
        # Часть 2 (ручная проверка) и ответы Части 1 с файлами, кодом или
        # комментарием — второе нужно только для обратной связи учителя.
        .where(
            or_(
                Task.part == 2,
                StudentAnswer.status == STATUS_AWAITING_REVIEW,
                attachment_exists,
                code_present,
                comment_present,
            ),
            answer_has_content,
        )
        .order_by(TestAttempt.finished_at.asc(), TestTemplateTask.order.asc())
    )

    if not is_admin(current_user):
        codes = await teacher_subject_codes(session, current_user)
        if not codes:
            return ReviewQueueResponse(total=0, pending=0, reviewed=0, items=[])
        stmt = stmt.where(
            TestAttempt.student_id.in_(_accessible_students_subquery(current_user)),
            Task.subject.in_(codes),
        )

    if group_id is not None:
        stmt = stmt.where(Assignment.group_id == group_id)
    if assignment_id is not None:
        stmt = stmt.where(TestAttempt.assignment_id == assignment_id)
    if test_template_id is not None:
        stmt = stmt.where(TestAttempt.test_template_id == test_template_id)
    if student_id is not None:
        stmt = stmt.where(TestAttempt.student_id == student_id)
    if task_number is not None:
        stmt = stmt.where(Task.number == task_number)
    if subject is not None:
        stmt = stmt.where(Task.subject == subject)
    if has_attachments is not None:
        stmt = stmt.where(
            attachment_exists if has_attachments else ~attachment_exists
        )
    if has_code is not None:
        stmt = stmt.where(code_present if has_code else ~code_present)
    if has_comment is not None:
        stmt = stmt.where(comment_present if has_comment else ~comment_present)

    # Архив фильтруем в SQL, а не после выборки: иначе счётчик total растёт,
    # хотя завершённые строки скрыты, а limit может быть исчерпан архивом.
    state = review_state or ("active" if only_pending else "all")
    if state == "active":
        stmt = stmt.where(or_(Review.id.is_(None), Review.status != _STATUS_DONE))
    elif state == "done":
        stmt = stmt.where(Review.status == _STATUS_DONE)

    rows = (await session.execute(stmt.limit(limit))).all()
    answer_ids = [answer.id for answer, *_ in rows]

    attachment_counts: dict[uuid.UUID, int] = {}
    if answer_ids:
        count_rows = await session.execute(
            select(AnswerAttachment.answer_id, func.count(AnswerAttachment.id))
            .where(AnswerAttachment.answer_id.in_(answer_ids))
            .group_by(AnswerAttachment.answer_id)
        )
        attachment_counts = {aid: int(count) for aid, count in count_rows.all()}

    template_ids = {attempt.test_template_id for _, attempt, *_ in rows}
    titles: dict[int, str] = {}
    if template_ids:
        title_rows = await session.execute(
            select(TestTemplate.id, TestTemplate.title).where(TestTemplate.id.in_(template_ids))
        )
        titles = {tid: title for tid, title in title_rows.all()}

    items: list[ReviewQueueItem] = []
    pending = 0
    reviewed = 0
    for answer, attempt, task, assignment, username, group_name, order, db_review_status in rows:
        review_status = db_review_status or "none"
        is_done = review_status == _STATUS_DONE
        if is_done:
            reviewed += 1
        # Ожидают проверки только ответы Части 2. Часть 1 проверена
        # автоматически; её сдача с файлами/кодом/комментарием лишь ждёт
        # необязательной реакции учителя и не считается «на проверке».
        if task.part == 2 and not is_done:
            pending += 1

        finished_at = attempt.finished_at
        # У незавершённой попытки время ожидания считаем от сохранения ответа:
        # вопрос ученика доступен учителю ещё до сдачи всего варианта.
        waiting_since = finished_at or answer.answered_at
        waiting_hours = (
            max(0, int((datetime.utcnow() - waiting_since).total_seconds() // 3600))
            if waiting_since is not None
            else 0
        )
        items.append(
            ReviewQueueItem(
                answer_id=answer.id,
                attempt_id=attempt.id,
                assignment_id=attempt.assignment_id,
                test_template_id=attempt.test_template_id,
                variant_title=titles.get(attempt.test_template_id),
                student_id=attempt.student_id,
                student_username=username,
                group_id=assignment.group_id if assignment else None,
                group_name=group_name,
                task_id=task.id,
                task_number=task.number,
                order=order,
                part=task.part,
                subject=task.subject,
                max_score=_task_max_points(task),
                answered_at=answer.answered_at,
                submitted_at=finished_at,
                review_status=review_status,
                has_attachments=attachment_counts.get(answer.id, 0) > 0,
                has_code=bool((answer.code or "").strip()),
                has_comment=bool((answer.comment or "").strip()),
                waiting_hours=waiting_hours,
            )
        )

    total = len(rows)
    return ReviewQueueResponse(total=total, pending=pending, reviewed=reviewed, items=items)


# ------------------------------------------------------------- экран проверки ---

@router.get("/{answer_id}", response_model=ReviewDetailResponse)
async def get_review_screen(
    answer_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Состояние экрана проверки ответа (ТЗ, раздел 10.2)."""
    answer = await _load_answer(session, answer_id)
    await _assert_reviewer(session, current_user, answer)

    attempt = (
        await session.execute(select(TestAttempt).where(TestAttempt.id == answer.attempt_id))
    ).scalar_one()
    task = (await session.execute(select(Task).where(Task.id == answer.task_id))).scalar_one()

    order = (
        await session.execute(
            select(TestTemplateTask.order).where(
                TestTemplateTask.test_template_id == attempt.test_template_id,
                TestTemplateTask.task_id == task.id,
            )
        )
    ).scalar_one_or_none() or 0

    await session.refresh(task, ["files", "stimulus"])
    task_files = [
        {"id": str(f.id), "name": f.name, "relative_url": f.relative_url} for f in task.files
    ]

    template = (
        await session.execute(
            select(TestTemplate).where(TestTemplate.id == attempt.test_template_id)
        )
    ).scalar_one_or_none()
    student = (
        await session.execute(select(User).where(User.id == attempt.student_id))
    ).scalar_one_or_none()
    assignment = None
    if attempt.assignment_id is not None:
        assignment = (
            await session.execute(select(Assignment).where(Assignment.id == attempt.assignment_id))
        ).scalar_one_or_none()

    rubric = await _load_rubric(session, task.id)
    review = await _review_for_answer(session, answer.id)
    attachments = (
        await session.execute(
            select(AnswerAttachment)
            .options(selectinload(AnswerAttachment.media_asset))
            .where(AnswerAttachment.answer_id == answer.id)
            .order_by(AnswerAttachment.sort_order, AnswerAttachment.created_at)
        )
    ).scalars().all()

    return ReviewDetailResponse(
        answer_id=answer.id,
        attempt_id=attempt.id,
        assignment_id=attempt.assignment_id,
        test_template_id=attempt.test_template_id,
        variant_title=template.title if template else None,
        student_id=attempt.student_id,
        student_username=student.username if student else None,
        show_review=assignment.show_review if assignment else True,
        task=ReviewTaskInfo(
            task_id=task.id,
            order=order,
            number=task.number,
            part=task.part,
            exam_number=task.exam_number,
            answer_type=task.answer_type,
            answer_spec=task.answer_spec,
            text=task.text,
            key=task.key,
            solve_text=task.solve_text,
            stimulus=_stimulus_view(task),
            files=task_files,
            max_score=_task_max_points(task),
        ),
        answer=ReviewAnswerInfo(
            payload=answer.payload,
            user_answer=answer.user_answer,
            answered_at=answer.answered_at,
            comment=answer.comment,
            code=answer.code,
            code_language=answer.code_language,
            attachments=[_attachment_out(item) for item in attachments],
            status=answer.status,
            points=answer.points,
            max_points=_task_max_points(task),
        ),
        rubric=_rubric_response(rubric, task),
        review=_review_out(review),
    )


# ----------------------------------------------------------- сохранение/итог ---

async def _get_or_create_draft(session: AsyncSession, answer: StudentAnswer, user: User) -> tuple[Review, bool]:
    """Возвращает черновик проверки, создавая его при необходимости."""
    review = await _review_for_answer(session, answer.id)
    if review is None:
        review = Review(
            student_answer_id=answer.id, reviewer_id=user.id, status=_STATUS_DRAFT
        )
        session.add(review)
        await session.flush()
        return review, True
    if review.status == _STATUS_DONE:
        raise HTTPException(
            status_code=409,
            detail="Проверка уже завершена — откройте её заново, чтобы изменить",
        )
    return review, False


@router.put("/{answer_id}", response_model=ReviewOut)
async def save_review_draft(
    answer_id: uuid.UUID,
    data: ReviewSaveIn,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Сохранить черновик проверки: баллы по критериям и журнал замечаний целиком."""
    answer = await _load_answer(session, answer_id)
    await _assert_reviewer(session, current_user, answer)
    task = await _load_answer_task(session, answer)
    for item in data.annotations or []:
        _reject_part1_deduction(task, item)

    review, created = await _get_or_create_draft(session, answer, current_user)
    total = await _apply_review_state(session, review, data)
    # В Части 1 балл уже выставлен автопроверкой: проверка учителя — только
    # комментарий и не меняет итог даже в черновике.
    review.total_score = (
        float(answer.points or 0.0) if task.part == 1 else total
    )
    await session.commit()
    review = await _review_for_answer(session, answer.id)

    if created:
        log_event(
            "review_started",
            "проверка ответа начата",
            answer_id=str(answer.id),
            attempt_id=str(answer.attempt_id),
            user_id=str(current_user.id),
        )
    return _review_out(review)


@router.post("/{answer_id}/complete", response_model=ReviewOut)
async def complete_review(
    answer_id: uuid.UUID,
    data: ReviewSaveIn,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Завершить проверку: зафиксировать журнал и выставить итог ответу (ТЗ, 10.2)."""
    answer = await _load_answer(session, answer_id)
    await _assert_reviewer(session, current_user, answer)

    attempt = (
        await session.execute(select(TestAttempt).where(TestAttempt.id == answer.attempt_id))
    ).scalar_one()
    task = await _load_answer_task(session, answer)
    for item in data.annotations or []:
        _reject_part1_deduction(task, item)

    review, _ = await _get_or_create_draft(session, answer, current_user)
    total = await _apply_review_state(session, review, data)
    if task.part == 2:
        if data.answer_status is not None:
            max_points = _task_max_points(task)
            if data.answer_status == STATUS_CORRECT:
                total = max_points
            elif data.answer_status == STATUS_INCORRECT:
                total = 0.0
            elif data.answer_points is not None:
                total = min(float(data.answer_points), max_points)
        _apply_review_result(answer, task, total)
        await _touch_attempt_score(session, attempt.id)
    else:
        # Часть 1: балл выставляет автопроверка, завершение проверки лишь
        # фиксирует комментарий учителя и не меняет статус/баллы ответа.
        total = float(answer.points or 0.0)

    review.total_score = total
    review.status = _STATUS_DONE
    review.completed_at = datetime.utcnow()
    review.reviewer_id = current_user.id

    if task.part == 2:
        title = f"Проверен ответ на задание №{task.number}"
        fallback = f"Учитель выставил {total:g} из {_task_max_points(task):g} баллов."
    else:
        title = f"Комментарий к ответу на задание №{task.number}"
        fallback = "Учитель оставил комментарий к вашему ответу."
    session.add(
        Notification(
            user_id=attempt.student_id,
            kind="review_completed",
            title=title,
            body=_notification_body(review.comment, fallback),
            entity_type="attempt",
            entity_id=str(attempt.id),
        )
    )
    await session.commit()
    review = await _review_for_answer(session, answer.id)

    log_event(
        "review_completed",
        "проверка ответа завершена",
        answer_id=str(answer.id),
        attempt_id=str(attempt.id),
        student_id=str(attempt.student_id),
        subject=task.subject,
        exam_number=task.exam_number,
        score=total,
        max_score=_task_max_points(task),
        annotations=len(data.annotations),
        user_id=str(current_user.id),
    )
    return _review_out(review)


@router.post("/{answer_id}/reopen", response_model=ReviewOut)
async def reopen_review(
    answer_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Открыть завершённую проверку заново (ТЗ, раздел 10.3)."""
    answer = await _load_answer(session, answer_id)
    await _assert_reviewer(session, current_user, answer)

    review = await _review_for_answer(session, answer.id)
    if review is None or review.status != _STATUS_DONE:
        raise HTTPException(status_code=400, detail="Эта проверка не завершена")

    attempt = (
        await session.execute(select(TestAttempt).where(TestAttempt.id == answer.attempt_id))
    ).scalar_one()
    task = await _load_answer_task(session, answer)

    review.status = _STATUS_DRAFT
    review.completed_at = None
    review.reopen_count += 1
    review.last_reopened_at = datetime.utcnow()

    if task.part == 2:
        # Ответ снова ждёт ручной проверки — баллы снимаются до повторного
        # завершения. У Части 1 балл автоматический и не снимается.
        answer.status = STATUS_AWAITING_REVIEW
        answer.is_correct = False
        answer.points = 0.0
        await _touch_attempt_score(session, attempt.id)
    await session.commit()
    review = await _review_for_answer(session, answer.id)

    log_event(
        "review_reopened",
        "проверка ответа открыта заново",
        answer_id=str(answer.id),
        attempt_id=str(attempt.id),
        student_id=str(attempt.student_id),
        reopen_count=review.reopen_count,
        user_id=str(current_user.id),
    )
    return _review_out(review)


# --------------------------------------------------------------- замечания ---

async def _draft_review_for_annotation(session: AsyncSession, answer: StudentAnswer, user: User) -> Review:
    review = await _review_for_answer(session, answer.id)
    if review is None:
        review = Review(student_answer_id=answer.id, reviewer_id=user.id, status=_STATUS_DRAFT)
        session.add(review)
        await session.flush()
        return review
    if review.status == _STATUS_DONE:
        raise HTTPException(
            status_code=409, detail="Журнал завершённой проверки изменить нельзя"
        )
    return review


def _annotation_from(data: AnnotationIn, review_id: uuid.UUID) -> ReviewAnnotation:
    return ReviewAnnotation(
        review_id=review_id,
        criterion_id=data.criterion_id,
        criterion_title=data.criterion_title,
        element_index=data.element_index,
        element_label=data.element_label,
        points_delta=data.points_delta,
        reason=data.reason,
        comment=data.comment,
        field=data.field,
        start=data.start,
        end=data.end,
        quote=data.quote,
        attachment_id=data.attachment_id,
        image_x=data.image_x,
        image_y=data.image_y,
        image_width=data.image_width,
        image_height=data.image_height,
    )


@router.post(
    "/{answer_id}/annotations",
    response_model=AnnotationOut,
    status_code=status.HTTP_201_CREATED,
)
async def add_annotation(
    answer_id: uuid.UUID,
    data: AnnotationIn,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Добавить комментарий и/или снятие баллов к выделенному фрагменту."""
    answer = await _load_answer(session, answer_id)
    await _assert_reviewer(session, current_user, answer)
    task = await _load_answer_task(session, answer)
    _reject_part1_deduction(task, data)
    await _assert_annotation_attachment(session, answer, data)

    review = await _draft_review_for_annotation(session, answer, current_user)
    _validate_annotation(data)
    annotation = _annotation_from(data, review.id)
    session.add(annotation)
    await session.commit()
    await session.refresh(annotation)

    log_event(
        "annotation_added",
        "добавлено замечание к ответу",
        answer_id=str(answer.id),
        criterion_id=str(data.criterion_id) if data.criterion_id else None,
        points_delta=data.points_delta,
        field=data.field,
        user_id=str(current_user.id),
    )
    return AnnotationOut.model_validate(annotation)


@router.patch("/{answer_id}/annotations/{annotation_id}", response_model=AnnotationOut)
async def update_annotation(
    answer_id: uuid.UUID,
    annotation_id: uuid.UUID,
    data: AnnotationIn,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Изменить комментарий и/или снятие баллов до завершения проверки."""
    answer = await _load_answer(session, answer_id)
    await _assert_reviewer(session, current_user, answer)
    task = await _load_answer_task(session, answer)
    _reject_part1_deduction(task, data)
    await _assert_annotation_attachment(session, answer, data)

    review = await _review_for_answer(session, answer.id)
    if review is None:
        raise HTTPException(status_code=404, detail="Замечание не найдено")
    if review.status == _STATUS_DONE:
        raise HTTPException(status_code=409, detail="Журнал завершённой проверки изменить нельзя")

    annotation = (
        await session.execute(
            select(ReviewAnnotation).where(
                ReviewAnnotation.id == annotation_id,
                ReviewAnnotation.review_id == review.id,
            )
        )
    ).scalar_one_or_none()
    if annotation is None:
        raise HTTPException(status_code=404, detail="Замечание не найдено")

    _validate_annotation(data)
    annotation.criterion_id = data.criterion_id
    annotation.criterion_title = data.criterion_title
    annotation.element_index = data.element_index
    annotation.element_label = data.element_label
    annotation.points_delta = data.points_delta
    annotation.reason = data.reason
    annotation.comment = data.comment
    annotation.field = data.field
    annotation.start = data.start
    annotation.end = data.end
    annotation.quote = data.quote
    annotation.attachment_id = data.attachment_id
    annotation.image_x = data.image_x
    annotation.image_y = data.image_y
    annotation.image_width = data.image_width
    annotation.image_height = data.image_height
    await session.commit()
    await session.refresh(annotation)
    return AnnotationOut.model_validate(annotation)


@router.delete("/{answer_id}/annotations/{annotation_id}")
async def delete_annotation(
    answer_id: uuid.UUID,
    annotation_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Удалить замечание до завершения проверки."""
    answer = await _load_answer(session, answer_id)
    await _assert_reviewer(session, current_user, answer)

    review = await _review_for_answer(session, answer.id)
    if review is None:
        raise HTTPException(status_code=404, detail="Замечание не найдено")
    if review.status == _STATUS_DONE:
        raise HTTPException(status_code=409, detail="Журнал завершённой проверки изменить нельзя")

    result = await session.execute(
        delete(ReviewAnnotation).where(
            ReviewAnnotation.id == annotation_id,
            ReviewAnnotation.review_id == review.id,
        )
    )
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="Замечание не найдено")
    await session.commit()
    return {"message": "Замечание удалено", "deleted": True, "annotation_id": str(annotation_id)}
