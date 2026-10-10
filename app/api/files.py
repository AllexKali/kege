import uuid
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

# Импортируем вашу готовую зависимость для БД
from app.core.database import get_db
from app.services.file_service import get_or_download_file

router = APIRouter(prefix="/api/v1/files", tags=["Files"])

@router.get("/{file_id}")
async def download_task_file(
    file_id: uuid.UUID, 
    session: AsyncSession = Depends(get_db)  # Подставляем вашу get_db
):
    """
    Эндпоинт для «ленивой» загрузки файла задачи.
    Проверяет файл на диске, при необходимости скачивает с Kompege и отдает пользователю.
    """
    try:
        local_path = await get_or_download_file(file_id, session)
        
        # Возвращаем файл клиенту, извлекая оригинальное имя из префикса
        original_filename = local_path.split("_", 1)[-1]
        
        return FileResponse(
            path=local_path, 
            filename=original_filename
        )
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=502, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Внутренняя ошибка сервера: {str(e)}")