from typing import AsyncGenerator
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from app.core.config import settings

# Асинхронный движок SQLAlchemy.
#
# server_settings действуют на каждое соединение PostgreSQL:
#   * lock_timeout — запрос не может бесконечно ждать освобождения строки;
#   * statement_timeout — отдельный SQL-запрос не выполняется дольше лимита;
#   * idle_in_transaction_session_timeout — «забытая» транзакция закрывается.
# Без этого массовое закрытие просроченных попыток могло заблокировать
# сохранение/сдачу ответов, и браузер ждал ответа до 5 минут (таймаут nginx).
engine = create_async_engine(
    settings.database_url_async,
    echo=settings.SQL_ECHO,  # логировать все SQL-запросы (только для отладки, SQL_ECHO=true)
    pool_pre_ping=True,
    pool_size=settings.DB_POOL_SIZE,
    max_overflow=settings.DB_MAX_OVERFLOW,
    pool_timeout=settings.DB_POOL_TIMEOUT,
    pool_recycle=settings.DB_POOL_RECYCLE,
    connect_args={
        "server_settings": {
            "application_name": "kege-api",
            "lock_timeout": f"{settings.DB_LOCK_TIMEOUT_MS}ms",
            "statement_timeout": f"{settings.DB_STATEMENT_TIMEOUT_MS}ms",
            "idle_in_transaction_session_timeout": (
                f"{settings.DB_IDLE_IN_TRANSACTION_TIMEOUT_MS}ms"
            ),
        }
    },
)

# Фабрика асинхронных сессий
AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """Зависимость (Dependency) для FastAPI эндпоинтов"""
    async with AsyncSessionLocal() as session:
        yield session