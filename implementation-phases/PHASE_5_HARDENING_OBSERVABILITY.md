# Phase 5 - System Prompt Hardening, Observability, and Polish

## Objective

Move from a working agent to a dependable one. Harden the system prompt against real
incident questions, enable OpenTelemetry export of agent traces into the organization's own
Dynatrace, and finalize configuration so the container is ready for the separately scoped
deployment work.

## Deliverables

- Iterated system prompt v2 validated against a fixed set of representative questions.
- OpenTelemetry tracing exported via OTLP into Dynatrace.
- Configuration consolidation and final review against the coding standards.

## Prerequisites

- Phases 1 through 4 complete.

## Scope of implementation

### Files created

```
src/app/observability/__init__.py
src/app/observability/tracing.py
docs/prompt_eval_questions.md
```

### Files modified

```
src/app/agent/prompts/system_prompt.md   revise to v2 against the evaluation question set
src/app/main.py                          configure tracing in lifespan when enabled
pyproject.toml                           add OpenTelemetry and OTLP exporter dependencies
.env.example                             add OTEL and tracing variables
src/app/config.py                        add OTLP endpoint, headers, and tracing toggle settings
```

## Configuration variables introduced

```
OTEL_EXPORTER_OTLP_ENDPOINT=<dynatrace-otlp-endpoint>
OTEL_EXPORTER_OTLP_HEADERS=<auth-header>
OTEL_SERVICE_NAME=dynatrace-assistant
TRACING_ENABLED=false
```

## Abstract functional definitions

```python
# src/app/observability/tracing.py
def configure_tracing(endpoint: str, headers: str, service_name: str, enabled: bool) -> None:
    """Configure OpenTelemetry export of ADK and FastAPI spans to the OTLP endpoint.

    Tracing is disabled by default for local development and enabled where an OTLP endpoint
    is configured, sending the assistant's own traces into the same Dynatrace platform it
    queries.
    """
    ...
```

```python
# Prompt evaluation harness (functional description, not a test suite)
async def evaluate_prompt(questions: list[str]) -> list[dict[str, object]]:
    """Run a fixed set of representative questions through the agent for manual review.

    Used to compare prompt revisions on tool selection, provenance correctness, and
    rate-limit discipline. This is a development aid, not an automated test.
    """
    ...
```

## System prompt hardening focus

Iterate the prompt against the fixed question set in `docs/prompt_eval_questions.md`,
covering: entity resolution before deep queries, correct choice between cached overview and
live investigation, recent-incident recall, consistent provenance tagging, narrow time
ranges and selectors under the rate limit, and honest "not found" behavior. Capture the
revision as system prompt v2.

## Representative question categories for evaluation

- Single-entity health ("is checkout healthy right now?").
- Root-cause exploration ("why is checkout slow?").
- Cross-reference with recent history ("have we seen this this week?").
- Broad overview ("what is currently broken?").
- Negative cases (an entity or problem that does not exist).

## Local verification

```
uv run uvicorn app.main:app --port 8000
# With TRACING_ENABLED=true and a valid OTLP endpoint, confirm spans appear in Dynatrace.
```

Run the evaluation question set, review tool selection and provenance for each, and confirm
agent traces (model invocations and tool calls) are visible in Dynatrace when tracing is
enabled.

## Exit criteria

- System prompt v2 handles all evaluation categories correctly and consistently.
- Agent traces are visible in Dynatrace via OTLP.
- Ruff and mypy pass across the whole container; configuration is finalized.
- The Python container is feature-complete for the separately scoped deployment phase.
