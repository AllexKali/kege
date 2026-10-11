import logging
import uuid
from typing import Any, Dict, List, Optional
import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import Task, TaskFile, TestTemplate, TestTemplateTask

logger = logging.getLogger(__name__)

KOMPEGE_API_URL = "https://kompege.ru/api/v1/variant/kim/{kim_number}"


class KEGEImportError(Exception):
    """Кастомное исключение для ошибок импорта КИМ"""
    pass


async def fetch_kim_data(kim_number: int) -> List[Dict[str, Any]]:
    """
    1. Отправляет асинхронный HTTP-запрос к API KompeGE.
    2. Извлекает и возвращает список задач из ответа API.
    """
    url = KOMPEGE_API_URL.format(kim_number=kim_number)
    
    async with httpx.AsyncClient(timeout=10.0) as client:
        try:
            response = await client.get(url)
            response.raise_for_status()
            data = response.json()
            
            # Если ответ — словарь, достаем список задач по ключу "tasks"
            if isinstance(data, dict):
                tasks = data.get("tasks") or data.get("tasksList") or data.get("data")
                if isinstance(tasks, list):
                    return tasks
                raise KEGEImportError(f"API вернул словарь, но внутри нет списка задач. Ключи: {list(data.keys())}")
            
            # Если ответ сразу список задач
            if isinstance(data, list):
                return data

            raise KEGEImportError(f"Неизвестный тип данных от API: {type(data)}")
                
        except httpx.HTTPStatusError as e:
            logger.error(f"Ошибка статуса API при запросе КИМ №{kim_number}: {e}")
            raise KEGEImportError(f"Вариант №{kim_number} не найден или недоступен (код {e.response.status_code}).")
        except httpx.RequestError as e:
            logger.error(f"Сетевая ошибка при запросе КИМ №{kim_number}: {e!r}")
            detail = str(e) or type(e).__name__
            raise KEGEImportError(f"Ошибка сети при обращении к сервису kompege.ru: {detail}")


async def import_kim_to_db(
    kim_number: int,
    session: AsyncSession,
    author_id: Optional[uuid.UUID] = None,
) -> TestTemplate:
    """
    1. Проверяет, не был ли вариант импортирован ранее (без обращения к сети).
    2. Запрашивает данные о КИМ через API.
    3. Сохраняет/обновляет задачи и их файлы в БД.
    4. Создает шаблон варианта и привязывает к нему задачи с сохранением порядка (1..27).
    """
    # 1. Проверяем, не был ли данный КИМ импортирован ранее.
    #    Делаем это ДО сетевого запроса, чтобы повторный ввод номера
    #    не зависел от доступности kompege.ru.
    stmt = select(TestTemplate).where(TestTemplate.external_kim == kim_number)
    result = await session.execute(stmt)
    existing_template = result.scalars().first()

    if existing_template:
        logger.info(f"КИМ №{kim_number} уже был импортирован ранее (ID шаблона: {existing_template.id}).")
        return existing_template

    # 2. Получаем список задач из внешнего API
    raw_tasks = await fetch_kim_data(kim_number)

    if not raw_tasks:
        raise KEGEImportError(f"Вариант №{kim_number} не содержит задач.")

    # 3. Создаем новый шаблон варианта
    new_template = TestTemplate(
        external_kim=kim_number,
        title=f"Вариант КИМ №{kim_number}",
        author_id=author_id,
        is_public=True
    )
    session.add(new_template)
    await session.flush()  # Получаем сгенерированный new_template.id до коммита

    # 4. Обрабатываем каждую задачу и сохраняем в БД
    for order_index, task_data in enumerate(raw_tasks, start=1):
        ext_task_id = task_data.get("taskId")
        if not ext_task_id:
            continue

        # Поиск существующей задачи по external_task_id (Upsert)
        task_stmt = select(Task).where(Task.external_task_id == ext_task_id)
        task_result = await session.execute(task_stmt)
        task = task_result.scalars().first()

        if not task:
            # Создаем новую задачу
            task = Task(
                external_task_id=ext_task_id,
                number=task_data.get("number", order_index),
                text=task_data.get("text", ""),
                key=str(task_data.get("key", "")),
                comment=task_data.get("comment"),
                solve_text=task_data.get("solution")
            )
            session.add(task)
            await session.flush()  # Получаем task.id (UUID)
        else:
            # Обновляем условие и ответ, если задача уже существовала
            task.text = task_data.get("text", task.text)
            task.key = str(task_data.get("key", task.key))

        # Сохраняем прикрепленные файлы к задаче
        files_data = task_data.get("files", [])
        for file_info in files_data:
            rel_url = file_info.get("url")
            file_name = file_info.get("name", "file")
            
            if rel_url:
                # Проверяем, зафиксирован ли файл в БД
                file_stmt = select(TaskFile).where(
                    TaskFile.task_id == task.id,
                    TaskFile.relative_url == rel_url
                )
                file_res = await session.execute(file_stmt)
                if not file_res.scalars().first():
                    new_file = TaskFile(
                        task_id=task.id,
                        name=file_name,
                        relative_url=rel_url,
                        local_path=None  # Заполнится позже при "ленивом" скачивании
                    )
                    session.add(new_file)

        # Связываем задачу с создаваемым шаблоном теста
        template_task = TestTemplateTask(
            test_template_id=new_template.id,
            task_id=task.id,
            order=order_index
        )
        session.add(template_task)

    # Сохраняем все транзакции в Postgres
    await session.commit()
    await session.refresh(new_template)
    
    return new_template