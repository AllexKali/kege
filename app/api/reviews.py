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
    MediaAsset,
    Assignment,
    Group,
    Review,
    ReviewAnnotation,
    ReviewEvent,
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
    ReviewEventOut,
    ReviewHistoryResponse,
    ReviewVersionIn,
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
    row = (
        await session.execute(
            select(AnswerAttachment.id, MediaAsset.content_type)
            .join(MediaAsset, MediaAsset.id == AnswerAttachment.media_asset_id)
            .where(
                AnswerAttachment.id == item.attachment_id,
                AnswerAttachment.answer_id == answer.id,
            )
        )
    ).one_or_none()
    if row is None:
        raise HTTPException(status_code=422, detail="Вложение не принадлежит ответу")
    if not (row[1] or "").lower().startswith("image/"):
        raise HTTPException(
            status_code=422,
            detail="Замечание можно привязать только к изображению (MIME image/*)",
        )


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
            selectinload(Review.events),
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
    deducted_by_criterion: dict[uuid.UUID, float] = {}
    for annotation in annotations:
        if annotation.criterion_id is not None:
            deducted_by_criterion[annotation.criterion_id] = (
                deducted_by_criterion.get(annotation.criterion_id, 0.0)
                + float(annotation.points_delta or 0.0)
            )
    return ReviewOut(
        id=review.id,
        status=review.status,
        total_score=review.total_score,
        comment=review.comment,
        reviewer_id=review.reviewer_id,
        completed_at=review.completed_at,
        reopen_count=review.reopen_count,
        version=review.version,
        criterion_scores=[
            CriterionScoreOut(
                id=s.id,
                criterion_id=s.criterion_id,
                criterion_code=s.criterion_code,
                criterion_title=s.criterion_title,
                max_points=s.max_points,
                points=s.points,
                checked_elements=[int(x) for x in (s.checked_elements or [])],
                deducted=deducted_by_criterion.get(s.criterion_id, 0.0),
                reconciled=abs(
                    deducted_by_criterion.get(s.criterion_id, 0.0)
                    - (float(s.max_points) - float(s.points))
                ) <= 1e-6,
            )
            for s in scores
        ],
        annotations=[
            AnnotationOut.model_validate(a).model_copy(
                update={"version": review.version, "review_version": review.version}
            )
            for a in annotations
        ],
        events=[
            ReviewEventOut.model_validate(event).model_copy(
                update={"details": event.payload}
            )
            for event in sorted(review.events, key=lambda e: (e.created_at, str(e.id)))
        ],
    )


def _answer_field_text(answer: StudentAnswer, field: Optional[str], task: Task) -> Optional[str]:
    if field is None:
        return None
    if field == "Краткий ответ":
        return answer.user_answer or ""
    if field == "__code__":
        return answer.code or ""
    payload = answer.payload or {}
    value = payload.get(field)
    if value is None:
        return None
    def flatten(points) -> list[str]:
        lines: list[str] = []
        for point in points:
            if point is None:
                continue
            if not isinstance(point, (dict, list, tuple)):
                raw = str(point)
                if raw.strip():
                    lines.append(raw)
                continue
            node = point if isinstance(point, dict) else {}
            text_value = node.get("text") if isinstance(node, dict) else None
            if isinstance(text_value, str) and text_value.strip():
                lines.append(text_value)
            children = node.get("children") if isinstance(node, dict) else None
            if isinstance(children, list):
                lines.extend(f"  {child}" for child in flatten(children))
        return lines
    if isinstance(value, list):
        if value and any(isinstance(part, (dict, list, tuple)) for part in value):
            return "\n".join(flatten(value))
        return "\n".join(str(part or "") for part in value if str(part or "").strip())
    if isinstance(value, dict):
        return "\n".join(flatten([value]))
    if isinstance(value, tuple):
        return "\n".join(flatten(list(value)))
    return str(value)


def _normalise_quote(value: str) -> str:
    """Сравнивает plain text и rich-text одинаково."""
    value = html.unescape(value or "")
    value = re.sub(
        r"<(?:br|hr)[^>]*>|</(?:p|div|h[1-6]|li|blockquote|pre|tr|figcaption)>",
        "\n", value, flags=re.I,
    )
    value = re.sub(r"<[^>]*>", "", value)
    value = value.replace("\xa0", " ")
    value = re.sub(r"[ \t]+\n", "\n", value)
    value = re.sub(r"\n{3,}", "\n\n", value)
    return value.strip()


def _normalise_part1_answer(value: str) -> str:
    """Повторяет ``formatAnswerLines`` для коротких ответов.

    Позиции аннотаций Части 1 строятся во frontend не по сырой строке, а по
    отформатированному представлению: буквальные ``\\n``, ``\\r`` и ``\\t``
    становятся переводами строк, строки схлопываются и пустые строки
    удаляются. Проверка должна использовать тот же текст.
    """
    value = (value or "").replace("\\n", "\n").replace("\\r", "\n").replace("\\t", "\n")
    return "\n".join(
        line.strip() for line in value.split("\n") if line.strip()
    )


def _check_review_version(review: Review, expected: Optional[int]) -> None:
    if expected is not None and expected != review.version:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "review_version_stale",
                "message": "Проверка уже изменена другим пользователем",
                "current_version": review.version,
            },
        )


def _review_event(
    session: AsyncSession, review: Review, event_type: str, user: User,
    *, annotation_id: Optional[uuid.UUID] = None, payload: Optional[dict] = None,
) -> None:
    session.add(ReviewEvent(
        review_id=review.id, actor_id=user.id, event_type=event_type,
        annotation_id=annotation_id, payload=payload,
    ))


def _validate_annotation(
    item: AnnotationIn,
    *,
    answer: Optional[StudentAnswer] = None,
    task: Optional[Task] = None,
    rubric=None,
) -> None:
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
    if item.start is not None or item.end is not None or item.quote is not None:
        if not item.field:
            raise HTTPException(status_code=422, detail="Для текстового якоря укажите поле ответа")
        if item.start is None or item.end is None:
            raise HTTPException(status_code=422, detail="Для текстового якоря укажите начало и конец")
        if item.start >= item.end:
            raise HTTPException(status_code=422, detail="Диапазон фрагмента должен быть непустым")
        if answer is not None and task is not None:
            text = _answer_field_text(answer, item.field, task)
            if text is None:
                raise HTTPException(status_code=422, detail=f"Поле ответа «{item.field}» не существует")
            if task.part == 1 and item.field == "Краткий ответ":
                text = _normalise_part1_answer(text)
            # Rich-text хранится как HTML, а позиции от frontend относятся к
            # очищенному тексту. Проверяем диапазон в том же представлении,
            # не считая теги символами ответа.
            if re.search(r"<[a-z][^>]*>", text, flags=re.I):
                text = _normalise_quote(text)
            if item.end > len(text):
                item.quote_stale = True
            if item.quote is not None:
                selected = text[item.start:min(item.end, len(text))]
                normalised_quote = _normalise_quote(item.quote)
                normalised_selected = _normalise_quote(selected)
                # Старые клиенты иногда присылали цитату без последнего
                # символа выделения. Считаем такой пограничный случай
                # совместимым; произвольная цитата по-прежнему отклоняется.
                boundary_compatible = (
                    normalised_quote.startswith(normalised_selected)
                    or normalised_selected.startswith(normalised_quote)
                )
                if (
                    item.quote != selected
                    and normalised_quote != normalised_selected
                    and not boundary_compatible
                ):
                    item.quote_stale = True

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
    elif any(value is not None for value in (item.image_x, item.image_y, item.image_width, item.image_height)):
        raise HTTPException(status_code=422, detail="Координаты изображения требуют attachment_id")

    if rubric is not None and item.criterion_id is not None:
        criterion = next((c for c in rubric.criteria if c.id == item.criterion_id), None)
        if criterion is None:
            raise HTTPException(status_code=422, detail="Критерий не принадлежит рубрике задания")
        if item.element_index is not None:
            elements = criterion.elements or []
            if item.element_index >= len(elements):
                raise HTTPException(status_code=422, detail="Индекс элемента критерия не существует")
        if item.points_delta > float(criterion.max_points) + 1e-9:
            raise HTTPException(status_code=422, detail="Снятые баллы превышают максимум критерия")


def _notification_body(value: Optional[str], fallback: str) -> str:
    """Преобразует HTML-комментарий редактора в текст уведомления."""
    if not value:
        return fallback
    text = html.unescape(re.sub(r"<[^>]*>", " ", value))
    text = re.sub(r"\s+", " ", text).strip()
    return text or fallback


async def _review_notification(
    session: AsyncSession,
    *,
    student_id: uuid.UUID,
    answer_id: uuid.UUID,
    attempt_id: uuid.UUID,
) -> Optional[Notification]:
    """Найти уведомление проверки, включая записи старого формата."""
    rows = (
        await session.execute(
            select(Notification)
            .where(
                Notification.user_id == student_id,
                Notification.kind == "review_completed",
                or_(
                    (Notification.entity_type == "answer")
                    & (Notification.entity_id == str(answer_id)),
                    (Notification.entity_type == "attempt")
                    & (Notification.entity_id == str(attempt_id)),
                ),
            )
            .order_by(
                (Notification.entity_type == "attempt").desc(),
                Notification.created_at.asc(),
            )
        )
    ).scalars().all()
    if not rows:
        return None

    notification = rows[0]
    notification.entity_type = "attempt"
    notification.entity_id = str(attempt_id)
    for duplicate in rows[1:]:
        await session.delete(duplicate)
    return notification


async def _apply_review_state(
    session: AsyncSession, review: Review, data: ReviewSaveIn,
    *, answer: Optional[StudentAnswer] = None, task: Optional[Task] = None,
    rubric=None,
) -> float:
    """Баллы критериев и журнал замечаний: полная замена переданными значениями.

    Возвращает итоговый балл (сумму баллов по критериям). Сумму считаем по
    переданным значениям/свежему запросу, а не по загруженной коллекции
    ``review.criterion_scores``: после массового ``delete()`` она устаревает.
    """
    if data.criterion_scores:
        max_score = float(_task_max_points(task)) if task is not None else None
        score_total = 0.0
        rubric_criteria = {criterion.id: criterion for criterion in (rubric.criteria if rubric else [])}
        await session.execute(
            delete(ReviewCriterionScore).where(ReviewCriterionScore.review_id == review.id)
        )
        await session.flush()
        for score in data.criterion_scores:
            if score.criterion_id is not None and rubric is not None and score.criterion_id not in rubric_criteria:
                raise HTTPException(status_code=422, detail="Критерий не принадлежит рубрике задания")
            criterion_max = (
                float(rubric_criteria[score.criterion_id].max_points)
                if score.criterion_id in rubric_criteria
                else float(score.max_points)
            )
            if score.points > criterion_max + 1e-9:
                raise HTTPException(
                    status_code=422,
                    detail=(
                        f"Баллы критерия «{score.criterion_title or score.criterion_code or ''}» "
                        f"({score.points:g}) превышают максимум {criterion_max:g}"
                    ),
                )
            session.add(
                ReviewCriterionScore(
                    review_id=review.id,
                    criterion_id=score.criterion_id,
                    criterion_code=score.criterion_code,
                    criterion_title=score.criterion_title,
                    max_points=criterion_max,
                    points=score.points,
                    checked_elements=[int(x) for x in score.checked_elements] or None,
                )
            )
            score_total += float(score.points)
        await session.flush()
        if max_score is not None and score_total > max_score + 1e-9:
            raise HTTPException(
                status_code=422,
                detail=f"Сумма баллов критериев ({score_total:g}) превышает максимум задания ({max_score:g})",
            )
        total = score_total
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
        incoming_ids = {item.id for item in data.annotations if item.id is not None}
        existing = (
            await session.execute(
                select(ReviewAnnotation).where(ReviewAnnotation.review_id == review.id)
            )
        ).scalars().all()
        existing_by_id = {item.id: item for item in existing}
        unknown = incoming_ids - existing_by_id.keys()
        if unknown:
            raise HTTPException(status_code=422, detail="Замечание не принадлежит этой проверке")
        used_ids: set[uuid.UUID] = set()
        for item in data.annotations:
            _validate_annotation(item, answer=answer, task=task, rubric=rubric)
            target = existing_by_id.get(item.id)
            # Текущий экран проверки присылает payload без id. Сопоставляем
            # такие записи по стабильному якорю, чтобы не менять id журнала.
            if target is None and item.id is None:
                candidates = [
                    row for row in existing
                    if row.id not in used_ids
                    and row.criterion_id == item.criterion_id
                    and row.field == item.field
                    and row.start == item.start
                    and row.end == item.end
                    and row.attachment_id == item.attachment_id
                ]
                if len(candidates) == 1:
                    target = candidates[0]
            if target is None:
                target = _annotation_from(item, review.id)
                session.add(target)
            else:
                used_ids.add(target.id)
                for key, value in item.model_dump(exclude={"id", "version"}).items():
                    setattr(target, key, value)
        # Неприсланные записи удаляются только при явной передаче полного списка.
        retained_ids = incoming_ids | used_ids
        for target in existing:
            if target.id not in retained_ids:
                await session.delete(target)
        await session.flush()

    return total


async def _review_total(session: AsyncSession, review_id: uuid.UUID) -> float:
    return float(
        (
            await session.execute(
                select(func.coalesce(func.sum(ReviewCriterionScore.points), 0.0)).where(
                    ReviewCriterionScore.review_id == review_id
                )
            )
    ).scalar_one()
    )


async def _sync_review_total(
    session: AsyncSession, review: Review, answer: StudentAnswer, task: Task
) -> float:
    """Синхронизирует сохранённый итог с единственным источником баллов."""
    total = (
        float(answer.points or 0.0)
        if task.part == 1
        else await _review_total(session, review.id)
    )
    review.total_score = total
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
    offset: int = Query(0, ge=0),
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
            return ReviewQueueResponse(
                total=0, pending=0, reviewed=0,
                pending_part2=0, reviewed_part2=0, part1_comments=0, items=[],
            )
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
        stmt = stmt.where(Task.exam_number == task_number)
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

    stmt = stmt.order_by(TestAttempt.finished_at.asc(), TestTemplateTask.order.asc(), StudentAnswer.id.asc())
    # Счётчики считаются по полному отфильтрованному набору, но страницу
    # строим отдельно. Это не допускает прежнего O(total * limit) из-за
    # пересоздания множества выбранных строк внутри цикла.
    aggregate_stmt = stmt.with_only_columns(
        Task.part.label("part"),
        Review.status.label("review_status"),
        StudentAnswer.comment.label("answer_comment"),
        maintain_column_froms=True,
    ).order_by(None)
    aggregate_subquery = aggregate_stmt.subquery()
    total = int((await session.execute(
        select(func.count()).select_from(aggregate_subquery)
    )).scalar_one())
    aggregate_rows = (await session.execute(
        select(
            aggregate_subquery.c.part,
            aggregate_subquery.c.review_status,
            func.count().label("count"),
        ).group_by(aggregate_subquery.c.part, aggregate_subquery.c.review_status)
    )).all()
    counts = {(part, review_status): int(count) for part, review_status, count in aggregate_rows}
    rows = (await session.execute(stmt.limit(limit).offset(offset))).all()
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
    pending = sum(count for (part, review_status), count in counts.items()
                  if part == 2 and review_status != _STATUS_DONE)
    reviewed = counts.get((2, _STATUS_DONE), 0)
    pending_part2 = pending
    reviewed_part2 = reviewed
    part1_comments = int((await session.execute(
        select(func.count()).select_from(aggregate_subquery).where(
            aggregate_subquery.c.part == 1,
            func.nullif(func.btrim(aggregate_subquery.c.answer_comment), "").isnot(None),
        )
    )).scalar_one())
    for answer, attempt, task, assignment, username, group_name, order, db_review_status in rows:
        review_status = db_review_status or "none"
        is_done = review_status == _STATUS_DONE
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
    return ReviewQueueResponse(
        total=total, pending=pending, reviewed=reviewed, items=items,
        pending_part2=pending_part2, reviewed_part2=reviewed_part2,
        part1_comments=part1_comments,
    )


@router.get("/{answer_id}/history", response_model=ReviewHistoryResponse)
async def review_history(
    answer_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    """История проверки доступна преподавателю с доступом к ответу."""
    answer = await _load_answer(session, answer_id)
    await _assert_reviewer(session, current_user, answer)
    review = await _review_for_answer(session, answer.id)
    if review is None:
        return ReviewHistoryResponse(total=0, limit=limit, offset=offset, items=[])
    base = select(ReviewEvent).where(ReviewEvent.review_id == review.id)
    total = int((await session.execute(
        select(func.count()).select_from(base.subquery())
    )).scalar_one())
    events = (await session.execute(
        select(ReviewEvent, User.username)
        .outerjoin(User, User.id == ReviewEvent.actor_id)
        .where(ReviewEvent.review_id == review.id)
        .order_by(ReviewEvent.created_at.asc(), ReviewEvent.id.asc())
        .offset(offset).limit(limit)
    )).all()
    return ReviewHistoryResponse(
        total=total, limit=limit, offset=offset,
        items=[
            ReviewEventOut.model_validate(event).model_copy(
                update={
                    "actor_username": username,
                    "details": event.payload,
                }
            )
            for event, username in events
        ],
    )


# ------------------------------------------------------------- экран проверки ---

@router.get("/{answer_id}", response_model=ReviewDetailResponse)
async def get_review_screen(
    answer_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Состояние экрана проверки ответа (ТЗ, раздел 10.2)."""
    answer = (
        await session.execute(
            select(StudentAnswer).where(StudentAnswer.id == answer_id)
        )
    ).scalar_one_or_none()
    if answer is None:
        raise HTTPException(status_code=404, detail="Ответ не найден")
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
    review = (
        await session.execute(
            select(Review)
            .options(selectinload(Review.criterion_scores), selectinload(Review.annotations))
            .where(Review.student_answer_id == answer.id)
            .with_for_update()
        )
    ).scalar_one_or_none()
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
    answer = (
        await session.execute(
            select(StudentAnswer).where(StudentAnswer.id == answer_id).with_for_update()
        )
    ).scalar_one_or_none()
    if answer is None:
        raise HTTPException(status_code=404, detail="Ответ не найден")
    await _assert_reviewer(session, current_user, answer)
    task = await _load_answer_task(session, answer)
    rubric = await _load_rubric(session, task.id)
    for item in data.annotations or []:
        _reject_part1_deduction(task, item)
        await _assert_annotation_attachment(session, answer, item)

    review, created = await _get_or_create_draft(session, answer, current_user)
    _check_review_version(review, data.version)
    total = await _apply_review_state(
        session, review, data, answer=answer, task=task, rubric=rubric
    )
    # В Части 1 балл уже выставлен автопроверкой: проверка учителя — только
    # комментарий и не меняет итог даже в черновике.
    review.total_score = (
        float(answer.points or 0.0) if task.part == 1 else total
    )
    review.version += 1
    _review_event(
        session, review,
        "review_created" if created else "review_saved",
        current_user,
        payload={
            "annotation_count": len(data.annotations) if data.annotations is not None else None,
            "criterion_count": len(data.criterion_scores),
        },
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
    answer = (
        await session.execute(
            select(StudentAnswer).where(StudentAnswer.id == answer_id).with_for_update()
        )
    ).scalar_one_or_none()
    if answer is None:
        raise HTTPException(status_code=404, detail="Ответ не найден")
    await _assert_reviewer(session, current_user, answer)

    attempt = (
        await session.execute(select(TestAttempt).where(TestAttempt.id == answer.attempt_id))
    ).scalar_one()
    task = await _load_answer_task(session, answer)
    rubric = await _load_rubric(session, task.id)
    existing_review = await _review_for_answer(session, answer.id)
    if existing_review is not None and existing_review.status == _STATUS_DONE:
        # Повторный complete идемпотентен: сохранённый результат возвращается
        # даже если клиент повторил запрос со старой версией.
        return _review_out(existing_review)
    for item in data.annotations or []:
        _reject_part1_deduction(task, item)
        await _assert_annotation_attachment(session, answer, item)

    review, _ = await _get_or_create_draft(session, answer, current_user)
    _check_review_version(review, data.version)
    total = await _apply_review_state(
        session, review, data, answer=answer, task=task, rubric=rubric
    )
    if task.part == 2:
        mismatch = False
        deductions = (
            await session.execute(
                select(
                    ReviewAnnotation.criterion_id,
                    func.coalesce(func.sum(ReviewAnnotation.points_delta), 0.0),
                )
                .where(ReviewAnnotation.review_id == review.id)
                .group_by(ReviewAnnotation.criterion_id)
            )
        ).all()
        deducted_by_id = {criterion_id: float(value) for criterion_id, value in deductions}
        score_rows = (
            await session.execute(
                select(
                    ReviewCriterionScore.criterion_id,
                    ReviewCriterionScore.max_points,
                    ReviewCriterionScore.points,
                ).where(ReviewCriterionScore.review_id == review.id)
            )
        ).all()
        score_by_id = {
            criterion_id: (float(max_points), float(points))
            for criterion_id, max_points, points in score_rows
        }
        # Критерий режима deduction может быть представлен только замечанием
        # (без отдельной строки criterion_scores). Учитываем его в сверке,
        # иначе расхождение журнала с максимумом терялось.
        if rubric is not None:
            for criterion in rubric.criteria:
                if criterion.id not in score_by_id and criterion.id in deducted_by_id:
                    score_by_id[criterion.id] = (float(criterion.max_points), 0.0)
        for criterion_id, (max_points, points) in score_by_id.items():
            expected = max_points - points
            if abs(deducted_by_id.get(criterion_id, 0.0) - expected) > 1e-6:
                mismatch = True
                break
        if mismatch and not data.allow_mismatch:
            raise HTTPException(
                status_code=422,
                    detail={
                        "code": "review_mismatch",
                        "message": "Сумма снятых баллов не совпадает с разницей максимума и выставленных баллов; подтвердите allow_mismatch",
                    },
            )
    if task.part == 2:
        max_points = float(_task_max_points(task))
        has_scores = bool(data.criterion_scores) or bool(review.criterion_scores)
        if has_scores:
            # При наличии рубрики статус является производным от баллов.
            # Явное противоречие можно сохранить только с подтверждением,
            # но само значение балла никогда не подменяется статусом.
            derived = (
                STATUS_INCORRECT if total <= 1e-9
                else STATUS_CORRECT if total >= max_points - 1e-9
                else STATUS_PARTIAL
            )
            if data.answer_status is not None and data.answer_status != derived and not data.allow_mismatch:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "code": "review_mismatch",
                        "message": "Статус не соответствует сумме критериев; подтвердите allow_mismatch",
                    },
                )
        else:
            if data.answer_points is not None:
                total = float(data.answer_points)
            if data.answer_status == STATUS_CORRECT:
                total = max_points
            elif data.answer_status == STATUS_INCORRECT:
                total = 0.0
            if total < -1e-9 or total > max_points + 1e-9:
                raise HTTPException(
                    status_code=422,
                    detail=f"Итоговый балл должен быть в диапазоне 0..{max_points:g}",
                )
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
    review.version += 1
    if data.allow_mismatch:
        _review_event(
            session, review, "review_mismatch_confirmed", current_user,
            payload={"total_score": total},
        )
    _review_event(
        session, review, "review_completed", current_user,
        payload={"total_score": total, "allow_mismatch": data.allow_mismatch},
    )

    if task.part == 2:
        title = f"Проверен ответ на задание №{task.number}"
        fallback = f"Учитель выставил {total:g} из {_task_max_points(task):g} баллов."
    else:
        title = f"Комментарий к ответу на задание №{task.number}"
        fallback = "Учитель оставил комментарий к вашему ответу."
    assignment = None
    if attempt.assignment_id is not None:
        assignment = (
            await session.execute(
                select(Assignment).where(Assignment.id == attempt.assignment_id)
            )
        ).scalar_one_or_none()
    if assignment is None or assignment.show_review:
        annotation_count, deducted = (
            await session.execute(
                select(
                    func.count(ReviewAnnotation.id),
                    func.coalesce(func.sum(ReviewAnnotation.points_delta), 0.0),
                ).where(ReviewAnnotation.review_id == review.id)
            )
        ).one()
        body = (
            f"{_notification_body(review.comment, fallback)} "
            f"Замечаний: {int(annotation_count)}; снято баллов: {float(deducted):g}; "
            f"итог: {total:g} из {_task_max_points(task):g}."
        )
        notification = await _review_notification(
            session,
            student_id=attempt.student_id,
            answer_id=answer.id,
            attempt_id=attempt.id,
        )
        if notification is None:
            notification = Notification(
                user_id=attempt.student_id,
                kind="review_completed",
                entity_type="attempt",
                entity_id=str(attempt.id),
            )
            session.add(notification)
        notification.title = title
        notification.body = body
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
        annotations=len(data.annotations or []),
        user_id=str(current_user.id),
    )
    return _review_out(review)


@router.post("/{answer_id}/reopen", response_model=ReviewOut)
async def reopen_review(
    answer_id: uuid.UUID,
    data: Optional[ReviewVersionIn] = None,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Открыть завершённую проверку заново (ТЗ, раздел 10.3)."""
    answer = await _load_answer(session, answer_id)
    await _assert_reviewer(session, current_user, answer)
    review = await _review_for_answer(session, answer.id)
    if review is None or review.status != _STATUS_DONE:
        raise HTTPException(status_code=400, detail="Эта проверка не завершена")
    _check_review_version(review, data.version if data else None)

    attempt = (
        await session.execute(select(TestAttempt).where(TestAttempt.id == answer.attempt_id))
    ).scalar_one()
    task = await _load_answer_task(session, answer)

    review.status = _STATUS_DRAFT
    review.completed_at = None
    review.reopen_count += 1
    review.last_reopened_at = datetime.utcnow()
    review.total_score = 0.0 if task.part == 2 else float(answer.points or 0.0)
    review.version += 1
    _review_event(session, review, "review_reopened", current_user)

    if task.part == 2:
        # Ответ снова ждёт ручной проверки — баллы снимаются до повторного
        # завершения. У Части 1 балл автоматический и не снимается.
        answer.status = STATUS_AWAITING_REVIEW
        answer.is_correct = False
        answer.points = 0.0
        await _touch_attempt_score(session, attempt.id)
    # Обновляем существующее уведомление, чтобы после переоткрытия ученик не
    # переходил по устаревшей завершённой обратной связи. При следующем
    # завершении оно будет переиспользовано тем же answer_id.
    assignment = None
    if attempt.assignment_id is not None:
        assignment = (
            await session.execute(
                select(Assignment).where(Assignment.id == attempt.assignment_id)
            )
        ).scalar_one_or_none()
    if assignment is None or assignment.show_review:
        notification = await _review_notification(
            session,
            student_id=attempt.student_id,
            answer_id=answer.id,
            attempt_id=attempt.id,
        )
        if notification is not None:
            notification.title = "Проверка ответа открыта заново"
            notification.body = (
                "Проверка ответа открыта заново; итог будет обновлён после "
                "повторного завершения."
            )
            notification.read_at = None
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
        quote_stale=data.quote_stale,
        attachment_id=data.attachment_id,
        image_x=data.image_x,
        image_y=data.image_y,
        image_width=data.image_width,
        image_height=data.image_height,
    )


def _annotation_out(annotation: ReviewAnnotation, review: Review) -> AnnotationOut:
    return AnnotationOut.model_validate(annotation).model_copy(
        update={"version": review.version, "review_version": review.version}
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
    _check_review_version(review, data.version)
    _validate_annotation(
        data, answer=answer, task=task,
        rubric=await _load_rubric(session, task.id),
    )
    annotation = _annotation_from(data, review.id)
    session.add(annotation)
    await _sync_review_total(session, review, answer, task)
    review.version += 1
    _review_event(
        session, review, "annotation_added", current_user,
        annotation_id=annotation.id,
        payload={"points_delta": data.points_delta, "field": data.field},
    )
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
    return _annotation_out(annotation, review)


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
    _check_review_version(review, data.version)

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

    _validate_annotation(
        data, answer=answer, task=task,
        rubric=await _load_rubric(session, task.id),
    )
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
    annotation.quote_stale = data.quote_stale
    annotation.attachment_id = data.attachment_id
    annotation.image_x = data.image_x
    annotation.image_y = data.image_y
    annotation.image_width = data.image_width
    annotation.image_height = data.image_height
    await _sync_review_total(session, review, answer, task)
    review.version += 1
    _review_event(
        session, review, "annotation_updated", current_user,
        annotation_id=annotation.id,
        payload={"points_delta": data.points_delta, "field": data.field},
    )
    await session.commit()
    await session.refresh(annotation)
    log_event(
        "annotation_updated", "изменено замечание к ответу",
        answer_id=str(answer.id), annotation_id=str(annotation.id),
        points_delta=data.points_delta, field=data.field,
        user_id=str(current_user.id),
    )
    return _annotation_out(annotation, review)


@router.delete("/{answer_id}/annotations/{annotation_id}")
async def delete_annotation(
    answer_id: uuid.UUID,
    annotation_id: uuid.UUID,
    version: Optional[int] = Query(None, ge=1),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Удалить замечание до завершения проверки."""
    answer = await _load_answer(session, answer_id)
    await _assert_reviewer(session, current_user, answer)
    task = await _load_answer_task(session, answer)

    review = await _review_for_answer(session, answer.id)
    if review is None:
        raise HTTPException(status_code=404, detail="Замечание не найдено")
    if review.status == _STATUS_DONE:
        raise HTTPException(status_code=409, detail="Журнал завершённой проверки изменить нельзя")
    _check_review_version(review, version)

    result = await session.execute(
        delete(ReviewAnnotation).where(
            ReviewAnnotation.id == annotation_id,
            ReviewAnnotation.review_id == review.id,
        )
    )
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="Замечание не найдено")
    await _sync_review_total(session, review, answer, task)
    review.version += 1
    # Удалённая строка больше не может быть указана в FK события; исходный ID
    # сохраняем в payload, а annotation_id оставляем NULL.
    _review_event(
        session, review, "annotation_deleted", current_user,
        payload={"annotation_id": str(annotation_id)},
    )
    await session.commit()
    log_event(
        "annotation_deleted", "удалено замечание к ответу",
        answer_id=str(answer.id), annotation_id=str(annotation_id),
        user_id=str(current_user.id),
    )
    return {
        "message": "Замечание удалено",
        "deleted": True,
        "annotation_id": str(annotation_id),
        "version": review.version,
        "review_version": review.version,
    }
