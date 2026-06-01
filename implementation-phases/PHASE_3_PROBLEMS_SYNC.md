# Phase 3 - Problems Sync, Cache Tools, and Tab API

## Objective

Maintain a local problems cache and recent-incident history. A 30-minute sync writes a
relational problems table (for the dashboard tab and cheap overviews) and a rolling 7-day
set of daily problem snapshots (for semantic recall), generating Gemini summaries only for
new or changed problems.

## Deliverables

- `dynatrace_problems` (relational, ~60 day retention) and `problem_snapshots`
  (pgvector, daily, 7 day retention) models and ensure_schema additions.
- Problem summarizer using Gemini.
- `problems_sync` job at 30-minute cadence with change detection.
- `get_current_problems` and `recall_recent_problems` agent tools.
- `GET /problems` endpoint serving open problems for the tab.

## Prerequisites

- Phase 2 complete (embeddings and MCP client available).

## Scope of implementation

### Files created

```
src/app/services/summarizer.py
src/app/db/repositories/problems_repo.py
src/app/db/repositories/snapshots_repo.py
src/app/jobs/problems_sync.py
src/app/agent/tools/problems_cache.py
src/app/api/routes_problems.py
```

### Files modified

```
src/app/db/models.py    add dynatrace_problems and problem_snapshots models
src/app/db/schema.py    add problems and snapshots DDL, including the snapshot HNSW index
src/app/main.py         register the problems router
src/app/agent/agent.py  register get_current_problems and recall_recent_problems on the agent
.env.example            add problems sync and retention variables
src/app/config.py       add sync window, retention windows, and summary model settings
```

## Configuration variables introduced

```
PROBLEMS_SYNC_WINDOW=now-24h
PROBLEMS_RELATIONAL_RETENTION_DAYS=60
PROBLEM_SNAPSHOT_RETENTION_DAYS=7
SUMMARY_MODEL=gemini-2.5-flash
```

## Abstract functional definitions

```python
# src/app/services/summarizer.py
class ProblemSummarizer:
    """Generates concise natural-language summaries of Dynatrace problems with Gemini."""

    def __init__(self, model: str) -> None:
        ...

    async def summarize(self, problem: dict[str, object]) -> str:
        """Return a short operator-facing summary for a single problem record."""
        ...
```

```python
# src/app/db/repositories/problems_repo.py
from dataclasses import dataclass
from datetime import datetime


@dataclass
class ProblemRecord:
    """A normalized Dynatrace problem stored in the relational cache."""

    problem_id: str
    title: str
    severity: str
    status: str
    affected_entity_ids: list[str]
    start_time: datetime
    last_changed: datetime
    summary: str | None


class ProblemsRepository:
    """Persistence for the relational problems cache that backs the tab and quick overviews."""

    async def upsert(self, record: ProblemRecord, raw: dict[str, object]) -> bool:
        """Insert or update a problem and report whether it is new or materially changed.

        The returned flag drives change detection so summaries and snapshots are only
        regenerated when the problem actually changed.
        """
        ...

    async def list_open(self) -> list[ProblemRecord]:
        """Return currently open problems for the dashboard tab."""
        ...

    async def prune_older_than(self, days: int) -> int:
        """Delete problems past the relational retention window and return the count removed."""
        ...
```

```python
# src/app/db/repositories/snapshots_repo.py
from dataclasses import dataclass
from datetime import date


@dataclass
class SnapshotMatch:
    """A recalled recent problem snapshot with its semantic similarity score."""

    problem_id: str
    snapshot_date: date
    text_blob: str
    score: float


class SnapshotsRepository:
    """Persistence and semantic recall for the rolling 7-day problem snapshot vectors."""

    async def upsert_daily(self, problem_id: str, text_blob: str, embedding: list[float]) -> None:
        """Write or replace today's snapshot for a problem (one row per problem per day)."""
        ...

    async def recall(self, embedding: list[float], k: int) -> list[SnapshotMatch]:
        """Return the most semantically similar recent problem snapshots for context."""
        ...

    async def prune_older_than(self, days: int) -> int:
        """Delete snapshots past the 7-day window and return the count removed."""
        ...
```

```python
# src/app/jobs/problems_sync.py
async def run() -> None:
    """Synchronize Dynatrace problems into the local stores.

    Ensures the schema first, then lists open and recent problems through the throttled MCP
    client, upserts the relational cache, and for new or changed problems only, regenerates
    the Gemini summary and writes today's snapshot vector.
    """
    ...


def main() -> None:
    """Entrypoint for `python -m app.jobs.problems_sync`."""
    ...
```

```python
# src/app/agent/tools/problems_cache.py
async def get_current_problems() -> dict[str, object]:
    """Return open problems from the relational cache with the last sync timestamp.

    Used for cheap overviews without spending an MCP call; results are labeled as cached.
    """
    ...


async def recall_recent_problems(query: str) -> dict[str, object]:
    """Return recent problems semantically similar to the query from the 7-day snapshots."""
    ...
```

```python
# src/app/api/routes_problems.py
from fastapi import APIRouter

router = APIRouter()


@router.get("/problems")
async def list_problems() -> dict[str, object]:
    """Return open problems with summaries and the last sync time for the dashboard tab."""
    ...
```

## Local verification

```
uv run python -m app.db.schema check
uv run python -m app.jobs.problems_sync
curl http://localhost:8000/problems
uv run adk web
```

Confirm the tab endpoint returns open problems with summaries and a sync timestamp. In the
agent, confirm overview questions use the cache (labeled with time) while targeted
investigation still goes live, and that "has this happened recently" uses snapshot recall.

## Exit criteria

- Problems sync populates relational and snapshot stores with correct change detection.
- Summaries regenerate only on change.
- Tab endpoint and both cache tools behave as specified.
