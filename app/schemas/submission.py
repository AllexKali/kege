"""Схемы дополнительных каналов сдачи (файлы, код, комментарий)."""
from __future__ import annotations

import uuid
from typing import Optional

from pydantic import BaseModel


class AttachmentOut(BaseModel):
    """Вложение ответа ученика для экрана проверки и разбора попытки."""

    id: uuid.UUID
    media_id: uuid.UUID
    filename: str
    content_type: str
    size: int
    kind: str = "other"
    caption: Optional[str] = None
    url: str
