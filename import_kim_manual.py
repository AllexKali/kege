"""Ручной импорт КИМ с kompege.ru — для отладки, а не тест.

Раньше файл назывался ``test_import.py`` и выглядел как pytest-тест. Это не так:
тесты лежат в ``tests/`` (см. ``pytest.ini``: ``testpaths = tests``). Запускается
вручную в dev-контейнере:

    docker compose exec -T web python import_kim_manual.py [номер_КИМ]

Без аргумента импортируется вариант по умолчанию. При ошибке печатается traceback.
"""
import asyncio
import sys
import traceback

from app.core.database import AsyncSessionLocal
from app.services.kege_importer import import_kim_to_db

DEFAULT_KIM_NUMBER = 25221507


async def main(kim_number: int) -> None:
    print(f"--- Начинаем импорт КИМ №{kim_number} ---")

    async with AsyncSessionLocal() as session:
        try:
            template = await import_kim_to_db(kim_number, session)
            print(f"[УСПЕХ] Вариант успешно импортирован! ID: {template.id}")
        except Exception:
            print("[ОШИБКА ДЕТАЛИ] Произошло исключение:")
            traceback.print_exc()


if __name__ == "__main__":
    number = int(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_KIM_NUMBER
    asyncio.run(main(number))
