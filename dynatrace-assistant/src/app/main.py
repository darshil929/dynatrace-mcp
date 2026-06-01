"""FastAPI application entrypoint and lifespan management."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import routes_health
from app.config import get_settings
from app.db.engine import create_engine
from app.db.schema import ensure_schema
from app.logging import configure_logging, get_logger

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Initialize shared resources, ensure the schema, and dispose them on shutdown.

    ensure_schema runs here so the service self-heals and does not crash on a missing table.
    """
    settings = get_settings()
    configure_logging(settings.log_level, settings.service_name)

    engine = create_engine(settings.database_url)
    app.state.engine = engine
    await ensure_schema(engine)

    try:
        yield
    finally:
        await engine.dispose()


def create_app() -> FastAPI:
    """Build and return the configured FastAPI application instance."""
    settings = get_settings()
    app = FastAPI(title=settings.service_name, lifespan=lifespan)
    app.include_router(routes_health.router)
    return app


app = create_app()
