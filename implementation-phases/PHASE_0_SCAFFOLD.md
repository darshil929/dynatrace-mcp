# Phase 0 - Project Scaffold

## Objective

Stand up the Python container skeleton so the service boots, loads configuration, connects
to a local Postgres (pgvector) via docker-compose, and answers liveness and readiness
probes. No agent or business logic yet. This phase establishes the foundation every later
phase builds on.

## Deliverables

- `pyproject.toml` (uv-managed, dependencies pinned, Ruff and mypy configured).
- `docker-compose.yml` running Postgres with the `vector` and `pg_trgm` extensions.
- `.env.example` with all variables required so far.
- `schema.py` providing idempotent `ensure_schema()` and read-only `verify_schema()` (no
  versioned migrations).
- `config.py`, `logging.py`, async DB engine, FastAPI entrypoint with lifespan, and the
  health routes.

## Prerequisites

- Python 3.11+, `uv`, and Docker available on the dev box.

## Scope of implementation

### Files created

```
pyproject.toml
docker-compose.yml
.env.example
src/app/__init__.py
src/app/config.py
src/app/logging.py
src/app/main.py
src/app/api/__init__.py
src/app/api/routes_health.py
src/app/db/__init__.py
src/app/db/engine.py
src/app/db/models.py
src/app/db/schema.py
```

### Files modified

```
none - this phase establishes the baseline
```

## Configuration variables introduced

```
DATABASE_URL=postgresql+asyncpg://app:app@localhost:5432/assistant
LOG_LEVEL=INFO
SERVICE_NAME=dynatrace-assistant
```

## Abstract functional definitions

```python
# src/app/config.py
from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central, environment-driven configuration for the entire container."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    service_name: str
    log_level: str
    database_url: str


@lru_cache
def get_settings() -> Settings:
    """Return a process-wide cached Settings instance to avoid re-reading the environment."""
    ...
```

```python
# src/app/logging.py
import logging


def configure_logging(level: str, service_name: str) -> None:
    """Configure structured, error-focused logging once at application startup."""
    ...


def get_logger(name: str) -> logging.Logger:
    """Return a module-scoped logger bound to the configured handlers."""
    ...
```

```python
# src/app/db/engine.py
from collections.abc import AsyncIterator
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession


def create_engine(database_url: str) -> AsyncEngine:
    """Create the async SQLAlchemy engine with a connection pool sized for the service."""
    ...


async def get_session() -> AsyncIterator[AsyncSession]:
    """Yield a request-scoped async session and ensure it is closed afterward."""
    ...


async def check_database(engine: AsyncEngine) -> bool:
    """Run a lightweight connectivity probe used by the readiness endpoint."""
    ...
```

```python
# src/app/main.py
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator
from fastapi import FastAPI


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Initialize shared resources (settings, logging, DB engine), ensure the schema, and dispose them on shutdown.

    ensure_schema runs here so the service self-heals and does not crash on a missing table.
    """
    ...


def create_app() -> FastAPI:
    """Build and return the configured FastAPI application instance."""
    ...
```

```python
# src/app/api/routes_health.py
from fastapi import APIRouter

router = APIRouter()


@router.get("/healthz")
async def healthz() -> dict[str, str]:
    """Return a static liveness response indicating the process is running."""
    ...


@router.get("/readyz")
async def readyz() -> dict[str, str]:
    """Return readiness only when the database is reachable and the expected schema is present.

    Uses verify_schema (read-only) and caches a successful result to avoid probing the
    database on every readiness check.
    """
    ...
```

```python
# src/app/db/schema.py
from sqlalchemy.ext.asyncio import AsyncEngine


async def ensure_schema(engine: AsyncEngine) -> list[str]:
    """Create any missing tables, extensions, indexes, and functions; safe to run repeatedly.

    Holds a Postgres advisory lock for the duration so concurrent app starts and job runs
    cannot race on DDL. Returns the names of objects it had to create.
    """
    ...


async def verify_schema(engine: AsyncEngine) -> list[str]:
    """Return the names of expected tables that are missing, without creating anything.

    Read-only check used by the readiness probe to confirm the schema is present before the
    service accepts traffic.
    """
    ...


def main() -> None:
    """Entrypoint for `python -m app.db.schema` supporting the create and check commands."""
    ...
```

## Local verification

```
docker compose up -d postgres
uv sync
uv run python -m app.db.schema create
uv run python -m app.db.schema check
uv run uvicorn app.main:app --port 8000
curl http://localhost:8000/healthz
curl http://localhost:8000/readyz
```

`schema create` applies the schema; `schema check` reports any missing tables and recreates
them. `/healthz` returns immediately. `/readyz` returns ready only when Postgres is
reachable and the schema is present.

## Exit criteria

- Service boots, loads settings, connects to Postgres, and ensures the schema on startup.
- `ensure_schema` is idempotent and advisory-locked; re-running it is a no-op.
- `verify_schema` correctly reports a missing table when one is dropped.
- Ruff and mypy pass on the scaffold.
- Both health endpoints behave as specified.
