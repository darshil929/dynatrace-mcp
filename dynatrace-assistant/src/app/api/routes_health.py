"""Liveness and readiness endpoints for Kubernetes probes."""

from fastapi import APIRouter, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.engine import check_database
from app.db.schema import verify_schema

router = APIRouter()


@router.get("/healthz")
async def healthz() -> dict[str, str]:
    """Return a static liveness response indicating the process is running."""
    return {"status": "ok"}


@router.get("/readyz")
async def readyz(request: Request, response: Response) -> dict[str, object]:
    """Return ready only when the database is reachable and the expected schema is present."""
    engine: AsyncEngine = request.app.state.engine

    if not await check_database(engine):
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "not_ready", "reason": "database_unreachable"}

    missing = await verify_schema(engine)
    if missing:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "not_ready", "reason": "schema_incomplete", "missing": missing}

    return {"status": "ready"}
