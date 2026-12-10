"""Медиа собственного хранилища (ТЗ, раздел 7).

Загрузка доступна учителю/администратору в контексте варианта (или без него —
личный файл). Раздача — по UUID с проверкой доступа к варианту: ученик видит
медиа варианта, по которому у него есть попытка.
"""
import logging
import mimetypes
import uuid
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.api.access import can_access_student, can_access_variant, has_subject, is_admin
from app.api.deps import get_current_user, require_role
from app.core.business_log import log_event
from app.core.database import get_db
from app.models.models import (
    MediaAsset,
    StudentAnswer,
    Task,
    TestAttempt,
    TestTemplate,
    TestTemplateTask,
    User,
)
from app.services.media_service import (
    MediaValidationError,
    delete_media_file,
    read_media,
    store_media,
)
from pydantic import BaseModel

router = APIRouter(prefix="/api/v1/media", tags=["Media"])


# Типы, которые браузер может исполнить при прямом переходе по ссылке: SVG
# умеет встраивать <script>, HTML/XML — активное содержимое. Их отдаём как
# файл на скачивание, чтобы не получить stored-XSS в origin API (ТЗ, раздел 7).
_ACTIVE_CONTENT_TYPES = {
    "image/svg+xml",
    "text/html",
    "application/xhtml+xml",
    "text/xml",
    "application/xml",
}


class MediaResponse(BaseModel):
    id: uuid.UUID
    filename: str
    content_type: str
    size: int
    subject: Optional[str] = None
    variant_id: Optional[int] = None
    answer_id: Optional[uuid.UUID] = None
    scope: str = "content"
    url: str


def _to_response(asset: MediaAsset) -> MediaResponse:
    return MediaResponse(
        id=asset.id,
        filename=asset.filename,
        content_type=asset.content_type,
        size=asset.size,
        subject=asset.subject,
        variant_id=asset.variant_id,
        answer_id=asset.answer_id,
        scope=asset.scope,
        url=f"/api/v1/media/{asset.id}",
    )


@router.post("", response_model=MediaResponse, status_code=status.HTTP_201_CREATED)
@router.post("/", response_model=MediaResponse, status_code=status.HTTP_201_CREATED, include_in_schema=False)
async def upload_media(
    file: UploadFile = File(..., description="Файл: PNG/JPG/SVG/WebP/PDF, до лимита MEDIA_MAX_BYTES"),
    variant_id: Optional[int] = Form(None, description="Вариант, к которому относится файл"),
    subject: Optional[str] = Form(None, description="Код предмета (если файл не привязан к варианту)"),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Загрузка медиафайла в собственное хранилище.

    Белый список типов и лимит размера проверяются сервисом; при привязке к
    варианту проверяются права на вариант и доступ к его предмету.
    """
    variant: TestTemplate | None = None
    if variant_id is not None:
        variant = (
            await session.execute(select(TestTemplate).where(TestTemplate.id == variant_id))
        ).scalar_one_or_none()
        if not variant:
            raise HTTPException(status_code=404, detail="Вариант не найден")
        if not is_admin(current_user) and variant.author_id != current_user.id and not variant.is_public:
            raise HTTPException(status_code=403, detail="Нет доступа к варианту")
        if not await has_subject(session, current_user, variant.subject):
            raise HTTPException(status_code=403, detail="Нет доступа к предмету варианта")
        subject = variant.subject

    data = await file.read()
    try:
        asset = await store_media(
            filename=file.filename or "file",
            content_type=file.content_type or "application/octet-stream",
            data=data,
            subject=subject,
            author_id=current_user.id,
            variant_id=variant_id,
        )
    except MediaValidationError as exc:
        log_event(
            "media_rejected",
            "файл медиа отклонён",
            level=logging.WARNING,
            username=current_user.username,
            file_name=file.filename,
            reason=str(exc),
        )
        raise HTTPException(status_code=400, detail=str(exc))

    session.add(asset)
    await session.commit()
    await session.refresh(asset)

    log_event(
        "media_uploaded",
        "медиафайл загружен",
        username=current_user.username,
        media_id=str(asset.id),
        subject=asset.subject,
        variant_id=asset.variant_id,
        size=asset.size,
        content_type=asset.content_type,
    )
    return _to_response(asset)


@router.get("/{media_id}")
async def download_media(
    media_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Раздача медиафайла с проверкой доступа к варианту."""
    asset = (
        await session.execute(select(MediaAsset).where(MediaAsset.id == media_id))
    ).scalar_one_or_none()
    if not asset:
        raise HTTPException(status_code=404, detail="Файл не найден")

    allowed = False
    if is_admin(current_user) or asset.author_id == current_user.id:
        allowed = True
    elif asset.answer_id is not None:
        # Вложение сдачи: доступ только владельцу ответа и преподавателю,
        # который ведёт этого ученика по предмету задания. Привязка к варианту
        # здесь намеренно не учитывается — иначе чужую работу увидел бы любой
        # ученик с попыткой по тому же варианту.
        answer = (
            await session.execute(
                select(StudentAnswer).where(StudentAnswer.id == asset.answer_id)
            )
        ).scalar_one_or_none()
        if answer is not None:
            attempt = (
                await session.execute(
                    select(TestAttempt).where(TestAttempt.id == answer.attempt_id)
                )
            ).scalar_one_or_none()
            task = (
                await session.execute(select(Task).where(Task.id == answer.task_id))
            ).scalar_one_or_none()
            if attempt is not None and task is not None:
                if attempt.student_id == current_user.id:
                    allowed = True
                elif (
                    "teacher" in {role.name for role in current_user.roles}
                    or "admin" in {role.name for role in current_user.roles}
                ):
                    allowed = (
                        await has_subject(session, current_user, task.subject)
                        and await can_access_student(session, current_user, attempt.student_id)
                    )
    elif asset.variant_id is not None:
        variant = (
            await session.execute(select(TestTemplate).where(TestTemplate.id == asset.variant_id))
        ).scalar_one_or_none()
        allowed = variant is not None and await can_access_variant(session, current_user, variant)
    elif "student" in {role.name for role in current_user.roles}:
        # Standalone knowledge tasks can be attached to a variant after upload.
        # Grant access only when this student has an attempt containing the task
        # whose HTML references this exact media asset.
        task_id = (
            await session.execute(
                select(Task.id)
                .join(TestTemplateTask, TestTemplateTask.task_id == Task.id)
                .join(TestAttempt, TestAttempt.test_template_id == TestTemplateTask.test_template_id)
                .where(
                    TestAttempt.student_id == current_user.id,
                    Task.text.contains(str(asset.id)),
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        allowed = task_id is not None
    if not allowed:
        raise HTTPException(status_code=404, detail="Файл не найден")

    try:
        content = await read_media(asset)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Файл отсутствует в хранилище")

    media_type = asset.content_type or mimetypes.guess_type(asset.filename)[0] or "application/octet-stream"
    disposition = "attachment" if media_type.lower() in _ACTIVE_CONTENT_TYPES else "inline"
    headers = {
        # Запрещаем браузеру угадывать тип: отдаём ровно то, что лежит в БД.
        "X-Content-Type-Options": "nosniff",
        # Имя файла — только в ASCII-форме (RFC 5987), без инъекций в заголовок.
        "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(asset.filename or 'file')}",
    }
    return Response(content=content, media_type=media_type, headers=headers)


@router.delete("/{media_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_media(
    media_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Удаление медиафайла (автор или администратор)."""
    asset = (
        await session.execute(select(MediaAsset).where(MediaAsset.id == media_id))
    ).scalar_one_or_none()
    if not asset:
        raise HTTPException(status_code=404, detail="Файл не найден")
    if not is_admin(current_user) and asset.author_id != current_user.id:
        raise HTTPException(status_code=403, detail="Удалять может только автор или администратор")
    if asset.answer_id is not None:
        raise HTTPException(
            status_code=400,
            detail="Файл сдачи удаляется через вложение ответа",
        )

    await delete_media_file(asset)
    await session.delete(asset)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
