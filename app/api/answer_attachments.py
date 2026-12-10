"""Вложения ответа ученика: фото решения, PDF, скриншоты (docs/student-submissions.md).

Ученик прикладывает файлы к своему ответу; учитель видит их на экране проверки
и в разборе попытки. Права проверяются по ``answer_id``, а не по варианту:
иначе чужую сдачу увидел бы любой ученик с попыткой по тому же варианту.

Загрузка возможна до сохранения короткого ответа: если строки ответа ещё нет,
создаётся пустая строка-владелец, которая переживёт сдачу благодаря вложениям.
"""
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_current_user
from app.core.business_log import log_event
from app.core.database import get_db
from app.models.models import (
    AnswerAttachment,
    Assignment,
    AttemptTaskConfig,
    Review,
    StudentAnswer,
    Task,
    TestAttempt,
    TestTemplate,
    TestTemplateTask,
    User,
)
from app.schemas.submission import AttachmentOut
from app.services.media_service import (
    MediaValidationError,
    delete_media_file,
    store_media,
)
from app.services.submission_config import (
    effective_submission_config,
    extends_manual_review,
    resolve_submission_config,
)

router = APIRouter(prefix="/api/v1/attempts", tags=["Attempts & Solving"])

ATTACHMENT_KINDS = {"solution", "screenshot", "code", "other"}


def _manual_review_for_task(task: Task, config: dict) -> bool:
    """Часть 1 оценивается сразу; дополнительные каналы не превращают её в pending."""
    if task.part == 1 and task.answer_type != "extended":
        return False
    return extends_manual_review(task, config)


def _attachment_out(attachment: AnswerAttachment) -> AttachmentOut:
    media = attachment.media_asset
    return AttachmentOut(
        id=attachment.id,
        media_id=attachment.media_asset_id,
        filename=media.filename if media else "",
        content_type=media.content_type if media else "application/octet-stream",
        size=media.size if media else 0,
        kind=attachment.kind,
        caption=attachment.caption,
        url=f"/api/v1/media/{attachment.media_asset_id}",
    )


async def _load_attempt(session: AsyncSession, attempt_id: uuid.UUID) -> TestAttempt:
    attempt = (
        await session.execute(select(TestAttempt).where(TestAttempt.id == attempt_id))
    ).scalar_one_or_none()
    if attempt is None:
        raise HTTPException(status_code=404, detail="Попытка не найдена")
    return attempt


async def _load_task(
    session: AsyncSession, attempt: TestAttempt, task_id: uuid.UUID
) -> Task:
    """Задание варианта попытки; чужие задания недоступны."""
    task = (
        await session.execute(
            select(Task)
            .join(TestTemplateTask, TestTemplateTask.task_id == Task.id)
            .where(
                TestTemplateTask.test_template_id == attempt.test_template_id,
                Task.id == task_id,
            )
        )
    ).scalar_one_or_none()
    if task is None:
        raise HTTPException(status_code=404, detail="Задание не относится к варианту")
    return task


async def _effective_config(
    session: AsyncSession, attempt: TestAttempt, task: Task
) -> dict:
    snapshot = (
        await session.execute(
            select(AttemptTaskConfig.submission_config).where(
                AttemptTaskConfig.attempt_id == attempt.id,
                AttemptTaskConfig.task_id == task.id,
            )
        )
    ).scalar_one_or_none()
    if snapshot is not None:
        return effective_submission_config(snapshot)
    variant_config = (
        await session.execute(
            select(TestTemplate.submission_config).where(
                TestTemplate.id == attempt.test_template_id
            )
        )
    ).scalar_one_or_none()
    return resolve_submission_config(variant_config, task.submission_config)


async def _resubmit_allowed(
    session: AsyncSession, attempt: TestAttempt, task: Task, config: dict
) -> bool:
    """Разрешена ли правка уже сданной работы (как у ``PUT /answers``)."""
    if attempt.finished_at is None:
        return True
    if attempt.assignment_id is None:
        return False
    assignment = (
        await session.execute(
            select(Assignment).where(Assignment.id == attempt.assignment_id)
        )
    ).scalar_one_or_none()
    return bool(
        assignment is not None
        and assignment.allow_resubmit_part2
        and extends_manual_review(task, config)
    )


async def _answer_for_update(
    session: AsyncSession,
    attempt: TestAttempt,
    task: Task,
    config: dict,
) -> StudentAnswer:
    """Строка ответа; если её нет — создаём владельца для вложений."""
    answer = (
        await session.execute(
            select(StudentAnswer).where(
                StudentAnswer.attempt_id == attempt.id,
                StudentAnswer.task_id == task.id,
            )
        )
    ).scalar_one_or_none()
    if answer is not None:
        return answer
    answer = StudentAnswer(
        attempt_id=attempt.id,
        task_id=task.id,
        user_answer="",
        is_correct=False,
        status="pending_review" if _manual_review_for_task(task, config) else "incorrect",
        points=0.0,
        answered_at=datetime.utcnow(),
    )
    session.add(answer)
    await session.flush()
    return answer


async def _recalc_attempt_score(session: AsyncSession, attempt_id: uuid.UUID) -> None:
    """После правки сданной работы итог должен учитывать новый статус ответа."""
    score_subquery = (
        select(func.coalesce(func.sum(StudentAnswer.points), 0.0))
        .where(StudentAnswer.attempt_id == attempt_id)
        .scalar_subquery()
    )
    await session.execute(
        update(TestAttempt)
        .where(TestAttempt.id == attempt_id)
        .values(score=score_subquery)
    )


@router.post(
    "/{attempt_id}/answers/{task_id}/attachments",
    response_model=AttachmentOut,
    status_code=status.HTTP_201_CREATED,
)
async def upload_answer_attachment(
    attempt_id: uuid.UUID,
    task_id: uuid.UUID,
    file: UploadFile = File(...),
    kind: str = Form("solution"),
    caption: str = Form(""),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Загружает вложение к ответу ученика (docs/student-submissions.md, §6.1)."""
    attempt = await _load_attempt(session, attempt_id)
    if attempt.student_id != current_user.id:
        raise HTTPException(status_code=403, detail="Это чужая попытка")

    task = await _load_task(session, attempt, task_id)
    config = await _effective_config(session, attempt, task)
    files_cfg = config.get("files") or {}
    if not files_cfg.get("enabled"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Это задание не принимает файлы",
        )
    if not await _resubmit_allowed(session, attempt, task, config):
        raise HTTPException(status_code=400, detail="Эта попытка уже завершена")

    if kind not in ATTACHMENT_KINDS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Неизвестный тип вложения",
        )

    answer = await _answer_for_update(session, attempt, task, config)
    existing_count = (
        await session.execute(
            select(func.count(AnswerAttachment.id)).where(
                AnswerAttachment.answer_id == answer.id
            )
        )
    ).scalar_one()
    max_count = int(files_cfg.get("max_count") or 5)
    if existing_count >= max_count:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"К заданию можно приложить не больше {max_count} файлов",
        )

    data = await file.read()
    max_bytes = int(files_cfg.get("max_bytes") or 0)
    if max_bytes and len(data) > max_bytes:
        limit_mb = max(1, max_bytes // (1024 * 1024))
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Файл больше допустимого размера ({limit_mb} МБ)",
        )

    content_type = (file.content_type or "").lower()
    allowed_types = {
        str(item).lower() for item in files_cfg.get("allowed_types") or []
    }
    if allowed_types and content_type not in allowed_types:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Недопустимый тип файла для этого задания",
        )
    allowed_extensions = {
        str(item).lower() for item in files_cfg.get("allowed_extensions") or []
    }
    if allowed_extensions:
        suffix = ("." + file.filename.rsplit(".", 1)[-1].lower()) if file.filename and "." in file.filename else ""
        if suffix not in allowed_extensions:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Недопустимое расширение файла для этого задания",
            )

    try:
        asset = await store_media(
            filename=file.filename or "answer.bin",
            content_type=content_type,
            data=data,
            subject=task.subject,
            author_id=current_user.id,
            variant_id=attempt.test_template_id,
            answer_id=answer.id,
            scope="answer",
        )
    except MediaValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc

    session.add(asset)
    await session.flush()

    sort_order = existing_count
    attachment = AnswerAttachment(
        answer_id=answer.id,
        media_asset_id=asset.id,
        kind=kind,
        caption=(caption or "").strip()[:255] or None,
        sort_order=sort_order,
    )
    session.add(attachment)

    # Файл после сдачи возвращает ответ на проверку: старая оценка устарела.
    if attempt.finished_at is not None:
        answer.status = "pending_review"
        answer.is_correct = False
        answer.points = 0.0
        await session.execute(delete(Review).where(Review.student_answer_id == answer.id))
        await _recalc_attempt_score(session, attempt.id)

    await session.commit()
    await session.refresh(attachment, ["media_asset"])

    log_event(
        "answer_attachment_uploaded",
        "ученик приложил файл к ответу",
        attempt_id=str(attempt.id),
        task_id=str(task.id),
        answer_id=str(answer.id),
        attachment_id=str(attachment.id),
        size=asset.size,
        content_type=asset.content_type,
        student_id=str(current_user.id),
    )
    return _attachment_out(attachment)


@router.delete(
    "/{attempt_id}/answers/{task_id}/attachments/{attachment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_answer_attachment(
    attempt_id: uuid.UUID,
    task_id: uuid.UUID,
    attachment_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Удаляет вложение и объект из хранилища (§6.1)."""
    attempt = await _load_attempt(session, attempt_id)
    if attempt.student_id != current_user.id:
        raise HTTPException(status_code=403, detail="Это чужая попытка")

    task = await _load_task(session, attempt, task_id)
    config = await _effective_config(session, attempt, task)
    if not await _resubmit_allowed(session, attempt, task, config):
        raise HTTPException(status_code=400, detail="Эта попытка уже завершена")

    attachment = (
        await session.execute(
            select(AnswerAttachment)
            .options(selectinload(AnswerAttachment.media_asset))
            .join(StudentAnswer, StudentAnswer.id == AnswerAttachment.answer_id)
            .where(
                AnswerAttachment.id == attachment_id,
                StudentAnswer.attempt_id == attempt.id,
                StudentAnswer.task_id == task.id,
            )
        )
    ).scalar_one_or_none()
    if attachment is None:
        raise HTTPException(status_code=404, detail="Вложение не найдено")

    media = attachment.media_asset
    await session.delete(attachment)
    if media is not None:
        await session.delete(media)
    await session.commit()

    # Объект в хранилище удаляется отдельно от строки БД.
    if media is not None:
        await delete_media_file(media)

    log_event(
        "answer_attachment_deleted",
        "ученик удалил вложение ответа",
        attempt_id=str(attempt.id),
        task_id=str(task.id),
        attachment_id=str(attachment_id),
        student_id=str(current_user.id),
    )
    return None
