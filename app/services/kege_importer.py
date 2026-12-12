import logging
import uuid
from typing import Any, Dict, List, Optional
import httpx
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import MediaAsset, Stimulus, Task, TaskFile, TestTemplate, TestTemplateTask
from app.core.grading import task_max_points
from app.services.numbering import next_stimulus_kb_number, next_task_kb_number
from app.services.media_service import MediaValidationError, store_media
from app.subjects import get_profile

logger = logging.getLogger(__name__)

KOMPEGE_API_URL = "https://kompege.ru/api/v1/variant/kim/{kim_number}"

# Тройка заданий информатики с ОДНИМ taskId на kompege.ru: их объединяет
# одно общее условие (игра/таблица в задании 19). Без стимула в банке заданий
# невозможно понять, какие 20 и 21 относятся к какому 19.
STIMULUS_GROUP_NUMBERS = (19, 20, 21)


def _group_stimulus_title(kim_number: int) -> str:
    """Человекочитаемое название стимула тройки 19/20/21.

    Для поиска существующего стимула название НЕ используется: у разных
    троек одного КИМ оно одинаковое. Ищем по привязке к заданию либо по
    совпадению содержимого (текст задания 19 у троек разный).
    """
    return f"КИМ {kim_number} · задания 19–21"


def _group_numbers_label() -> str:
    """Подпись номерной группы из профиля предмета («19–21»).

    Фолбэк — диапазон ``STIMULUS_GROUP_NUMBERS``, если профиль недоступен.
    """
    profile = get_profile("informatics")
    if profile is not None:
        spec = profile.task_spec(STIMULUS_GROUP_NUMBERS[0])
        if spec is not None and spec.group:
            return spec.group
    return f"{STIMULUS_GROUP_NUMBERS[0]}–{STIMULUS_GROUP_NUMBERS[-1]}"


class KEGEImportError(Exception):
    """Кастомное исключение для ошибок импорта КИМ"""
    pass


def _informatics_task_fields(number, key) -> dict:
    """Предметные поля задания информатики по текущей логике проверки.

    Используется и при импорте, и в миграции бэкфилла: тип ответа «таблица» —
    задания 25–27, максимум баллов — 2 для заданий 26/27 с ответом из двух частей.
    """
    profile = get_profile("informatics")
    spec = profile.task_spec(number) if profile is not None else None
    # Администратор может переопределить максимум номера в настройках
    # предмета — тогда используем значение профиля, иначе прежнюю логику.
    max_score = (
        spec.max_score if spec is not None and spec.max_score is not None
        else task_max_points(number, key)
    )
    return {
        "subject": "informatics",
        "exam_number": number,
        "part": spec.part if spec is not None else 1,
        "answer_type": "table" if number in (25, 26, 27) else "text",
        "max_score": max_score,
    }


async def fetch_kim_variant(kim_number: int) -> Dict[str, Any]:
    """
    1. Отправляет асинхронный HTTP-запрос к API KompeGE.
    2. Возвращает полный ответ API: `tasks` (список задач) и метаданные
       варианта, в частности `description` — название, заданное на kompege.ru.
    """
    url = KOMPEGE_API_URL.format(kim_number=kim_number)

    async with httpx.AsyncClient(timeout=10.0) as client:
        try:
            response = await client.get(url)
            response.raise_for_status()
            data = response.json()

            # Если ответ — словарь, достаём список задач по ключу "tasks"
            if isinstance(data, dict):
                tasks = data.get("tasks") or data.get("tasksList") or data.get("data")
                if isinstance(tasks, list):
                    return {**data, "tasks": tasks}
                raise KEGEImportError(f"API вернул словарь, но внутри нет списка задач. Ключи: {list(data.keys())}")

            # Если ответ сразу список задач
            if isinstance(data, list):
                return {"description": None, "tasks": data}

            raise KEGEImportError(f"Неизвестный тип данных от API: {type(data)}")

        except httpx.HTTPStatusError as e:
            logger.error(f"Ошибка статуса API при запросе КИМ №{kim_number}: {e}")
            raise KEGEImportError(f"Вариант №{kim_number} не найден или недоступен (код {e.response.status_code}).")
        except httpx.RequestError as e:
            logger.error(f"Сетевая ошибка при запросе КИМ №{kim_number}: {e!r}")
            detail = str(e) or type(e).__name__
            raise KEGEImportError(f"Ошибка сети при обращении к сервису kompege.ru: {detail}")


def normalize_kim_tasks(raw_tasks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Разворачивает задачи КИМ в плоский список, СОХРАНЯЯ порядок варианта.

    Важно: порядок задач должен совпадать с порядком, в котором их отдаёт
    kompege (например, 8, 1 или 19, 20, 21, 19, 20, 21), поэтому мы не
    сортируем по номеру, а идём по исходному списку как есть.

    Задания 19, 20 и 21 приходят с ОДНИМ taskId, но разными условиями и
    ответами: ответы для 20 и 21 лежат в `subTask` задания 19. Поэтому ключ
    уникальности задачи — пара (taskId, номер КЕГЭ), а не taskId сам по себе.
    Подзадачи добавляем к списку только если их нет среди обычных задач,
    сразу после родителя.
    """
    ordered: List[Dict[str, Any]] = []
    seen: set = set()

    # Ключи всех «обычных» (top-level) задач варианта — чтобы не дублировать их
    # подзадачами и не искажать порядок следования.
    top_keys = {
        (task.get("taskId"), task.get("number"))
        for task in raw_tasks
        if task.get("taskId") is not None and task.get("number") is not None
    }

    def _add(entry: Dict[str, Any]) -> None:
        task_id = entry.get("taskId")
        number = entry.get("number")
        if task_id is None or number is None:
            return
        key = (task_id, number)
        if key in seen:
            return
        seen.add(key)
        ordered.append(entry)

    for index, task in enumerate(raw_tasks):
        parent_task_id = task.get("taskId")
        parent_comment = task.get("comment")
        parent_solution = task.get("solution")

        # Само задание (номер и ответ берём из его собственных полей).
        _add({
            "taskId": parent_task_id,
            "number": task.get("number", index + 1),
            "text": task.get("text", ""),
            "key": task.get("key", ""),
            "comment": parent_comment,
            "solution": parent_solution,
            "files": task.get("files") or [],
        })

        # Подзадачи (20 и 21): у них свой номер, условие и ответ.
        # Если какого-то поля в подзадаче нет — берём его из родителя.
        for sub in task.get("subTask") or []:
            sub_task_id = sub.get("taskId") or parent_task_id
            sub_number = sub.get("number")
            # Подзадача уже есть среди обычных задач варианта — не добавляем её
            # здесь, чтобы сохранить исходный порядок.
            if (sub_task_id, sub_number) in top_keys:
                continue
            _add({
                "taskId": sub_task_id,
                "number": sub_number,
                "text": sub.get("text") or task.get("text", ""),
                "key": sub.get("key") or task.get("key", ""),
                "comment": sub.get("comment") or parent_comment,
                "solution": sub.get("solution") or parent_solution,
                "files": sub.get("files") or task.get("files") or [],
            })

    return ordered


async def import_kim_to_db(
    kim_number: int,
    session: AsyncSession,
    author_id: Optional[uuid.UUID] = None,
    force_refresh: bool = False,
    title: Optional[str] = None,
    is_public: bool = False,
) -> TestTemplate:
    """
    1. Проверяет, не был ли вариант импортирован ранее (без обращения к сети).
    2. Запрашивает данные о КИМ через API.
    3. Сохраняет/обновляет задачи и их файлы в БД.
    4. Создает шаблон варианта и привязывает к нему задачи с сохранением порядка.

    Название варианта: если передан `title` — берём его, иначе название,
    заданное на kompege.ru (поле `description`), иначе «Вариант КИМ №…».

    Доступ: `is_public=True` — вариант видят все учителя (общий), иначе он
    доступен только автору (`author_id`). Применяется только при создании
    нового варианта; для уже существующего доступ не меняется.

    При `force_refresh=True` уже существующий вариант пересинхронизируется с
    kompege.ru (условия и ответы задач обновляются, состав пересобирается).
    """
    # 1. Проверяем, не был ли данный КИМ импортирован ранее.
    #    Делаем это ДО сетевого запроса, чтобы повторный ввод номера
    #    не зависел от доступности kompege.ru.
    stmt = select(TestTemplate).where(TestTemplate.external_kim == kim_number)
    result = await session.execute(stmt)
    existing_template = result.scalars().first()

    if existing_template and not force_refresh:
        logger.info(f"КИМ №{kim_number} уже был импортирован ранее (ID шаблона: {existing_template.id}).")
        return existing_template

    # 2. Получаем данные варианта (описание + список задач) из внешнего API
    variant = await fetch_kim_variant(kim_number)
    if isinstance(variant, list):  # обратная совместимость: раньше возвращался только список задач
        variant = {"description": None, "tasks": variant}
    raw_tasks = variant.get("tasks") or []

    if not raw_tasks:
        raise KEGEImportError(f"Вариант №{kim_number} не содержит задач.")

    # Название: приоритет — явно переданное, затем description с kompege.ru.
    explicit_title = (title or "").strip()
    description = (variant.get("description") or "").strip()
    auto_title = f"Вариант КИМ №{kim_number}"

    # 3. Создаём новый шаблон варианта либо переиспользуем существующий
    if existing_template:
        new_template = existing_template
        # Обновляем название только при явном переименовании. Если название
        # авто-сгенерированное, а на kompege.ru появилось описание — подставляем его,
        # чтобы не затирать пользовательское имя.
        if explicit_title:
            new_template.title = explicit_title
        elif description and new_template.title.startswith("Вариант КИМ"):
            new_template.title = description
        # Пересобираем состав варианта с нуля (задачи-банк не трогаем).
        await session.execute(
            delete(TestTemplateTask).where(TestTemplateTask.test_template_id == new_template.id)
        )
    else:
        new_template = TestTemplate(
            external_kim=kim_number,
            title=explicit_title or description or auto_title,
            author_id=author_id,
            is_public=is_public,
            subject="informatics",
            kind="exam",
            source="kompege",
            is_published=True,
        )
        session.add(new_template)
        await session.flush()  # Получаем сгенерированный new_template.id до коммита

    # 4. Обрабатываем каждую задачу (включая подзадачи 19/20/21) и сохраняем в БД
    #    Заодно собираем группы «общего условия»: тройки 19/20/21 с одним taskId.
    stimulus_groups: Dict[int, List[Task]] = {}
    # Номер в базе знаний выдаём только новым заданиям, счётчик ведём локально
    # (один запрос за импорт вместо запроса на каждое задание).
    next_kb_number = await next_task_kb_number(session, "informatics")
    for order_index, task_data in enumerate(normalize_kim_tasks(raw_tasks), start=1):
        ext_task_id = task_data.get("taskId")
        task_number = task_data.get("number")
        if not ext_task_id or task_number is None:
            continue

        # Поиск существующей задачи по паре (taskId, номер КЕГЭ) — Upsert
        task_stmt = select(Task).where(
            Task.external_task_id == ext_task_id,
            Task.number == task_number,
        )
        task_result = await session.execute(task_stmt)
        task = task_result.scalars().first()

        if not task:
            # Создаем новую задачу
            task = Task(
                external_task_id=ext_task_id,
                number=task_number,
                kb_number=next_kb_number,
                text=task_data.get("text", ""),
                key=str(task_data.get("key") or ""),
                comment=task_data.get("comment"),
                solve_text=task_data.get("solution"),
                is_published=True,
                **_informatics_task_fields(task_number, task_data.get("key")),
            )
            next_kb_number += 1
            session.add(task)
            await session.flush()  # Получаем task.id (UUID)
        else:
            # Обновляем условие, ответ и решение, если задача уже существовала
            task.text = task_data.get("text", task.text)
            task.key = str(task_data.get("key") or task.key)
            if task_data.get("comment"):
                task.comment = task_data.get("comment")
            if task_data.get("solution"):
                task.solve_text = task_data.get("solution")
            # Предметные поля держим в актуальном состоянии (легаси-логика информатики).
            for field, value in _informatics_task_fields(task_number, task.key).items():
                setattr(task, field, value)
            # Импорт kompege приходит с ответами — задание опубликовано.
            task.is_published = True

        # Группа общего условия: taskId + номера 19/20/21
        if task_number in STIMULUS_GROUP_NUMBERS:
            stimulus_groups.setdefault(ext_task_id, []).append(task)

        # Сохраняем прикрепленные файлы к задаче
        # download and store attached files to S3/media
        files_data = task_data.get("files", [])
        for file_info in files_data:
            rel_url = (file_info.get("url") or "").strip()
            file_name = (file_info.get("name") or "file").strip() or "file"
            if not rel_url:
                continue
            existing = (
                await session.execute(
                    select(TaskFile).where(TaskFile.task_id == task.id, TaskFile.name == file_name)
                )
            ).scalar_one_or_none()
            if existing is not None and existing.media_asset_id is not None:
                continue
            try:
                file_url = rel_url
                if file_url.startswith("/"):
                    file_url = "https://kompege.ru" + file_url
                async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
                    resp = await client.get(file_url)
                    resp.raise_for_status()
                    content = resp.content
                    content_type = (resp.headers.get("content-type") or "application/octet-stream").split(";")[0].strip()
                asset = await store_media(
                    filename=file_name,
                    content_type=content_type,
                    data=content,
                    subject=task.subject,
                )
                session.add(asset)
                await session.flush()
                if existing is not None:
                    existing.relative_url = f"/api/v1/media/{asset.id}"
                    existing.media_asset_id = asset.id
                    existing.name = file_name
                else:
                    session.add(TaskFile(
                        task_id=task.id,
                        name=file_name,
                        relative_url=f"/api/v1/media/{asset.id}",
                        media_asset_id=asset.id,
                    ))
            except Exception as e:
                logger.warning(f"Failed to download/store file for task {task.id}: {e!r}")
                if existing is None:
                    session.add(TaskFile(task_id=task.id, name=file_name, relative_url=rel_url))

        # Связываем задачу с создаваемым шаблоном теста
        template_task = TestTemplateTask(
            test_template_id=new_template.id,
            task_id=task.id,
            order=order_index,
            subject=new_template.subject,
        )
        session.add(template_task)

    # 5. Общее условие (stimulus) для троек 19/20/21: одно условие на группу
    #    с общим taskId, содержимое — текст задания 19 (общая часть варианта).
    for group_task_id, members in stimulus_groups.items():
        if len(members) < 2:
            continue  # одна задача из тройки — группировать нечего
        parent = next((t for t in members if t.number == 19), None)
        if parent is None:
            continue

        title = _group_stimulus_title(kim_number)
        stimulus: Optional[Stimulus] = None
        # а) стимул уже привязан к заданию группы (повторный импорт)
        for member in members:
            if member.stimulus_id:
                stimulus = (
                    await session.execute(
                        select(Stimulus).where(Stimulus.id == member.stimulus_id)
                    )
                ).scalar_one_or_none()
                if stimulus:
                    break
        # б) стимул с тем же общим условием — создан миграцией-бэкфиллом или
        #    прежним импортом, когда привязку к заданиям сняли вручную.
        #    Сравниваем содержимое (текст 19): по названию искать нельзя —
        #    у двух троек одного КИМ название одинаковое, тексты разные.
        if stimulus is None:
            stimulus = (
                await session.execute(
                    select(Stimulus).where(
                        Stimulus.subject == "informatics",
                        Stimulus.content == parent.text,
                    )
                )
            ).scalars().first()

        if stimulus is None:
            stimulus = Stimulus(
                subject="informatics",
                kind="text",
                title=title,
                numbers=_group_numbers_label(),
                kb_number=await next_stimulus_kb_number(session, "informatics"),
                content=parent.text,
                # Общее условие варианта — не личное: видно всем учителям предмета.
                is_public=True,
                author_id=author_id,
            )
            session.add(stimulus)
            await session.flush()
        elif stimulus.title == title and stimulus.content != parent.text:
            # Свой стимул при force_refresh синхронизируем с kompege.ru —
            # как и тексты заданий; чужой (созданный учителем) не трогаем.
            stimulus.content = parent.text

        # Подпись группы «19–21» — только если её ещё нет: ручную подпись
        # учителя импорт не перетирает.
        if not stimulus.numbers:
            stimulus.numbers = _group_numbers_label()

        for member in members:
            member.stimulus_id = stimulus.id

    # Все задания импортированы с ответами (kompege) — вариант опубликован.
    new_template.is_published = True

    # Сохраняем все транзакции в Postgres
    await session.commit()
    await session.refresh(new_template)
    
    return new_template


KOMPEGE_TASK_API_URL = "https://kompege.ru/api/v1/task/{task_id}"


async def fetch_kompege_task(task_id: int) -> Dict[str, Any]:
    url = KOMPEGE_TASK_API_URL.format(task_id=task_id)
    async with httpx.AsyncClient(timeout=10.0) as client:
        try:
            resp = await client.get(url)
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPStatusError as e:
            raise KEGEImportError(f"Задача {task_id} не найдена или ошибка API (код {e.response.status_code}).")
        except httpx.RequestError as e:
            raise KEGEImportError(f"Ошибка сети при запросе задачи {task_id}: {e!r}")


async def import_kompege_task_by_id(
    task_id: int,
    session: AsyncSession,
    subject: str = "informatics",
    author_id: Optional[uuid.UUID] = None,
) -> Task:
    """Import a single task from kompege.ru by taskId (e.g. 31498)."""
    data = await fetch_kompege_task(task_id)
    ext_task_id = data.get("taskId") or task_id
    task_number = data.get("number") or 0
    stmt = select(Task).where(Task.external_task_id == ext_task_id)
    if subject:
        stmt = stmt.where(Task.subject == subject)
    result = await session.execute(stmt)
    task = result.scalars().first()
    if task is None:
        next_kb = await next_task_kb_number(session, subject)
        task = Task(
            external_task_id=ext_task_id,
            number=task_number,
            exam_number=task_number if task_number > 0 else None,
            kb_number=next_kb,
            text=data.get("text", ""),
            key=str(data.get("key") or ""),
            comment=data.get("comment"),
            solve_text=data.get("solve_text"),
            subject=subject,
            part=1,
            max_score=1.0,
            answer_type="text",
            is_published=False,
            author_id=author_id,
        )
        session.add(task)
        await session.flush()
    else:
        task.text = data.get("text", task.text)
        task.key = str(data.get("key") or task.key)
        if data.get("comment"):
            task.comment = data.get("comment")
        if data.get("solve_text"):
            task.solve_text = data.get("solve_text")
    # handle files
    files_data = data.get("files") or []
    for file_info in files_data:
        rel_url = (file_info.get("url") or "").strip()
        file_name = (file_info.get("name") or "file").strip() or "file"
        if not rel_url:
            continue
        existing = (
            await session.execute(
                select(TaskFile).where(TaskFile.task_id == task.id, TaskFile.name == file_name)
            )
        ).scalar_one_or_none()
        if existing is not None and existing.media_asset_id is not None:
            continue
        try:
            file_url = rel_url
            if file_url.startswith("/"):
                file_url = "https://kompege.ru" + file_url
            async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
                resp = await client.get(file_url)
                resp.raise_for_status()
                content = resp.content
                content_type = (resp.headers.get("content-type") or "application/octet-stream").split(";")[0].strip()
            asset = await store_media(
                filename=file_name,
                content_type=content_type,
                data=content,
                subject=task.subject,
            )
            session.add(asset)
            await session.flush()
            if existing is not None:
                existing.relative_url = f"/api/v1/media/{asset.id}"
                existing.media_asset_id = asset.id
                existing.name = file_name
            else:
                session.add(TaskFile(
                    task_id=task.id,
                    name=file_name,
                    relative_url=f"/api/v1/media/{asset.id}",
                    media_asset_id=asset.id,
                ))
        except Exception as e:
            logger.warning(f"Failed to download/store file for task {task.id}: {e!r}")
            if existing is None:
                session.add(TaskFile(task_id=task.id, name=file_name, relative_url=rel_url))
    await session.commit()
    await session.refresh(task)
    return task