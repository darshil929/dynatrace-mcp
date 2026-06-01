"""Idempotent schema management without versioned migrations.

ensure_schema creates any missing extensions, tables, indexes, and functions and is safe to
run repeatedly. verify_schema is a read-only check that backs the readiness probe.
"""

import argparse
import asyncio

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.config import get_settings
from app.db.engine import create_engine
from app.db.models import Base
from app.logging import configure_logging, get_logger

logger = get_logger(__name__)

REQUIRED_EXTENSIONS = ["vector", "pg_trgm"]
ADVISORY_LOCK_KEY = 815432790

_schema_verified = False


async def _existing_tables(conn: AsyncConnection) -> set[str]:
    """Return the set of table names currently present in the public schema."""
    result = await conn.execute(
        text("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'")
    )
    return set(result.scalars().all())


async def ensure_schema(engine: AsyncEngine) -> list[str]:
    """Create any missing extensions and tables; safe to run repeatedly.

    A transaction-scoped Postgres advisory lock serializes concurrent app starts and job runs
    so the DDL below cannot race. Returns the names of objects that were missing and created.
    """
    global _schema_verified

    async with engine.begin() as conn:
        await conn.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": ADVISORY_LOCK_KEY})

        installed = await conn.execute(text("SELECT extname FROM pg_extension"))
        existing_extensions = set(installed.scalars().all())
        missing_extensions = [e for e in REQUIRED_EXTENSIONS if e not in existing_extensions]

        existing_tables = await _existing_tables(conn)
        missing_tables = sorted(set(Base.metadata.tables.keys()) - existing_tables)

        for extension in REQUIRED_EXTENSIONS:
            await conn.execute(text(f'CREATE EXTENSION IF NOT EXISTS "{extension}"'))

        await conn.run_sync(Base.metadata.create_all)

    _schema_verified = True

    created = [f"extension:{e}" for e in missing_extensions]
    created += [f"table:{t}" for t in missing_tables]
    if created:
        logger.info("schema objects created: %s", ", ".join(created))
    return created


async def verify_schema(engine: AsyncEngine) -> list[str]:
    """Return the expected tables that are missing, without creating anything.

    A successful verification is cached so the readiness probe does not query the database on
    every call.
    """
    global _schema_verified

    if _schema_verified:
        return []

    async with engine.connect() as conn:
        existing_tables = await _existing_tables(conn)

    missing = sorted(set(Base.metadata.tables.keys()) - existing_tables)
    if not missing:
        _schema_verified = True
    return missing


async def _run(command: str) -> None:
    """Execute a schema CLI command against a freshly built engine."""
    settings = get_settings()
    configure_logging(settings.log_level, settings.service_name)
    engine = create_engine(settings.database_url)
    try:
        if command == "check":
            missing = await verify_schema(engine)
            if missing:
                logger.warning("missing tables detected: %s", ", ".join(missing))
            await ensure_schema(engine)
        else:
            await ensure_schema(engine)
    finally:
        await engine.dispose()


def main() -> None:
    """Entry point for `python -m app.db.schema` supporting create and check commands."""
    parser = argparse.ArgumentParser(description="Schema management for the assistant database")
    parser.add_argument("command", choices=["create", "check"])
    args = parser.parse_args()
    asyncio.run(_run(args.command))


if __name__ == "__main__":
    main()
