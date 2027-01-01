from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import settings
from app.db_config import database_connect_args

engine = create_async_engine(
    settings.async_db_url,
    connect_args=database_connect_args(settings.async_db_url),
    pool_size=settings.pool_size,
    max_overflow=settings.max_overflow,
    pool_timeout=5,
    pool_pre_ping=True,
    pool_recycle=1800,
)
session_factory = async_sessionmaker(engine, expire_on_commit=False)


async def async_session() -> AsyncIterator[AsyncSession]:
    """Give a database session to the current request.

    Services run queries and call ``flush()`` when needed.
    Routes decide when to call ``commit()``.
    On error, the transaction rolls back, and the session always closes at the end.
    """
    async with session_factory() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
