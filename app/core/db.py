from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import database_connect_args, settings

engine = create_async_engine(
    settings.db_url,
    connect_args=database_connect_args(settings.db_url),
    pool_size=10,
    max_overflow=5,
    pool_timeout=5,
    pool_pre_ping=True,
    pool_recycle=1800,
)
session_factory = async_sessionmaker(engine, expire_on_commit=False)


async def async_session() -> AsyncIterator[AsyncSession]:
    """Routes commit their changes. Roll back on errors before closing the session."""
    async with session_factory() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
