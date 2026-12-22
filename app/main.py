import asyncio
import logging
from contextlib import asynccontextmanager, suppress

import asyncpg
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import AsyncSessionLocal, engine, get_db
from app.api.files import router as files_router
from app.api.auth import router as auth_router
from app.api.users import router as users_router
from app.api.student_profiles import router as student_profiles_router
from app.api.groups import router as groups_router
from app.api.assignments import router as assignments_router
from app.api.attempts import router as attempts_router
from app.api.answer_attachments import router as answer_attachments_router
from app.api.analytics import router as analytics_router
from app.api.analytics_mastery import router as analytics_mastery_router
from app.api.tasks import router as tasks_router
from app.api.constructor import router as constructor_router
from app.api.subjects import router as subjects_router
from app.api.knowledge import router as knowledge_router
from app.api.stimuli import router as stimuli_router
from app.api.media import router as media_router
from app.api.rubrics import router as rubrics_router
from app.api.reviews import router as reviews_router
from app.api.notifications import router as notifications_router
from app.api.score_scales import router as score_scales_router
from app.api.calendar import router as calendar_router
from app.api.tutor import router as tutor_router
from app.api.student_reports import router as student_reports_router, public_router as public_reports_router
from app.api.journal import router as journal_router
from app.services.file_service import close_remote_client, prune_remote_cache
from app.subjects import load_profiles_from_db
from app.services.attempt_finalizer import finalize_expired_attempts

logger = logging.getLogger(__name__)

# Ключ сессионной advisory-блокировки PostgreSQL. Монитор запускается в каждом
# процессе uvicorn; без блокировки два воркера одновременно разбирали бы одни
# и те же просроченные попытки и удваивали нагрузку на БД.
_FINALIZE_ADVISORY_LOCK_KEY = 0x4B4547455F415454  # "KEGE_ATT"


async def _monitor_expired_attempts() -> None:
    """Закрывает просроченные попытки независимо от активности пользователей."""
    while True:
        try:
            # Advisory locks belong to a physical PostgreSQL connection. Keep
            # that connection checked out while the finalizer commits batches
            # through a separate AsyncSession, so unlock always uses the owner.
            async with engine.connect() as lock_connection:
                acquired = await lock_connection.scalar(
                    text("SELECT pg_try_advisory_lock(:key)"),
                    {"key": _FINALIZE_ADVISORY_LOCK_KEY},
                )
                await lock_connection.commit()
                if acquired:
                    try:
                        async with AsyncSessionLocal() as session:
                            processed = 0
                            # Ограничиваем работу одного тика: лучше чаще просыпаться,
                            # чем держать блокировки строк сотнями попыток подряд.
                            while processed < settings.EXPIRED_ATTEMPTS_MAX_PER_RUN:
                                finalized = await finalize_expired_attempts(
                                    session,
                                    limit=settings.EXPIRED_ATTEMPTS_BATCH_SIZE,
                                )
                                processed += finalized
                                if finalized < settings.EXPIRED_ATTEMPTS_BATCH_SIZE:
                                    break
                    finally:
                        # Release the advisory lock on the same physical connection.
                        with suppress(Exception):
                            await lock_connection.execute(
                                text("SELECT pg_advisory_unlock(:key)"),
                                {"key": _FINALIZE_ADVISORY_LOCK_KEY},
                            )
                            await lock_connection.commit()
        except Exception:
            logger.exception("Не удалось завершить просроченные попытки")
        await asyncio.sleep(settings.EXPIRED_ATTEMPTS_CHECK_SECONDS)


@asynccontextmanager
async def _lifespan(app: FastAPI):
    """Загружает профили предметов из БД (новые предметы и переопределения).

    Ошибка чтения не должна мешать запуску: остаются встроенные профили.
    """
    try:
        async with AsyncSessionLocal() as session:
            await load_profiles_from_db(session)
    except Exception:  # pragma: no cover - зависит от состояния БД при старте
        logger.exception("Не удалось загрузить профили предметов из БД")

    # Чистим устаревшие файлы, скачанные с kompege.ru: иначе кэш растёт
    # бесконечно и однажды занимает весь диск (а это снова «сайт недоступен»).
    try:
        removed = prune_remote_cache()
        if removed:
            logger.info("Удалено устаревших файлов кэша kompege: %s", removed)
    except Exception:  # pragma: no cover - кэш не должен мешать запуску
        logger.exception("Не удалось очистить кэш файлов kompege")

    monitor = asyncio.create_task(_monitor_expired_attempts())
    try:
        yield
    finally:
        monitor.cancel()
        with suppress(asyncio.CancelledError):
            await monitor
        await close_remote_client()


def create_app(*, docs_enabled: bool | None = None) -> FastAPI:
    """Собирает FastAPI-приложение.

    ``docs_enabled`` управляет доступностью интерактивной документации
    (``/docs``, ``/redoc``, ``/openapi.json``). Если не задано явно, берётся из
    настройки ``DOCS_ENABLED`` (в продакшене её выставляют в ``false``).
    """
    if docs_enabled is None:
        docs_enabled = settings.DOCS_ENABLED

    app = FastAPI(
        title="KEGE Platform API",
        version="1.0.0",
        docs_url="/docs" if docs_enabled else None,
        redoc_url="/redoc" if docs_enabled else None,
        openapi_url="/openapi.json" if docs_enabled else None,
        lifespan=_lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(DBAPIError)
    async def _db_busy_error_handler(request: Request, exc: DBAPIError):
        """Понятный ответ вместо 500, если PostgreSQL не дождался блокировки.

        ``lock_timeout`` и ``statement_timeout`` (см. app/core/database.py)
        превращают потенциально бесконечное ожидание в ошибку. Для клиента это
        временная проблема: 503 + Retry-After, а не «сайт завис».
        """
        original = getattr(exc, "orig", None)
        if isinstance(
            original,
            (
                asyncpg.exceptions.LockNotAvailableError,
                asyncpg.exceptions.DeadlockDetectedError,
            ),
        ):
            logger.warning("База данных занята: %s", original)
            return JSONResponse(
                status_code=503,
                content={"detail": "База данных занята, повторите попытку"},
                headers={"Retry-After": "1"},
            )
        if isinstance(original, asyncpg.exceptions.QueryCanceledError):
            logger.warning("SQL-запрос отменён по statement_timeout: %s", original)
            return JSONResponse(
                status_code=503,
                content={"detail": "Запрос обрабатывается слишком долго, повторите попытку"},
                headers={"Retry-After": "2"},
            )
        logger.exception("Ошибка базы данных", exc_info=exc)
        return JSONResponse(
            status_code=500,
            content={"detail": "Ошибка базы данных"},
        )

    app.include_router(files_router)
    app.include_router(auth_router)
    app.include_router(users_router)
    app.include_router(student_profiles_router)
    app.include_router(groups_router)
    app.include_router(assignments_router)
    app.include_router(attempts_router)
    app.include_router(answer_attachments_router)
    app.include_router(analytics_router)
    app.include_router(analytics_mastery_router)
    app.include_router(tasks_router)
    app.include_router(constructor_router)
    app.include_router(subjects_router)
    app.include_router(knowledge_router)
    app.include_router(stimuli_router)
    app.include_router(media_router)
    app.include_router(rubrics_router)
    app.include_router(reviews_router)
    app.include_router(notifications_router)
    app.include_router(score_scales_router)
    app.include_router(calendar_router)
    app.include_router(tutor_router)
    app.include_router(student_reports_router)
    app.include_router(journal_router)
    app.include_router(public_reports_router)

    @app.get("/")
    async def root():
        return {"message": "Welcome to KEGE Platform API!"}

    @app.get("/health", tags=["Service"])
    async def health(session: AsyncSession = Depends(get_db)):
        """Проверка работоспособности сервиса и доступности БД."""
        try:
            await session.execute(text("SELECT 1"))
        except Exception:
            raise HTTPException(status_code=503, detail="База данных недоступна")
        return {"status": "ok"}

    return app


app = create_app()
