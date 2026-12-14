"""Лента уведомлений ученика и отметка прочитанных сообщений."""
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.models import Notification, StudentAnswer, User
from app.schemas.notification import NotificationListResponse, NotificationOut


router = APIRouter(prefix="/api/v1/notifications", tags=["Notifications"])


async def _notification_out(session: AsyncSession, notification: Notification) -> NotificationOut:
    """Возвращает единый entity=attempt и для старых answer-уведомлений."""
    output = NotificationOut.model_validate(notification)
    if notification.entity_type == "answer" and notification.entity_id:
        try:
            answer_id = uuid.UUID(notification.entity_id)
        except ValueError:
            return output
        attempt_id = (
            await session.execute(
                select(StudentAnswer.attempt_id).where(StudentAnswer.id == answer_id)
            )
        ).scalar_one_or_none()
        if attempt_id:
            output.entity_type = "attempt"
            output.entity_id = str(attempt_id)
    return output


@router.get("", response_model=NotificationListResponse)
@router.get("/", response_model=NotificationListResponse, include_in_schema=False)
async def list_notifications(
    unread_only: bool = Query(False),
    limit: int = Query(50, ge=1, le=200),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    stmt = (
        select(Notification)
        .where(Notification.user_id == current_user.id)
        .order_by(Notification.created_at.desc())
        .limit(limit)
    )
    if unread_only:
        stmt = stmt.where(Notification.read_at.is_(None))
    rows = (await session.execute(stmt)).scalars().all()
    # Старые уведомления создавались с entity_type=answer. Нормализуем их
    # на лету, чтобы они тоже открывали полноценный разбор попытки.
    old_answer_ids = []
    for row in rows:
        if row.entity_type == "answer" and row.entity_id:
            try:
                old_answer_ids.append(uuid.UUID(row.entity_id))
            except ValueError:
                continue
    answer_attempts: dict[uuid.UUID, uuid.UUID] = {}
    if old_answer_ids:
        answer_attempts = dict(
            (
                await session.execute(
                    select(StudentAnswer.id, StudentAnswer.attempt_id).where(
                        StudentAnswer.id.in_(old_answer_ids)
                    )
                )
            ).all()
        )
    items = []
    for row in rows:
        output = NotificationOut.model_validate(row)
        if row.entity_type == "answer" and row.entity_id:
            attempt_id = answer_attempts.get(uuid.UUID(row.entity_id))
            if attempt_id:
                output.entity_type = "attempt"
                output.entity_id = str(attempt_id)
        items.append(output)
    unread = int(
        (
            await session.execute(
                select(func.count(Notification.id)).where(
                    Notification.user_id == current_user.id,
                    Notification.read_at.is_(None),
                )
            )
        ).scalar_one()
    )
    return NotificationListResponse(
        items=items,
        unread=unread,
    )


@router.post("/{notification_id}/read", response_model=NotificationOut)
async def mark_notification_read(
    notification_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    notification = (
        await session.execute(
            select(Notification).where(
                Notification.id == notification_id,
                Notification.user_id == current_user.id,
            )
        )
    ).scalar_one_or_none()
    if notification is None:
        raise HTTPException(status_code=404, detail="Уведомление не найдено")
    notification.read_at = notification.read_at or datetime.utcnow()
    await session.commit()
    await session.refresh(notification)
    return await _notification_out(session, notification)


@router.post("/read-all")
async def mark_all_notifications_read(
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await session.execute(
        update(Notification)
        .where(Notification.user_id == current_user.id, Notification.read_at.is_(None))
        .values(read_at=datetime.utcnow())
    )
    await session.commit()
    return {"updated": int(result.rowcount or 0)}
