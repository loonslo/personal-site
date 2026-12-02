---
status_note: 22 engineering lessons and the local FinOps capstone prototype passed offline checks; no public live deployment
updated: 2026-12-02
flow: Host budget & SSE cancel | Tool loop & approval lock | Hybrid RAG ACL & versioning | LangGraph multi-agent | MCP auth & layered evals | OTel tracing & defense
---

![Three-way division pipeline between deterministic code rules, LLM semantic extraction, and human review](/shots/feedback-pipeline-division.svg)
*Diagram from the curriculum: deterministic code handles PII masking and garbage filtering before a prompt reaches the model, then validates enums and routes uncertain cases to human review.*

## Why I built it

Many AI development guides stop once a chat completion works once. When a workflow enters internal finance or expense operations (FinOps), failures happen around the model rather than inside it: users click "Stop" while the backend keeps streaming and billing tokens; exact policy codes miss under vector search while deprecated rules stay in the index; concurrent approvers trigger duplicate payouts; and test suites fluctuate or burn API quota because every run hits a live model.

What started as standalone notes was restructured into a 22-lesson self-contained engineering curriculum and runnable prototype built around one consistent expense and travel-approval domain, turning production controls into offline-testable Python modules.

## Design

- **22 self-contained modules on one domain**: `course/` covers 21 modules (`1.1–7.3` from host guardrails, async event-loop blocking, and SSE cancellation propagation through MCP OAuth scopes, prompt caching, and OpenTelemetry tracing), paired with `chapters/invoice-batch/`.
- **Deterministic host guardrails**: Model calls go through an `LMClient` wrapper with SHA-256 disk caching, a `Decimal` cost ledger, and hard task budget circuit breakers, alongside `ScriptedLM` fixtures so fault-injection tests run without live API keys.
- **Explicit data and payout boundaries**: Retrieval applies department ACL filtering and `is_active` soft-deletion versioning before BM25 + dense vector RRF fusion; high-risk payouts use LangGraph `interrupt()` to freeze a SHA-256 `ImmutableProposal`, `SELECT ... FOR UPDATE` row locks, and idempotency keys.
- **System prototype (`capstone/`)**: Connects FastAPI streaming endpoints, OIDC/RBAC authorization, background job resumption, and CI eval gates into a single local reference layout.

## My role

Defined the failure modes and `Task Spec` contracts across the FinOps domain, authored the 22 lesson modules, runnable reference implementations, deterministic test suites, and technical diagrams, and mirrored the full Chinese curriculum in the site's [Production AI Application Engineering series](/writing/series/ai-app-engineering/).

## How it was checked

- **Repository links & offline suite** (`2026-11-24`, upstream repo local environment): 71 deterministic offline unit and integration tests passed; 493 internal Markdown links verified with 0 broken links.
- **22-lesson regression run** (`2026-11-19`, upstream repo local environment): 66/66 chapter checks passed in ~3.49s.
- **Scope and unverified boundary**: All checks ran offline against deterministic test fixtures (`ScriptedLM`, local/in-memory stores, simulated client disconnects). High-concurrency load tests against live multi-tenant infrastructure, external OIDC IdP integration, and public deployment have not been carried out; `capstone/` is a local production-oriented prototype, not a live hosted service.

## Current state

- **Available in repo**: 22 self-contained modules (`1.1–7.3`), offline tests, architecture diagrams, and `capstone/` system skeleton; all 22 series articles and architecture notes are synced on this site.
- **Open work**: Live model gateway A/B eval baselines and clean-host container deployment verification.

## Read more

Browse the full curriculum index in [Production AI Application Engineering](/writing/series/ai-app-engineering/) (Chinese) or read the standalone breakdown on separating rules, models, and human review in [which steps belong to the model](/writing/task-decomposition-rules-vs-llm/) (Chinese).
