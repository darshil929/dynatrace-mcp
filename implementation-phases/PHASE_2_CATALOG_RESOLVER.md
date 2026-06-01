# Phase 2 - Entity/Metric Catalog and Hybrid Resolver

## Objective

Give the agent fast, rate-limit-free name resolution. Build the `dt_catalog` table and the
hybrid search that turns human names and phrases (for example "checkout", "response time")
into Dynatrace entity ids and metric keys, using lexical and vector retrieval fused with
Reciprocal Rank Fusion, with a live-MCP fallback for misses.

## Deliverables

- `dt_catalog` model and `ensure_schema` additions with HNSW, full-text, and trigram indexes.
- Embedding service using `gemini-embedding-001`.
- `catalog_sync` job (services, applications, metric descriptors) at 24h cadence.
- The `resolve(query, embedding, k)` SQL function implementing RRF.
- `resolve_entity` and `resolve_metric` agent tools with exact-match shortcut and live
  fallback.

## Prerequisites

- Phase 1 complete (MCP client and toolset available).

## Scope of implementation

### Files created

```
src/app/services/embeddings.py
src/app/db/repositories/__init__.py
src/app/db/repositories/catalog_repo.py
src/app/jobs/__init__.py
src/app/jobs/catalog_sync.py
src/app/agent/tools/resolver.py
```

### Files modified

```
src/app/db/models.py    add the dt_catalog model
src/app/db/schema.py    add dt_catalog DDL: HNSW/GIN/trigram indexes and the resolve() function
pyproject.toml          add the embedding client dependency if not already present
.env.example            add embedding and resolver variables
src/app/config.py       add embedding model, catalog kinds, and resolver settings
src/app/agent/agent.py  register resolve_entity and resolve_metric on the agent
```

## Configuration variables introduced

```
EMBEDDING_MODEL=gemini-embedding-001
CATALOG_ENTITY_KINDS=SERVICE,APPLICATION
RESOLVER_TOP_K=5
RESOLVER_OVERFETCH=20
RRF_K=60
```

## Data model

`dt_catalog`: `entity_id` (pk), `kind`, `display_name`, `description`, `tags` (jsonb),
`embedding` (vector), `name_tsv` (tsvector), `source` (`sync` or `lazy`), `refreshed_at`.
Indexes: HNSW on `embedding`, GIN on `name_tsv`, GIN trigram on `display_name`.

## Abstract functional definitions

```python
# src/app/services/embeddings.py
class EmbeddingClient:
    """Wrapper around the Gemini embedding model used for catalog and snapshot vectors."""

    def __init__(self, model: str) -> None:
        ...

    async def embed(self, text: str) -> list[float]:
        """Return the embedding vector for a single text input."""
        ...

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        """Return embedding vectors for a batch of inputs, minimizing model round-trips."""
        ...
```

```python
# src/app/db/repositories/catalog_repo.py
from dataclasses import dataclass


@dataclass
class CatalogItem:
    """A single resolvable catalog entry (entity or metric) with its metadata."""

    entity_id: str
    kind: str
    display_name: str
    score: float


class CatalogRepository:
    """Persistence and retrieval for the dt_catalog hybrid search store."""

    async def upsert_many(self, items: list[CatalogItem], source: str) -> None:
        """Insert or update catalog rows in bulk, refreshing embeddings and search columns."""
        ...

    async def resolve(self, query: str, embedding: list[float], k: int) -> list[CatalogItem]:
        """Resolve a query to the top-k catalog items.

        Runs trigram, full-text, and vector retrieval in parallel and fuses the ranked
        lists with Reciprocal Rank Fusion to combine exact and semantic matches.
        """
        ...

    async def exact_match(self, query: str, kind: str | None = None) -> CatalogItem | None:
        """Return a unique exact name match to short-circuit the hybrid search when possible."""
        ...
```

```python
# src/app/jobs/catalog_sync.py
async def run() -> None:
    """Refresh the local catalog from Dynatrace.

    Ensures the schema first, then enumerates the configured entity kinds and metric
    descriptors through the throttled MCP client, embeds their names and descriptions, and
    upserts them with source 'sync'. Runs daily because this metadata changes slowly.
    """
    ...


def main() -> None:
    """Entrypoint for `python -m app.jobs.catalog_sync`."""
    ...
```

```python
# src/app/agent/tools/resolver.py
from dataclasses import dataclass


@dataclass
class Resolution:
    """The resolved identifier and label returned to the agent for a name query."""

    entity_id: str
    kind: str
    display_name: str


async def resolve_entity(query: str) -> list[Resolution]:
    """Resolve a human service or application name to Dynatrace entity ids.

    Tries an exact-match shortcut, then hybrid catalog search, then a live MCP lookup whose
    result is cached back into the catalog with source 'lazy'.
    """
    ...


async def resolve_metric(query: str) -> list[Resolution]:
    """Resolve a natural-language metric description to a Dynatrace metric key using the same strategy."""
    ...
```

## Resolver SQL (functional description)

The `resolve` SQL function produces three candidate lists (trigram similarity, full-text
rank, vector distance), each over-fetched to `RESOLVER_OVERFETCH`, then computes
`rrf = sum(1 / (RRF_K + rank_i))` per candidate across the lists and returns the top
`RESOLVER_TOP_K` by fused score.

## Local verification

```
uv run python -m app.db.schema check
uv run python -m app.jobs.catalog_sync
uv run adk web
```

Ask name-based questions ("is checkout healthy?") and confirm the agent resolves names
locally (no MCP call spent on resolution) and only then issues live queries. Verify a
never-before-seen name still resolves via the live fallback and is cached afterward.

## Exit criteria

- Catalog populated for services, applications, and metrics.
- Hybrid resolution returns correct ids for both exact and paraphrased queries.
- Live fallback resolves and caches misses.
