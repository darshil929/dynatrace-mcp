# Phase 1 - Agent and Live MCP Connection

## Objective

Prove the core loop: a Gemini-backed ADK agent connected to the running Dynatrace Managed
MCP server, answering live questions about the environment. Interaction is through the ADK
dev UI so every tool call is visible while the system prompt is tuned.

## Deliverables

- Confirmed live MCP tool catalog and HTTP transport.
- `McpToolset` wiring to the running MCP server.
- A shared, throttled MCP access layer respecting the 20 calls / 20s budget.
- A single `LlmAgent` (Gemini 2.5 Flash) with the MCP toolset and system prompt v1.
- A working `adk web` session against the real Dynatrace tenant.

## Prerequisites

- Phase 0 complete.
- Vertex service account configured on the dev box.
- Dynatrace MCP server runnable locally in HTTP mode with a read-only token.

## First action

Introspect the running MCP server to confirm exact tool names, input schemas, and the HTTP
endpoint path and transport (SSE versus streamable-http). Wire against the confirmed shapes,
not assumptions.

## Scope of implementation

### Files created

```
src/app/services/__init__.py
src/app/services/mcp_client.py
src/app/agent/__init__.py
src/app/agent/agent.py
src/app/agent/tools/__init__.py
src/app/agent/tools/mcp_toolset.py
src/app/agent/prompts/system_prompt.md
```

### Files modified

```
pyproject.toml          add google-adk and Vertex/GenAI dependencies
.env.example            add Vertex and MCP variables
src/app/config.py       add model, MCP base URL, and rate-limit settings
```

## Configuration variables introduced

```
GOOGLE_GENAI_USE_VERTEXAI=TRUE
GOOGLE_CLOUD_PROJECT=<project-id>
GOOGLE_CLOUD_LOCATION=<region>
GOOGLE_APPLICATION_CREDENTIALS=<path-to-sa.json>
GEMINI_MODEL=gemini-2.5-flash
MCP_BASE_URL=http://localhost:3000
MCP_RATE_LIMIT_MAX_CALLS=20
MCP_RATE_LIMIT_WINDOW_SECONDS=20
```

## Abstract functional definitions

```python
# src/app/services/mcp_client.py
import asyncio
from collections.abc import Awaitable, Callable
from typing import TypeVar

T = TypeVar("T")


class RateLimiter:
    """Token-bucket limiter that caps outbound MCP calls to the server's configured window.

    Shared by both the agent tools and the sync jobs so the combined call rate never trips
    the Dynatrace MCP server limit.
    """

    def __init__(self, max_calls: int, window_seconds: float) -> None:
        ...

    async def acquire(self) -> None:
        """Block until a call slot is available within the current window."""
        ...


class McpClient:
    """Thin wrapper around MCP access that enforces rate limiting and retry-with-backoff."""

    def __init__(self, base_url: str, limiter: RateLimiter) -> None:
        ...

    async def call(self, func: Callable[..., Awaitable[T]], *args: object, **kwargs: object) -> T:
        """Run an MCP-bound coroutine under the shared rate limit, retrying transient failures with backoff."""
        ...
```

```python
# src/app/agent/tools/mcp_toolset.py
from google.adk.tools.mcp_tool import McpToolset


def build_mcp_toolset(base_url: str) -> McpToolset:
    """Construct the ADK McpToolset bound to the Dynatrace MCP server over HTTP.

    The connection params (SSE or streamable-http) are selected based on the transport
    confirmed during introspection.
    """
    ...
```

```python
# src/app/agent/agent.py
from google.adk.agents import LlmAgent


def load_system_prompt() -> str:
    """Load the versioned system prompt that defines tool doctrine and provenance rules."""
    ...


def build_agent(model: str, mcp_base_url: str) -> LlmAgent:
    """Assemble the root LlmAgent with the MCP toolset and the system instruction.

    This is the single entrypoint used by both adk web and, later, the FastAPI runner.
    """
    ...


root_agent = build_agent(...)  # discovered by adk web / adk run
```

## System prompt v1 (content outline for `system_prompt.md`)

- Role as an expert SRE observability assistant for this Dynatrace Managed environment.
- Tool doctrine: prefer narrow, targeted live queries; resolve entity context before deep
  lookups; never run broad scans.
- Rate-limit discipline: narrow time ranges and specific entity selectors.
- Investigation playbook: identify entity, list problems, inspect dependencies, pull
  metrics and logs.
- Mandatory provenance tag `[Live Dynatrace]` on every live fact.
- Read-only and honesty guardrails.

## Local verification

```
# Terminal A
DT_ENVIRONMENT_CONFIGS='[...]' npx @dynatrace-oss/dynatrace-managed-mcp-server@latest --http --port 3000

# Terminal B
uv run adk web
```

In the dev UI, ask live questions (for example, current open problems on a known service)
and confirm the agent issues the expected MCP tool calls and returns grounded answers with
provenance.

## Exit criteria

- Agent connects to the live MCP and answers real questions end to end.
- Tool calls are visible and correctly scoped (narrow time ranges, specific selectors).
- System prompt v1 reliably enforces provenance tagging.
