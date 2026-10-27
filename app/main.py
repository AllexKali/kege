import asyncio
import logging
from contextlib import asynccontextmanager, suppress

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import AsyncSessionLocal, get_db
from app.api.files import router as files_router
from app.api.auth import router as auth_router
from app.api.users import router as users_router
from app.api.groups import router as groups_router
from app.api.assignments import router as assignments_router
from app.api.attempts import router as attempts_router
from app.api.analytics import router as analytics_router
from app.api.tasks import router as tasks_router
from app.api.constructor import router as constructor_router
from app.api.subjects import router as subjects_router
from app.api.knowledge import router as knowledge_router
from app.api.stimuli import router as stimuli_router
from app.api.media import router as media_router
from app.api.rubrics import router as rubrics_router
from app.api.reviews import router as reviews_router
from app.api.score_scales import router as score_scales_router
from app.services.file_service import close_remote_client, prune_remote_cache
from app.subjects import load_profiles_from_db
from app.services.attempt_finalizer import finalize_expired_attempts

logger = logging.getLogger(__name__)


async def _monitor_expired_attempts() -> None:
    """Закрывает просроченные попытки независимо от активности пользователей."""
    while True:
        try:
            async with AsyncSessionLocal() as session:
                await finalize_expired_attempts(session)
        except Exception:
            logger.exception("Не удалось завершить просроченные попытки")
        await asyncio.sleep(5)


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

    app.include_router(files_router)
    app.include_router(auth_router)
    app.include_router(users_router)
    app.include_router(groups_router)
    app.include_router(assignments_router)
    app.include_router(attempts_router)
    app.include_router(analytics_router)
    app.include_router(tasks_router)
    app.include_router(constructor_router)
    app.include_router(subjects_router)
    app.include_router(knowledge_router)
    app.include_router(stimuli_router)
    app.include_router(media_router)
    app.include_router(rubrics_router)
    app.include_router(reviews_router)
    app.include_router(score_scales_router)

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
