"""
Пересинхронизация уже импортированных вариантов с kompege.ru.

Нужна, чтобы исправить варианты, импортированные до появления поддержки
подзадач 19/20/21: раньше они схлопывались в одну задачу и получали общий
ответ. Скрипт заново скачивает каждый КИМ и обновляет условия, ответы и состав
задач (запускать многократно безопасно).

Запуск:
    python resync_kims.py            # все варианты с номером КИМ
    python resync_kims.py 25221507   # только указанные КИМ
"""
import asyncio
import sys
import traceback

from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.models.models import TestTemplate
from app.services.kege_importer import KEGEImportError, import_kim_to_db


async def main(kim_numbers: list[int]) -> None:
    async with AsyncSessionLocal() as session:
        if kim_numbers:
            stmt = select(TestTemplate.external_kim).where(
                TestTemplate.external_kim.in_(kim_numbers)
            )
        else:
            stmt = select(TestTemplate.external_kim).where(
                TestTemplate.external_kim.is_not(None)
            )

        kims = [row for row in (await session.execute(stmt)).scalars().all() if row]

    if not kims:
        print("Нет импортированных вариантов для пересинхронизации.")
        return

    print(f"К пересинхронизации: {len(kims)} вариант(ов): {kims}")

    ok, failed = 0, 0
    for kim in kims:
        async with AsyncSessionLocal() as session:
            try:
                template = await import_kim_to_db(kim, session, force_refresh=True)
                print(f"[OK] КИМ №{kim} -> шаблон #{template.id}")
                ok += 1
            except KEGEImportError as e:
                print(f"[ОШИБКА] КИМ №{kim}: {e}")
                failed += 1
            except Exception as e:  # noqa: BLE001
                print(f"[ОШИБКА] КИМ №{kim}: {e}")
                traceback.print_exc()
                await session.rollback()
                failed += 1

    print(f"\nГотово. Успешно: {ok}, с ошибками: {failed}")


if __name__ == "__main__":
    args = [int(a) for a in sys.argv[1:]] if len(sys.argv) > 1 else []
    asyncio.run(main(args))
