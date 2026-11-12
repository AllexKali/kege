import logging
import mimetypes
import uuid
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.business_log import log_event
from app.core.database import get_db
from app.models.models import TestAttempt, TestTemplate, User
from app.services.file_service import (
    FileFetchError,
    build_variant_archive,
    fetch_task_file_content,
    get_task_file,
)

router = APIRouter(prefix="/api/v1/files", tags=["Files"])


def _content_disposition(filename: str) -> str:
    """Заголовок Content-Disposition с поддержкой не-ASCII имён (RFC 5987)."""
    fallback = filename.encode("ascii", "ignore").decode("ascii") or "file"
    fallback = fallback.replace('"', "").replace("\r", "").replace("\n", "")
    return f'attachment; filename="{fallback}"; filename*=UTF-8\'\'{quote(filename)}'


def _role_names(user: User) -> set:
    return {role.name for role in user.roles}


async def _can_access_variant(session: AsyncSession, user: User, template: TestTemplate) -> bool:
    """Доступен ли вариантный архив пользователю: staff с обычным доступом или ученик с попыткой."""
    roles = _role_names(user)
    if "admin" in roles:
        return True
    if "teacher" in roles:
        return template.is_public or template.author_id == user.id
    if "student" in roles:
        attempt = (
            await session.execute(
                select(TestAttempt.id)
                .where(
                    TestAttempt.test_template_id == template.id,
                    TestAttempt.student_id == user.id,
                )
                .limit(1)
            )
        ).first()
        return attempt is not None
    return False


@router.get("/variant/{template_id}/archive")
async def download_variant_files_archive(
    template_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Скачать все файлы варианта одним ZIP-архивом.

    Файлы kompege скачиваются с внешнего сайта, загруженные вложения читаются
    из локального хранилища. Доступ: администратор — любой вариант; учитель —
    общий или свой личный; ученик — вариант, по которому у него уже есть попытка.
    """
    template = (
        await session.execute(select(TestTemplate).where(TestTemplate.id == template_id))
    ).scalar_one_or_none()
    if not template or not await _can_access_variant(session, current_user, template):
        raise HTTPException(status_code=404, detail="Вариант не найден")

    try:
        content, files_count = await build_variant_archive(session, template_id)
    except FileFetchError as e:
        log_event(
            "file_archive_failed",
            "не удалось собрать архив варианта",
            level=logging.WARNING,
            template_id=template_id,
            user_id=str(current_user.id),
            reason=str(e),
        )
        raise HTTPException(status_code=502, detail=str(e))

    if files_count == 0:
        raise HTTPException(status_code=404, detail="В этом варианте нет файлов")

    headers = {"Content-Disposition": _content_disposition(f"variant-{template_id}-files.zip")}
    return Response(content=content, media_type="application/zip", headers=headers)


@router.get("/{file_id}")
async def download_task_file(
    file_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
):
    """
    Эндпоинт «прямой» загрузки файла задачи.

    Файл kompege скачивается с внешнего сайта, загруженное вложение читается
    из локального хранилища. Авторизация не требуется: ссылка строится по
    непредсказуемому UUID файла (нужна и для <img src>).
    """
    try:
        task_file = await get_task_file(session, file_id)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))

    try:
        content = await fetch_task_file_content(task_file)
    except FileFetchError as e:
        log_event(
            "file_fetch_failed",
            "не удалось скачать файл задания",
            level=logging.WARNING,
            file_id=str(file_id),
            reason=str(e),
        )
        raise HTTPException(status_code=502, detail=str(e))
    except Exception as e:
        log_event(
            "file_fetch_failed",
            "непредвиденная ошибка при скачивании файла задания",
            level=logging.ERROR,
            file_id=str(file_id),
            reason=str(e),
        )
        raise HTTPException(status_code=500, detail=f"Внутренняя ошибка сервера: {str(e)}")

    media_asset = getattr(task_file, "media_asset", None)
    media_type = (
        media_asset.content_type
        if media_asset is not None
        else mimetypes.guess_type(task_file.name)[0] or "application/octet-stream"
    )
    headers = {
        "Content-Disposition": _content_disposition(task_file.name),
        # Файл приходит по непредсказуемому UUID и редко меняется: разрешаем
        # браузеру кэшировать его на час, чтобы не качать при каждом открытии.
        "Cache-Control": "private, max-age=3600",
        "X-Content-Type-Options": "nosniff",
    }
    return Response(content=content, media_type=media_type, headers=headers)
