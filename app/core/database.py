from typing import AsyncGenerator
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from app.core.config import settings

# Асинхронный движок SQLAlchemy
engine = create_async_engine(
    settings.database_url_async,
    echo=settings.SQL_ECHO,  # логировать все SQL-запросы (только для отладки, SQL_ECHO=true)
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