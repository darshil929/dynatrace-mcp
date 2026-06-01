"""Async SQLAlchemy engine, session factory, and a lightweight connectivity probe."""

from collections.abc import AsyncIterator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.logging import get_logger

logger = get_logger(__name__)


def create_engine(database_url: str) -> AsyncEngine:
    """Create the async engine with a connection pool sized for the service."""
    return create_async_engine(
        database_url,
        pool_size=5,
        max_overflow=5,
        pool_pre_ping=True,
    )


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Return a session factory bound to the given engine."""
    return async_sessionmaker(engine, expire_on_commit=False)


async def session_scope(
    factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncSession]:
    """Yield a session and ensure it is closed afterward."""
    async with factory() as session:
        yield session


async def check_database(engine: AsyncEngine) -> bool:
    """Run a minimal connectivity probe used by the readiness endpoint."""
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True
    except Exception:
        logger.error("database connectivity check failed", exc_info=True)
        return False
