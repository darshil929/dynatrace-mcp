# AI-Assisted Observability Assistant

### RAG-Based Conversational Agent Integrated with Dynatrace Managed via the Model Context Protocol

---

## 1. Problem Statement

Engineering and Site Reliability (SRE) teams operating production systems rely on Dynatrace Managed as their observability platform. While Dynatrace captures rich telemetry — problems, security vulnerabilities, logs, metrics, service-level objectives, monitored entities, and their relationships — extracting actionable insight from it during an incident remains slow and expertise-dependent.

Three recurring friction points characterize the current state:

1. **Knowledge is fragmented across two planes.** Operational *context* (what a service does, how to investigate it, what failed before) lives in static artifacts — runbooks, architecture documents, and postmortems — while *live state* (what is failing right now) lives in Dynatrace. An engineer must mentally stitch the two together under time pressure.

2. **Querying live observability data requires platform fluency.** Retrieving the right data from Dynatrace demands knowledge of entity selectors, API scopes, time-range discipline, and the platform's query semantics. This creates a dependency on a small group of experienced responders and slows down everyone else.

3. **Investigation is inherently multi-step and non-linear.** A single question such as *"Why is checkout slow?"* expands into a sequence of lookups — identify the entity, list its problems, inspect dependencies, pull metrics and logs, and cross-reference against past incidents. Performing this manually is repetitive and error-prone.

**The objective** is to deliver a conversational assistant that lets any engineer ask natural-language questions and receive grounded, multi-source answers that combine the organization's static operational knowledge with live data pulled directly from Dynatrace Managed — while remaining transparent about where each fact originated.

---

## 2. Goals and Non-Goals

### Goals

- Provide a natural-language chat interface usable by engineers of any experience level.
- Ground responses in two distinct sources: an internal knowledge base (static) and the live Dynatrace Managed environment (dynamic).
- Support multi-step, autonomous investigation where the assistant decides which sources to consult.
- Clearly attribute every answer to its source (knowledge base vs. live Dynatrace).
- Operate securely on Google Cloud using existing service-account-based authentication.

### Non-Goals

- The assistant does not store live telemetry in the knowledge base; live data is always queried fresh at request time.
- The assistant does not replace the Dynatrace UI for deep manual analysis; it accelerates first-line investigation.
- The assistant does not take remediation actions on infrastructure in its initial scope (read-only by design).

---

## 3. Solution Overview

The proposed solution is a **Retrieval-Augmented Generation (RAG) chatbot built as an autonomous agent**, powered by Google's Gemini model on Vertex AI and orchestrated by the **Agent Development Kit (ADK)**. The agent is equipped with two complementary tools:

- A **retrieval tool** that searches a managed knowledge base of static operational documents.
- An **MCP tool** that connects to the **Dynatrace Managed MCP server**, exposing live observability data as callable functions.

The defining design decision is the separation of the two knowledge planes. **RAG grounds the assistant in stable knowledge** — what services mean, how to investigate them, and what has failed before. **MCP grounds it in live facts** — current problems, metrics, and logs retrieved fresh from Dynatrace on every request. Live telemetry is never embedded into the vector store, because it would be stale the moment it was indexed.

---

## 4. Architectural Foundations

### 4.1 Model Context Protocol (MCP)

The Model Context Protocol is an open standard that gives AI systems a uniform way to retrieve external context and invoke external tools. Instead of writing bespoke integration code for each data source, an application connects to an MCP *server* that publishes a catalog of tools, each described by a name, a description, and an input schema.

In this architecture, the **Dynatrace Managed MCP server** is the relevant component. It is an open-source Node.js server maintained by Dynatrace that wraps the Dynatrace Managed v2 REST APIs and exposes them as MCP tools. Its capabilities include:

| Capability | Description |
|------------|-------------|
| Problems | List and retrieve detailed problem records from monitored services |
| Security | List and retrieve security problems and vulnerability details |
| Entities | Retrieve monitored entity information, including relationship mappings |
| SLO | List and retrieve Service Level Objectives, evaluations, and error budgets |
| Event Tracking | List and retrieve system events |
| Log Investigation | Search and filter logs with content- and time-based queries |
| Metrics Analysis | Query and analyze performance metrics via the v2 Metrics API |

The server is designed for self-hosted Dynatrace Managed deployments, authenticates using scoped API tokens, supports multiple environments, and can run either over stdio (local) or as an HTTP/SSE service (remote). In this design it runs in **HTTP mode** as an independently deployable service.

### 4.2 The Agent

An *agent* is an LLM-driven controller that does more than answer a single prompt — it reasons about a goal, decides which tools to call, interprets their results, and iterates until it can produce a complete answer. This pattern is essential here because observability investigation is multi-step and the required sequence of lookups cannot be predetermined.

The agent in this architecture is a reasoning agent backed by **Gemini 2.5** (a faster model variant for the iterative reasoning loop, with a higher-capability variant reserved for final synthesis). It is given a system instruction, conversation memory, and a set of tools. At each turn, Gemini emits zero or more tool calls; the orchestration layer dispatches them, returns the results, and the loop continues until the model produces a final text response.

Critically, the knowledge-base retrieval is itself exposed to the agent **as a tool**, alongside the Dynatrace tools. This lets the agent decide, per question, whether it needs static knowledge, live data, or both — rather than forcing a rigid upfront routing decision. A question like *"Why is checkout slow?"* may resolve into: look up what "checkout" maps to (knowledge base), list its current problems (Dynatrace), inspect its dependencies and metrics (Dynatrace), and cross-reference symptoms against past postmortems (knowledge base).

### 4.3 Agent Development Kit (ADK)

The Agent Development Kit is Google's open, code-first framework for building and deploying production-grade agents. It treats agent construction like software engineering — logic, tools, and orchestration are expressed directly in code, making them testable and version-controlled.

ADK provides the connective tissue between the model and the tools:

- **Agent abstractions** — `LlmAgent` for reasoning, with workflow agents available for deterministic pipelines if needed later.
- **Tool ecosystem** — including `VertexAiRagRetrieval` (a first-class tool for the managed knowledge base) and `McpToolset`, the built-in adapter that consumes any MCP server's tool catalog and exposes it to the model as native function calls. This adapter performs the MCP-to-Gemini translation automatically, removing the need for hand-written integration code.
- **Runtime and orchestration** — manages the call/response loop, session state, and multi-turn context.
- **Built-in observability** — OpenTelemetry instrumentation traces every agent operation, tool call, and model invocation out of the box.
- **Deployment flexibility** — agents can be deployed to Vertex AI Agent Engine (managed, serverless), Cloud Run, or GKE.

In short: ADK is the framework that hosts the agent, the agent is the reasoning controller, and MCP is the standardized channel through which the agent reaches live Dynatrace data.

---

## 5. Proposed Architecture

### 5.1 Component Topology

```
                          +---------------------------+
                          |           User            |
                          +-------------+-------------+
                                        | HTTPS
                                        v
                          +---------------------------+
                          |       Chat Frontend       |
                          |  Cloud Run (Gradio/Slack) |
                          +-------------+-------------+
                                        | gRPC / REST
                                        v
                  +-----------------------------------------------+
                  |                  ADK Agent                    |
                  |     Gemini 2.5 on Vertex AI Agent Engine      |
                  |   LlmAgent | session state | OpenTelemetry    |
                  +----------------+------------------+-----------+
                                   |                  |
                  function call    |                  |  function call
                                   v                  v
              +-----------------------+      +-------------------------+
              | VertexAiRagRetrieval  |      |       McpToolset        |
              |   (ADK built-in tool) |      |  (ADK MCP client)       |
              +-----------+-----------+      +------------+------------+
                          |                               |
                          v                               v
              +-----------------------+      +-------------------------+
              | Vertex AI RAG Engine  |      |  Dynatrace MCP Server   |
              |  embeddings/retrieval |      | Node.js, Cloud Run/HTTP |
              +-----------+-----------+      +------------+------------+
                          |                               |
                          v                               v
              +-----------------------+      +-------------------------+
              |      GCS Bucket       |      |   Dynatrace Managed     |
              | runbooks, postmortems |      |  self-hosted, v2 APIs   |
              +-----------------------+      +-------------------------+

   Supporting services:
   Secret Manager (Dynatrace token)  |  IAM service account  |  Cloud Trace (OpenTelemetry)
```

### 5.2 Request Lifecycle

1. **User query.** An engineer asks a question in the chat frontend — a lightweight Cloud Run application (Gradio for a standalone UI, or a Slack bot to embed the assistant where incidents are already discussed).

2. **Routing to the agent.** The frontend forwards the message to the ADK agent running on Vertex AI Agent Engine, which maintains session state across the conversation.

3. **Tool selection.** Gemini reasons about the question and selects which tools to invoke. ADK exposes both the RAG tool and the Dynatrace MCP tools as function declarations. The agent may invoke either path, or both, within a single turn.

4. **Knowledge path (static).** When operational context is needed, `VertexAiRagRetrieval` performs embedding-based search over the document corpus, with documents ingested from a GCS bucket. The Vertex AI RAG Engine handles chunking, embedding, retrieval, and reranking as a managed service.

5. **Live data path (dynamic).** When current state is needed, `McpToolset` calls the appropriate Dynatrace MCP tool. The MCP server — running as a separate Cloud Run service in HTTP mode — translates the call into a Dynatrace v2 API request against the self-hosted Managed cluster and returns the result.

6. **Iteration and synthesis.** The agent loops — interpreting tool results, issuing follow-up calls as needed — until it can compose a complete, grounded answer. The response explicitly distinguishes facts drawn from the knowledge base from those retrieved live from Dynatrace.

### 5.3 Why the Two Planes Are Separated

| Plane | Source | Tool | Freshness | Example content |
|-------|--------|------|-----------|-----------------|
| Static knowledge | GCS documents via RAG Engine | `VertexAiRagRetrieval` | Periodically re-indexed | Runbooks, architecture docs, postmortems, entity-name glossary |
| Live observability | Dynatrace Managed via MCP | `McpToolset` | Queried fresh every request | Current problems, metrics, logs, SLOs, entity state |

Embedding live telemetry into the vector store would produce stale, misleading answers. Keeping the planes separate ensures the assistant always reasons over current operational reality while drawing on stable institutional knowledge for interpretation and guidance.

---

## 6. Supporting Infrastructure and Operational Concerns

- **Secrets management.** The Dynatrace API token is stored in Secret Manager and injected into the MCP server container as an environment variable — never embedded in an image or config file committed to source control. The token is scoped read-only with the minimum required Dynatrace permissions.

- **Identity and access.** A Google Cloud IAM service account governs access to Vertex AI, Secret Manager, and the Cloud Run services, replacing fragile API keys with managed identity.

- **Rate limiting.** The Dynatrace MCP server enforces a configurable call limit (default ~20 calls per 20 seconds). Because an autonomous agent loop can issue many calls quickly, the system instruction guides the model toward narrow time ranges and specific entity selectors to stay within limits and avoid overloading the Dynatrace cluster.

- **Cost and context control.** Observability responses can be large. Tool outputs are summarized before re-entering the reasoning loop, and a faster Gemini variant is used for iterative steps with the higher-capability variant reserved for final synthesis.

- **Observability of the assistant itself.** ADK's built-in OpenTelemetry instrumentation exports traces to Cloud Trace, making every tool call and model invocation visible — essential for debugging agent behavior and controlling cost.

- **Source provenance.** The assistant is instructed to state clearly whether each fact came from the knowledge base or from live Dynatrace, serving as both a usability feature and a hallucination guardrail.

---

## 7. Expected Outcomes

- **Reduced mean time to insight** during incidents by collapsing multi-step manual investigation into a single conversational exchange.
- **Democratized access** to observability data, reducing dependence on a small number of platform experts.
- **Consistent, grounded answers** that combine live system state with validated institutional knowledge.
- **A foundation for future expansion** — additional MCP servers, multi-agent collaboration, or guarded remediation actions — without re-architecting the core.

---

## 8. Glossary

| Term | Definition |
|------|------------|
| MCP | Model Context Protocol — an open standard for exposing tools and context to AI systems |
| ADK | Agent Development Kit — Google's code-first framework for building and deploying agents |
| RAG | Retrieval-Augmented Generation — grounding model responses in retrieved documents |
| Agent | An LLM-driven controller that plans, calls tools, and iterates toward a goal |
| Vertex AI Agent Engine | Managed, serverless runtime for deploying and scaling agents |
| Vertex AI RAG Engine | Managed service for embedding, indexing, and retrieving documents |
| Entity selector | Dynatrace query syntax for precisely targeting monitored entities |
