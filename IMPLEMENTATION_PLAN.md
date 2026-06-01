# Dynatrace Observability Assistant - Python Container Implementation Plan

## 0. Purpose and scope

This document is the agreed implementation plan for the Python backend container of an
AI observability assistant. The assistant lets an engineer ask natural-language questions
and receive grounded answers about the live state of the organization's Dynatrace Managed
environment. It is an autonomous ADK agent powered by Gemini 2.5 Flash on Vertex AI,
connected to the Dynatrace Managed MCP server for live data, backed by Postgres
(pgvector) for a local entity/metric catalog and a problems cache.

### In scope (this plan)

- The complete Python container: ADK agent, tools, FastAPI service, streaming, sessions,
  Postgres/pgvector data layer, and the three sync jobs.
- Local-first development on a single dev box using docker-compose Postgres and a locally
  run Dynatrace MCP server.

### Out of scope (handled separately)

- Node chat backend.
- React frontend.
- Deployment manifests (Kubernetes, CronJobs, ingress).
- Automated test suites.
- Authentication. The organization already has an SSO-based auth service that will be
  integrated with the bot manually at a later stage. Until then the service accepts a
  caller-supplied user identifier for session scoping.

---

## 1. Architecture summary

Two knowledge planes:

- Live plane: Dynatrace Managed MCP server (Node.js, run in HTTP mode), reached through
  ADK `McpToolset`. Always queried fresh. Source of truth for authoritative answers.
- Local plane: Postgres (pgvector) holding a slow-changing entity/metric catalog for
  name resolution, a relational problems cache for a dashboard tab, and a rolling 7-day
  set of daily problem snapshots for recent-incident recall.

The agent decides per turn which tools to call, iterates, and synthesizes an answer with
explicit source attribution.

### Component topology (local)

```
            curl / tiny SSE client / adk web
                          |
                          v
        FastAPI app  (uvicorn)  ----  ADK LlmAgent (Gemini 2.5 Flash, Vertex)
           |    |                         |
           |    |   tools:                |
           |    |     McpToolset          +--> Vertex Gemini (generation + embeddings)
           |    |     resolve_entity
           |    |     resolve_metric
           |    |     get_current_problems
           |    |     recall_recent_problems
           |    |
           |    +--> Dynatrace MCP server (npx --http --port 3000, separate terminal)
           |               |
           |               v
           |          Dynatrace Managed v2 APIs
           v
        Postgres + pgvector (docker-compose)
           - dt_catalog            (entities + metrics, hybrid search)
           - dynatrace_problems    (relational cache, ~60 days)
           - problem_snapshots     (daily vectors, rolling 7 days)
           - ADK session tables

   Jobs (run manually now, CronJobs later):
     catalog_sync (24h)  |  problems_sync (30m)  |  retention (daily)
```

---

## 2. Confirmed design decisions

| Topic | Decision |
|---|---|
| Model | Gemini 2.5 Flash on Vertex AI for all generation |
| Embeddings | `gemini-embedding-001` (Gemini for all model work) |
| Data residency | Storage and services in AWS; only model inference calls Vertex |
| MCP transport | HTTP mode (`--http --port 3000`), separate process; agent connects over the network |
| MCP rate limit | Kept at server default 20 calls / 20s; respected by a shared client-side throttle |
| Entity catalog | Hybrid: daily seed sync (services, applications) + lazy live fallback for misses |
| Metric catalog | Included; same hybrid resolution |
| Catalog cadence | 24h |
| Resolution method | Parallel lexical (full-text + trigram) and vector, fused with RRF (K=60, over-fetch 20 each, top-k); exact-match shortcut; live-MCP miss fallback |
| Problems tab | Open problems only displayed; recently-closed retained in DB |
| Problems relational retention | ~60 days |
| Problem vectors | Daily snapshots per problem, rolling 7 days |
| Gemini summaries | Generated only for new or changed problems |
| Sessions | ADK `DatabaseSessionService` on the same Postgres |
| Local DB | Postgres + pgvector via docker-compose |
| Interaction | `adk web` for prompt iteration; FastAPI `/chat` SSE as the real interface |
| Auth | Removed for now; caller supplies user id; SSO integrated manually later |

---

## 3. Dynatrace MCP server (live plane)

Official server: `@dynatrace-oss/dynatrace-managed-mcp-server`.

Run locally in a dedicated terminal:

```
DT_ENVIRONMENT_CONFIGS='[{ "alias":"prod", "dynatraceUrl":"https://<managed-host>/e/<env-id>", "apiEndpointUrl":"https://<managed-host>/e/<env-id>/api", "environmentId":"<env-id>", "apiToken":"<read-only-token>" }]' \
npx @dynatrace-oss/dynatrace-managed-mcp-server@latest --http --port 3000
```

Required read-only token scopes: `problems.read`, `entities.read`, `metrics.read`,
`logs.read`, `slo.read`, `events.read`, `securityProblems.read`, `auditLogs.read`,
`networkZones.read`, `DataExport`.

Expected tool names (to be confirmed by live tool introspection during Phase 1):

| Tool | Use |
|---|---|
| `list_problems` | Current and recent problems |
| `get_problem_details` | Full problem record |
| `list_security_problems` / `get_security_problem_details` | Vulnerabilities |
| `list_entities` / `get_entity` | Entity discovery and detail; relationships |
| `list_slos` / `get_slo_details` | SLOs and error budgets |
| `list_events` / `get_event_details` | System events |
| `search_logs` / `get_logs` | Log investigation |
| `execute_metric_query` / `list_metrics` | Metrics (v2) and metric descriptors |

Note on transport: the `--http` mode exposes an HTTP endpoint at `http://localhost:3000`.
The exact path and whether ADK connects via SSE or streamable-http connection params is
confirmed during Phase 1 against the running server. ADK supports both.

---

## 4. Data model (Postgres + pgvector)

Extension: `vector` (pgvector), plus `pg_trgm` for trigram matching.

### 4.1 dt_catalog (hybrid search)

| Column | Type | Notes |
|---|---|---|
| `entity_id` | text, pk | Dynatrace entity id or metric key |
| `kind` | text | `SERVICE` \| `APPLICATION` \| `METRIC` |
| `display_name` | text | Human name |
| `description` | text | Optional (metric description, etc.) |
| `tags` | jsonb | Tags / metadata |
| `embedding` | vector | `gemini-embedding-001` output |
| `name_tsv` | tsvector | Full-text over name + description |
| `source` | text | `sync` \| `lazy` |
| `refreshed_at` | timestamptz | Last refresh |

Indexes: HNSW on `embedding`, GIN on `name_tsv`, GIN trigram on `display_name`.

### 4.2 dynatrace_problems (relational cache, ~60 days)

| Column | Type | Notes |
|---|---|---|
| `problem_id` | text, pk | |
| `title` | text | |
| `severity` | text | |
| `status` | text | OPEN / CLOSED |
| `impact_level` | text | |
| `affected_entity_ids` | text[] | |
| `root_cause` | text | |
| `start_time` | timestamptz | |
| `end_time` | timestamptz | nullable |
| `last_changed` | timestamptz | Change detection key |
| `raw` | jsonb | Full MCP payload |
| `summary` | text | Gemini-generated |
| `summary_model_version` | text | |
| `synced_at` | timestamptz | |

### 4.3 problem_snapshots (daily vectors, rolling 7 days)

| Column | Type | Notes |
|---|---|---|
| `id` | uuid, pk | |
| `problem_id` | text | FK to problems |
| `snapshot_date` | date | One row per problem per day |
| `text_blob` | text | Title + summary + entities + category |
| `embedding` | vector | `gemini-embedding-001` |
| `created_at` | timestamptz | |

Unique on (`problem_id`, `snapshot_date`). HNSW index on `embedding`.

### 4.4 ADK session tables

Created and managed by ADK `DatabaseSessionService` against the same database URL.

### 4.5 Schema management

The container does not use versioned migrations. Schema is applied idempotently by
`ensure_schema()`, which combines SQLAlchemy `create_all(checkfirst=True)` for tables with
explicit idempotent SQL for extensions (`vector`, `pg_trgm`), the HNSW/GIN/trigram indexes,
and the `resolve` function. The whole routine runs under a Postgres advisory lock so
concurrent app starts and job runs cannot race on DDL. It is called on FastAPI startup and
at the start of every sync job, so any process that needs the schema guarantees it first
and the service self-heals if a table is missing. A read-only `verify_schema()` reports
missing tables without creating them and backs the `/readyz` probe. ADK session tables are
created and owned by `DatabaseSessionService`, not by `ensure_schema()`. Additive column
changes are handled with idempotent `ALTER TABLE ... ADD COLUMN IF NOT EXISTS`; destructive
changes are applied manually.

### 4.6 Resolver function

A single SQL function `resolve(query_text, query_embedding, k)`:

1. Trigram candidate list (top 20 by similarity).
2. Full-text candidate list (top 20 by rank).
3. Vector candidate list (top 20 by cosine distance).
4. Fuse with Reciprocal Rank Fusion, `rrf = sum(1 / (60 + rank_i))`, return top k.

The Python tool wraps this with an exact-name shortcut (return immediately on a unique
exact match) and a live-MCP fallback (`find_entity_by_name` / `list_entities` /
`list_metrics`) that writes the resolved item back into `dt_catalog` with `source='lazy'`.

---

## 5. Agent and tools

### 5.1 Agent

- `LlmAgent`, model Gemini 2.5 Flash.
- System instruction from a versioned file `agent/prompts/system_prompt.md`.
- Bounded history window (last N turns plus optional rolling summary) to control tokens.
- All MCP calls routed through a shared throttle (20 calls / 20s token bucket with backoff)
  used by both the agent tools and the sync jobs.

### 5.2 Tools exposed to the model

| Tool | Backing | Provenance label |
|---|---|---|
| `McpToolset` (all live tools) | Dynatrace MCP | `[Live Dynatrace]` |
| `resolve_entity` | dt_catalog hybrid + live fallback | internal |
| `resolve_metric` | dt_catalog hybrid + live fallback | internal |
| `get_current_problems` | dynatrace_problems (open) | `[Cached HH:MM]` |
| `recall_recent_problems` | problem_snapshots (7d, semantic) | `[Recent History]` |

### 5.3 System prompt v1 (outline)

- Role: expert SRE observability assistant for this Dynatrace Managed environment.
- Tool doctrine:
  - Resolve human names to entity ids locally first (`resolve_entity` / `resolve_metric`).
  - Use `get_current_problems` for a quick overview (label as cached, state the time).
  - Use live MCP tools for authoritative, targeted investigation.
  - Use `recall_recent_problems` for "has this happened recently" context.
- Rate-limit discipline: narrow time ranges, specific entity selectors, avoid broad scans,
  respect the 20/20s budget.
- Investigation playbook: resolve entity, list problems, inspect dependencies, pull
  metrics and logs, cross-reference recent snapshots.
- Mandatory source attribution on every fact: `[Live Dynatrace]`, `[Cached HH:MM]`,
  `[Recent History]`.
- Read-only and honesty guardrails: never imply an action was taken; prefer "not found"
  over guessing.

---

## 6. FastAPI service and streaming

### 6.1 Endpoints

| Method / path | Purpose |
|---|---|
| `POST /chat` | Send a message; returns an SSE stream |
| `GET /problems` | Current open problems with summaries (the tab) |
| `GET /sessions` | List sessions for a user |
| `GET /sessions/{id}` | Retrieve a session's history |
| `GET /healthz` | Liveness |
| `GET /readyz` | Readiness (DB reachable, MCP reachable) |

### 6.2 Session identity (no auth yet)

`POST /chat` accepts `user_id` and optional `session_id` (header or body). The service
creates or continues the ADK session for that user. When SSO is integrated, the user id
will be derived from the verified token instead, with no change to the agent or storage.

### 6.3 SSE event contract

The ADK Runner event stream is mapped to typed SSE events:

| Event | Payload |
|---|---|
| `tool_call_started` | tool name, arguments |
| `tool_result_summary` | tool name, trimmed/summarized result |
| `token` | incremental answer text |
| `final` | full final answer |
| `error` | error message |

Large MCP results are summarized before re-entering the reasoning loop to control context
and cost.

---

## 7. Sync jobs

Each job is a standalone module runnable as `python -m app.jobs.<name>`. They share the
DB layer, the throttled MCP client, the embeddings wrapper, and the summarizer.

### 7.1 catalog_sync (24h cadence)

- Enumerate `SERVICE` and `APPLICATION` entities (per-type selectors, paginated, throttled)
  and metric descriptors (`list_metrics`).
- Embed each name/description with `gemini-embedding-001`.
- Upsert into `dt_catalog` with `source='sync'`; refresh `refreshed_at`.

### 7.2 problems_sync (30m cadence)

- `list_problems` scoped to open plus a recent window.
- For each problem, upsert `dynatrace_problems` (full `raw` payload).
- Change detection by `last_changed`: only new or changed problems get a fresh Gemini
  `summary` and a `problem_snapshots` row for today (one per problem per day).

### 7.3 retention (daily cadence)

- Delete `problem_snapshots` older than 7 days.
- Delete `dynatrace_problems` older than ~60 days.

---

## 8. Configuration, logging, observability

- Configuration is fully environment-driven (`config.py`, pydantic-settings). In dev,
  values are pulled from AWS Secrets Manager onto the dev box; later from Kubernetes
  secrets. Keys include: Vertex project/location/credentials, DB DSN, MCP base URL,
  model and embedding names, rate-limit window, retention windows.
- Logging is structured, error-focused, with minimal success markers only where useful.
- Observability: ADK emits OpenTelemetry; exported via OTLP into the organization's own
  Dynatrace (wiring stubbed in local dev, enabled in deployment).

---

## 9. Repository structure

```
dynatrace-assistant/
  pyproject.toml                 (uv-managed, google-adk pinned)
  docker-compose.yml             (Postgres + pgvector for local dev)
  .env.example                   (Vertex + MCP + DB variables)
  src/app/
    main.py                      FastAPI entrypoint, lifespan (DB pool, MCP warmup)
    config.py                    env-driven settings
    logging.py                   structured logging setup
    api/
      routes_chat.py             POST /chat (SSE)
      routes_problems.py         GET /problems
      routes_sessions.py         sessions
      routes_health.py           healthz / readyz
    agent/
      agent.py                   LlmAgent assembly
      runner.py                  ADK Runner + event-to-SSE mapping
      prompts/system_prompt.md
      tools/
        mcp_toolset.py           McpToolset wiring
        resolver.py              resolve_entity / resolve_metric
        problems_cache.py        get_current_problems / recall_recent_problems
    services/
      mcp_client.py              throttled MCP access (shared)
      embeddings.py              gemini-embedding-001 wrapper
      summarizer.py              Gemini problem summary
    db/
      engine.py                  async SQLAlchemy (asyncpg)
      models.py                  ORM models
      schema.py                  ensure_schema / verify_schema (idempotent DDL, advisory-locked)
      repositories/
        catalog_repo.py
        problems_repo.py
        snapshots_repo.py
    jobs/
      catalog_sync.py
      problems_sync.py
      retention.py
```

---

## 10. Build phases

| Phase | Deliverable |
|---|---|
| 0 | Scaffold: pyproject (uv), config, logging, async DB engine, idempotent ensure_schema, docker-compose Postgres+pgvector, health endpoints |
| 1 | Confirm live MCP tools and transport; wire `McpToolset`; bare `LlmAgent` answering live questions via `adk web`; system prompt v1 |
| 2 | Catalog schema (ensure_schema additions); `catalog_sync`; hybrid `resolve_entity` / `resolve_metric` tools |
| 3 | `problems_sync` (relational + daily snapshots + Gemini summaries); `get_current_problems` / `recall_recent_problems`; `GET /problems` |
| 4 | FastAPI `POST /chat` SSE streaming; ADK `DatabaseSessionService`; `retention` job |
| 5 | System-prompt hardening against real questions; OTel wiring; config polish |

Phase 1 begins with confirming the running MCP server's actual tool list and transport, so
the toolset wiring and the system prompt are built against real tool shapes.

---

## 11. Local development workflow

### 11.1 One-time setup

```
# Python toolchain
uv sync

# Local database
docker compose up -d postgres        # Postgres with pgvector and pg_trgm

# Apply schema (idempotent; safe to re-run)
uv run python -m app.db.schema create

# Environment
cp .env.example .env                 # then fill Vertex + MCP + DB values
```

Required environment values (`.env`):

```
GOOGLE_GENAI_USE_VERTEXAI=TRUE
GOOGLE_CLOUD_PROJECT=<project-id>
GOOGLE_CLOUD_LOCATION=<region>
GOOGLE_APPLICATION_CREDENTIALS=<path-to-sa.json>
GEMINI_MODEL=gemini-2.5-flash
EMBEDDING_MODEL=gemini-embedding-001
DATABASE_URL=postgresql+asyncpg://app:app@localhost:5432/assistant
MCP_BASE_URL=http://localhost:3000
```

### 11.2 Running the stack (multiple terminals)

Terminal A - Dynatrace MCP server:

```
DT_ENVIRONMENT_CONFIGS='[...]' \
npx @dynatrace-oss/dynatrace-managed-mcp-server@latest --http --port 3000
```

Terminal B - prompt iteration with the ADK dev UI (Phase 1 onward):

```
uv run adk web
```

`adk web` opens a local browser UI. Use it to chat with the agent and inspect every tool
call, its arguments, and the raw tool result. This is the fastest way to tune the system
prompt and the tool doctrine because the agent's reasoning and each MCP call are visible.

Terminal B (alternative) - pure terminal chat:

```
uv run adk run src/app/agent
```

`adk run` gives a plain terminal conversation with no UI, useful once the prompt is stable.

Terminal C - the FastAPI service (Phase 4 onward):

```
uv run uvicorn app.main:app --reload --port 8000
```

### 11.3 Exercising the FastAPI streaming endpoint

Open a session and stream a response with curl (`-N` disables buffering so SSE events
appear as they arrive):

```
curl -N -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{"user_id":"dev","message":"Are there any open problems on the checkout service right now?"}'
```

Expected event sequence on the stream:

```
event: tool_call_started
data: {"tool":"resolve_entity","args":{"query":"checkout"}}

event: tool_call_started
data: {"tool":"list_problems","args":{"entitySelector":"...","from":"now-2h"}}

event: tool_result_summary
data: {"tool":"list_problems","summary":"1 open problem ..."}

event: token
data: {"text":"There is 1 open problem ..."}

event: final
data: {"text":"There is 1 open problem on checkout ... [Live Dynatrace]"}
```

Continue the same conversation by passing the returned `session_id`:

```
curl -N -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{"user_id":"dev","session_id":"<id>","message":"What changed in the last hour?"}'
```

Read the problems tab data:

```
curl http://localhost:8000/problems
```

### 11.4 Populating the caches locally

Run the jobs by hand during development (they become CronJobs later):

```
uv run python -m app.jobs.catalog_sync     # build the entity/metric catalog
uv run python -m app.jobs.problems_sync     # populate the problems cache + snapshots
uv run python -m app.jobs.retention         # prune old snapshots and problems
```

### 11.5 Typical iteration loop

1. Start Postgres (Terminal background) and the MCP server (Terminal A).
2. Run `catalog_sync` and `problems_sync` once to populate local data.
3. Iterate the system prompt and tools using `adk web` (Terminal B) against real questions.
4. Once stable, run the FastAPI service (Terminal C) and exercise `POST /chat` via curl to
   validate streaming, sessions, and provenance labels end to end.

---

## 12. Coding standards and conventions

All Python code in this container follows these standards. These reflect the professional
production baseline for Python in 2026: PEP 8 style, the src layout, modern type hints, and
the Ruff plus mypy quality stack.

### 12.1 Style and structure

- Follow PEP 8 and the Google Python Style Guide for naming, layout, and imports.
- Use the `src/` layout (already reflected in the repository structure).
- Organize modules by responsibility (api, agent, services, db, jobs). One clear concern
  per module.
- Target Python 3.11+.

### 12.2 Type safety

- Add type hints to all public functions, methods, and module-level callables.
- Use modern built-in generics and union syntax (`list[str]`, `dict[str, int]`, `X | None`).
- Prefer precise types over `Any`. Model structured data with Pydantic models, `TypedDict`,
  `dataclass`, or `Protocol` rather than `dict[str, Any]` when the shape is known.
- Code must pass mypy.

### 12.3 Async and FastAPI

- Use `async def` for I/O-bound paths (database, MCP calls, model calls) and await without
  blocking the event loop.
- Use Pydantic models for all request and response schemas and for settings.
- Keep route handlers thin: validation and orchestration in routes, real work in services.

### 12.4 Tooling

- Ruff for linting and formatting (replaces Black, isort, flake8, pylint).
- mypy for static type checking.
- Both run clean before any change is considered complete.

### 12.5 Comments and documentation

- Add short professional descriptive comments (one or two sentences) only for critical
  functional logic, where the intent or the reason behind an approach is not obvious from
  the code itself. Examples: the RRF fusion step, the MCP rate-limit throttle, the
  change-detection logic in problems_sync, the tool-result summarization.
- Do not comment trivial or self-explanatory code.
- Public modules, classes, and non-trivial functions carry concise docstrings (triple
  double-quoted) describing purpose, not implementation detail.
- This supersedes the earlier no-comments preference: targeted, high-value comments are
  expected on critical logic.

### 12.6 Formatting prohibitions

- No emojis, icons, ticks, crosses, or other decorative symbols anywhere in the code,
  comments, docstrings, or log messages.
- Log messages are plain, specific, and error-focused, with minimal success markers only
  where they carry operational value.

### 12.7 Logging and errors

- Use structured logging configured centrally in `logging.py`.
- Log at error level with specific, actionable context. Avoid noisy info logging.
- Raise precise exceptions; do not swallow errors silently.

---

## 13. First action when implementation begins

Confirm the running Dynatrace MCP server's actual tool catalog and HTTP transport by
introspecting the live server (and cross-checking the repository), then proceed with
Phase 0 scaffolding. No code is written until explicitly requested.
