# Phase 4 - Streaming Chat API, Sessions, and Retention

## Objective

Expose the agent through the real interface: a streaming `POST /chat` endpoint backed by
persistent multi-turn sessions in Postgres, with the full tool set wired in. Add the daily
retention job that enforces the snapshot and problem retention windows.

## Deliverables

- ADK Runner integration that maps agent events to typed SSE events.
- `POST /chat` (SSE), `GET /sessions`, `GET /sessions/{id}`.
- `DatabaseSessionService` persisting conversation history in Postgres.
- Full agent assembly: MCP toolset plus resolver, current-problems, and recall tools.
- `retention` job.

## Prerequisites

- Phases 1 through 3 complete (agent, catalog, problems stores, and tools).

## Session identity

No authentication in this phase. `POST /chat` accepts a caller-supplied `user_id` and an
optional `session_id` for session scoping. When the SSO service is integrated later, the
user id will be derived from the verified token with no change to the agent or storage.

## Scope of implementation

### Files created

```
src/app/agent/runner.py
src/app/api/routes_chat.py
src/app/api/routes_sessions.py
src/app/api/schemas.py
src/app/jobs/retention.py
```

ADK session tables are created and owned by `DatabaseSessionService` on first use, so no
schema file is added for them.

### Files modified

```
src/app/main.py         register the chat and sessions routers; build the session service in lifespan
src/app/agent/agent.py  expose build_full_agent assembling every tool for the runtime
.env.example            add session window and tool-result summary variables
src/app/config.py       add session history window and tool-result summary settings
```

## Configuration variables introduced

```
SESSION_HISTORY_WINDOW_TURNS=12
TOOL_RESULT_SUMMARY_MAX_CHARS=4000
```

## Abstract functional definitions

```python
# src/app/api/schemas.py
from typing import Literal
from pydantic import BaseModel


class ChatRequest(BaseModel):
    """Inbound chat message with caller-supplied identity for session scoping."""

    user_id: str
    message: str
    session_id: str | None = None


class SseEvent(BaseModel):
    """A single typed event emitted on the chat stream."""

    event: Literal["tool_call_started", "tool_result_summary", "token", "final", "error"]
    data: dict[str, object]
```

```python
# src/app/agent/runner.py
from collections.abc import AsyncIterator
from google.adk.agents import LlmAgent
from app.api.schemas import SseEvent


def build_session_service(database_url: str) -> object:
    """Construct the ADK DatabaseSessionService bound to the application database."""
    ...


def build_full_agent() -> LlmAgent:
    """Assemble the agent with all tools: MCP toolset, resolvers, and problem-cache tools."""
    ...


def summarize_tool_result(tool_name: str, result: object, max_chars: int) -> str:
    """Trim and summarize a large tool result before it re-enters the reasoning loop.

    Keeps the model context bounded and controls cost on verbose observability payloads.
    """
    ...


async def run_chat_stream(user_id: str, message: str, session_id: str | None) -> AsyncIterator[SseEvent]:
    """Run one chat turn and yield typed SSE events as the agent reasons and calls tools.

    Maps the ADK Runner event stream into tool-call, tool-result, token, final, and error
    events, applying history windowing and tool-result summarization.
    """
    ...
```

```python
# src/app/api/routes_chat.py
from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from app.api.schemas import ChatRequest

router = APIRouter()


@router.post("/chat")
async def chat(request: ChatRequest) -> StreamingResponse:
    """Accept a message and return a Server-Sent Events stream of the agent's response."""
    ...
```

```python
# src/app/api/routes_sessions.py
from fastapi import APIRouter

router = APIRouter()


@router.get("/sessions")
async def list_sessions(user_id: str) -> dict[str, object]:
    """Return the session list for a given user."""
    ...


@router.get("/sessions/{session_id}")
async def get_session(session_id: str) -> dict[str, object]:
    """Return the stored history for a single session."""
    ...
```

```python
# src/app/jobs/retention.py
async def run() -> None:
    """Ensure the schema, then enforce retention by pruning expired snapshots and old problem records."""
    ...


def main() -> None:
    """Entrypoint for `python -m app.jobs.retention`."""
    ...
```

## Local verification

```
uv run python -m app.db.schema check
uv run uvicorn app.main:app --reload --port 8000

curl -N -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{"user_id":"dev","message":"Any open problems on checkout right now?"}'
```

Confirm the stream emits `tool_call_started`, `tool_result_summary`, `token`, and `final`
events in order, that provenance labels appear, and that continuing with the returned
`session_id` preserves context across turns. Run `retention` and confirm expired rows are
removed.

## Exit criteria

- Streaming chat works end to end with correct event ordering and provenance.
- Sessions persist and continue across turns.
- Tool-result summarization keeps context bounded.
- Retention prunes correctly.
