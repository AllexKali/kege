import asyncio
import traceback
from app.core.database import AsyncSessionLocal
from app.services.kege_importer import import_kim_to_db, KEGEImportError


async def main():
    kim_number = 25221507
    print(f"--- Начинаем импорт КИМ №{kim_number} ---")

    async with AsyncSessionLocal() as session:
        try:
            template = await import_kim_to_db(kim_number, session)
            print(f"[УСПЕХ] Вариант успешно импортирован! ID: {template.id}")
        except Exception as e:
            print(f"[ОШИБКА ДЕТАЛИ] Произошло исключение:")
            traceback.print_exc()


if __name__ == "__main__":
    asyncio.run(main())