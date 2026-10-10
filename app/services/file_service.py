import os
import aiofiles
import httpx
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.models.models import TaskFile

# Директория для локального хранения файлов
STORAGE_DIR = "storage/files"

async def get_or_download_file(file_id: str, session: AsyncSession) -> str:
    """
    Проверяет наличие файла физически на диске.
    Если файла нет, скачивает его с Kompege по relative_url и сохраняет.
    Возвращает актуальный локальный путь к файлу.
    """
    # 1. Ищем информацию о файле в БД
    result = await session.execute(select(TaskFile).where(TaskFile.id == file_id))
    task_file = result.scalar_one_or_none()
    
    if not task_file:
        raise FileNotFoundError(f"Файл с ID {file_id} не найден в базе данных.")

    # Формируем путь для локального сохранения
    # Например: storage/files/3.ods или используем имя файла из БД
    os.makedirs(STORAGE_DIR, exist_ok=True)
    
    filename = task_file.name or os.path.basename(task_file.relative_url)
    local_path = os.path.join(STORAGE_DIR, f"{task_file.id}_{filename}")

    # 2. Физическая проверка наличия файла на диске
    if os.path.exists(local_path):
        # Если файл есть, обновим путь в БД на всякий случай, если он там не был прописан
        if task_file.local_path != local_path:
            task_file.local_path = local_path
            await session.commit()
        return local_path

    # 3. Если файла нет, скачиваем его
    # Полный URL формируем из базового адреса kompege и relative_url
    kompege_base_url = "https://kompege.ru"
    file_url = f"{kompege_base_url}{task_file.relative_url}"

    async with httpx.AsyncClient() as client:
        response = await client.get(file_url, follow_redirects=True)
        if response.status_code != 200:
            raise RuntimeError(f"Не удалось скачать файл с сервера Kompege. Статус: {response.status_code}")

        # Асинхронно записываем файл на диск
        async with aiofiles.open(local_path, "wb") as f:
            await f.write(response.content)

    # 4. Сохраняем локальный путь в БД
    task_file.local_path = local_path
    await session.commit()

    return local_path