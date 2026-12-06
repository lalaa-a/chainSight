# Architecture overview

> **Status:** Accepted for v1 (Round 2 prototype → Round 3 build) · **Notation:** C4 model (context → containers → components) with Mermaid; decisions as ADRs. More diagrams: [diagrams.md](diagrams.md). Vocabulary: [domain-model.md](domain-model.md).

## 1. What the architecture must do

ChainSight explains one multi-agent run on one page: **who acted, on whose behalf, with what authority, what the agent claimed, and what the tool confirms actually happened.**

It does that in four moves, and every component belongs to exactly one of them:

| Move | Question it answers | Where it happens |
|---|---|---|
| **Capture** | What crossed each handoff? | Agent SDK and Tool SDK, inside the team's own processes |
| **Correlate** | Which records belong to the same run, hop and step? | Context propagation ([context-propagation.md](context-propagation.md)) and the ingest projector |
| **Verify** | Does the tool's record agree with the agent's claim? | Verdicts ([domain-model §4](domain-model.md#4-step-verdict)) computed by the worker |
| **Explain** | What went wrong, where, and what should change? | Findings F1–F5 ([findings-rules.md](findings-rules.md)) and the dashboard |

### Architectural drivers

| Driver | Source | Consequence |
|---|---|---|
| An agent's "completed" is never verification on its own | Proposal §5, A2A #2472 | Claim, evidence and verification are separate records from separate writers ([ADR-0003](../decisions/0003-separate-claim-evidence-verification.md)) |
| Observe and verify only — never block | Scope | SDKs fail open; nothing in ChainSight sits in the request path's decision ([ADR-0002](../decisions/0002-observe-and-verify-only-fail-open.md)) |
| Metadata and hashes only; no prompts, payloads or raw tokens | Scope, risk register | Allow-listed event schema, keyed fingerprints, pseudonymous principals ([ADR-0013](../decisions/0013-metadata-only-privacy-model.md)) |
| Use the team's existing credentials; no new token system | Scope | ChainSight reads credentials passively in-process; it never issues or validates them |
| The A2A server, not the caller, creates the task ID | A2A spec [3] | Callers generate hop/step IDs; task IDs are attributes ([ADR-0004](../decisions/0004-context-propagation-a2a-metadata-and-w3c-headers.md)) |
| Plain Python + A2A SDK first; LangGraph later | Scope | Framework adapters sit on a framework-free core |
| Four-person team, free-tier hosting, synthetic data | Feasibility | Modular monolith, Postgres for everything, one `docker compose up` ([ADR-0007](../decisions/0007-modular-monolith-fastapi.md), [ADR-0008](../decisions/0008-postgres-store-and-job-queue.md)) |

### Quality goals (in priority order)

| # | Quality | Target for v1 | How it is checked |
|---|---|---|---|
| 1 | **Privacy** | No credential, prompt or payload leaves the agent's process | Ingest rejects unknown fields; canary-secret test scans the database after the demo suite |
| 2 | **Independence of evidence** | Only the tool can write the tool's record | Contract tests: an agent-role key posting only `tool.report` events gets `403` and nothing is stored; in a mixed batch the other events are accepted (`202`) and each `tool.report` is listed in `rejected` as `forbidden_event_type` ([ingest-api](../api/ingest-api.md)) |
| 3 | **Correct findings** | S1–S7 produce exactly the oracle in [findings-rules §7](findings-rules.md#7-scenario-catalogue-and-test-oracle) | Scenario tests in CI |
| 4 | **Low overhead, fail-open** | SDK hot path adds < 1 ms p95 per instrumented call; ChainSight outage never fails a run | Latency benchmark (a proposal success measure); chaos test with ingest down |
| 5 | **Explainability** | Every finding names its hop/step and cites source events | UI and API tests |
| 6 | **Time to diagnosis** | Faster and more accurate than raw logs | Round 2: usability exercise on the dashboard prototype with fixture data (raw logs and a tracing UI as baselines); Round 3: repeated on live data from the demo agents |

## 2. System context (C4 level 1)

```mermaid
flowchart LR
    dev([Developer<br/>builds and debugs agents])
    sec([Security / compliance reviewer<br/>later, same traces])
    subgraph team["Team's own systems (unchanged)"]
        agents["Agents A → B → C<br/>Python / A2A SDK<br/>+ ChainSight Agent SDK"]
        tool["Tool / resource server<br/>e.g. orders database API<br/>+ ChainSight Tool SDK"]
        idp["Identity provider<br/>OAuth / token exchange<br/>(existing credentials)"]
    end
    cs["<b>ChainSight</b><br/>ingest · verify · explain<br/>hosted or self-hosted"]
    user([End user<br/>asks agent A])

    user -- "request" --> agents
    agents -- "A2A calls with ChainSight context" --> agents
    agents -- "tool calls with traceparent + baggage" --> tool
    agents -. "token exchange (observed, never proxied)" .-> idp
    agents -- "metadata + fingerprints (HTTPS, agent key)" --> cs
    tool -- "independent tool reports (HTTPS, tool key)" --> cs
    dev -- "investigates runs" --> cs
    sec -. "permissions report, evidence export" .-> cs
```

ChainSight never sits between agents, tools and the identity provider. It receives copies of metadata, after the fact, from both sides of each call.

## 3. Containers (C4 level 2)

```mermaid
flowchart TB
    subgraph customer["Customer runtime"]
        asdk["Agent SDK<br/><i>Python package chainsight.agent</i><br/>context, credential fingerprints, claims"]
        tsdk["Tool SDK<br/><i>Python package chainsight.tool</i><br/>received / decided / changed"]
    end
    subgraph cs["ChainSight"]
        web["Dashboard<br/><i>Next.js 16, React 19</i><br/>pages + BFF proxy"]
        api["API service<br/><i>FastAPI</i><br/>/v1 ingest · /api/v1 query + admin"]
        worker["Worker<br/><i>Python, same codebase</i><br/>settle runs · findings · aggregates · retention"]
        db[("PostgreSQL 16<br/>raw events · projections<br/>findings · jobs")]
    end
    browser([Developer's browser])

    asdk -- "POST /v1/events (batched, gzip)<br/>Bearer csk_agent_…" --> api
    tsdk -- "POST /v1/events, PUT /v1/tools/{tool}/manifest<br/>Bearer csk_tool_…" --> api
    browser -- "HTTPS, session cookie" --> web
    web -- "server-side fetch /api/v1/… (BFF)" --> api
    api -- "append + project (one transaction)" --> db
    api -- "enqueue settle job" --> db
    worker -- "claim jobs (SKIP LOCKED), write findings" --> db
```

| Container | Technology | Responsibility | Scales by |
|---|---|---|---|
| **Agent SDK** | Python ≥ 3.11, `httpx`, optional `a2a-sdk` adapter | Create/propagate context; describe credentials (fingerprint, scopes, kind); record hops, exchanges, step attempts, claims; export asynchronously | Runs in-process; bounded queue |
| **Tool SDK** | Same package, `chainsight.tool` | Read context; report what the tool **received, decided and changed** with evidence (version, digest); publish the tool manifest | In-process |
| **API service** | FastAPI, Pydantic v2, SQLAlchemy 2 (async) | Ingest: authenticate key → check role → validate → dedupe → append raw event → update projections → enqueue. Query/admin: dashboard reads, keys, projects, export | Stateless replicas |
| **Worker** | Python process from the same image | Settle runs, compute verdicts and findings, aggregate permission usage, purge expired data | Replicas share the job table safely |
| **PostgreSQL** | 16+ | System of record and job queue | Vertical first; partition `raw_events` by time later |
| **Dashboard** | Next.js App Router, TypeScript, Tailwind CSS | Runs list, run chain, hop detail, verification, permissions report, setup, settings; a thin BFF so the browser talks to one origin | Stateless |

Self-hosting: the same four server-side containers run from one Docker Compose file ([deployment.md](deployment.md)).

## 4. Components of the API service and worker (C4 level 3)

```mermaid
flowchart LR
    subgraph api["API service"]
        keyauth["Key auth<br/>hash lookup, role, bound tool"]
        validate["Validator<br/>Pydantic, extra=forbid, size caps"]
        ingest["Ingest handler<br/>dedupe on event_id"]
        project["Projector<br/>runs · hops · steps · claims ·<br/>verifications · evidence"]
        query["Query handlers<br/>runs · run · hop · step ·<br/>permissions · export"]
        admin["Admin handlers<br/>projects · keys · settings · auth"]
        session["Session auth<br/>cookie → user → project role"]
    end
    subgraph worker["Worker"]
        jobs["Job runner<br/>SKIP LOCKED"]
        settle["Settler<br/>open → settled"]
        verdict["Verdict + status rollup"]
        rules["Rules engine F1–F5<br/>ruleset 1.0.0"]
        agg["Permission usage aggregator"]
        purge["Retention purger"]
    end
    db[("PostgreSQL")]

    keyauth --> validate --> ingest --> project --> db
    session --> query --> db
    session --> admin --> db
    jobs --> settle --> verdict --> rules --> db
    jobs --> agg --> db
    jobs --> purge --> db
```

Module boundaries inside one codebase ([ADR-0007](../decisions/0007-modular-monolith-fastapi.md)): `ingest`, `projections`, `verdicts`, `findings`, `query`, `admin`, `auth`, `jobs`, `db`. The `findings` package is pure (no I/O): it takes a run graph and returns findings, which is what makes the oracle tests cheap and exact.

## 5. Runtime view in one paragraph

The root agent's SDK starts a trace and emits `run.started`. Before each A2A call, the caller's SDK names the hop, puts the envelope in the message metadata, describes the outbound credential and emits `hop.sent`; the callee's SDK reads the envelope, records the server-assigned task ID and the inbound credential in `hop.received`. When an agent calls a tool, its SDK emits `step.started` and sends `traceparent`/`baggage`; the Tool SDK reports, under its own key, what it received, decided and changed (`tool.report`). Agents report claims as `claim.reported`, including A2A task status updates. All SDK events are batched off the hot path to `POST /v1/events`, appended as raw events and projected into runs/hops/steps. When the run goes quiet, the worker settles it, computes verdicts and findings, and the dashboard shows the explained run. Sequence diagrams: [diagrams.md §4–§8](diagrams.md).

## 6. Cross-cutting concerns

| Concern | Approach |
|---|---|
| **Correlation & ordering** | W3C-shaped IDs generated by callers; causal order from parent links + per-emitter `seq`; wall clock only for display ([ADR-0015](../decisions/0015-causal-ordering-and-run-settlement.md)) |
| **Privacy** | Allow-listed schema, no free-text fields except bounded labels; keyed fingerprints; pseudonymous principal; per-project retention (default 14 days hosted) ([security-privacy.md](security-privacy.md)) |
| **Trust boundaries** | Agent keys and tool keys are different roles; tool keys are bound to one tool name ([ADR-0006](../decisions/0006-role-scoped-ingest-keys.md)) |
| **Failure handling** | SDK: bounded queue, background flush (1 s or 200 events), retry with backoff, drop-oldest with a counter that is reported to ingest and shown as a telemetry gap. API: idempotent ingest; at-least-once delivery is safe |
| **Multi-tenancy** | Every table carries `project_id`; every query is scoped by it in one repository layer; cross-project access tests in CI |
| **Versioning** | Event `schema_version` (ingest accepts current and previous), `ruleset_version` on findings, `/v1` and `/api/v1` URL prefixes |
| **ChainSight's own observability** | Structured JSON logs, `/healthz` and `/readyz`, ingest counters (accepted, rejected by reason, deduplicated), job lag |
| **Configuration** | 12-factor environment variables; per-project settings (retention, settle window, sensitive scopes) in the database |

## 7. Technology stack

| Layer | Choice | Why |
|---|---|---|
| SDKs | Python, `httpx`, optional `a2a-sdk` adapter | Matches target users (plain Python + A2A SDK) and the demo |
| API + worker | Python, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic | Proposal stack; one language for SDK, server and rules; OpenAPI for free |
| Database | PostgreSQL 16 | Proposal stack; JSONB for raw events, arrays for scopes, `SKIP LOCKED` for jobs |
| Dashboard | Next.js 16 (App Router), React 19, TypeScript, Tailwind CSS 4 | Proposal stack; server rendering + BFF keeps tokens out of the browser |
| Packaging | Docker Compose; GitHub Actions CI | Self-host option from day one |
| Tests | pytest (unit, contract, scenario oracle), Playwright (UI), latency benchmark | Maps to the proposal's success measures ([testing-strategy.md](../plan/testing-strategy.md)) |

Versions are pinned in lockfiles when each component is created; the dashboard prototype already pins Next.js 16.5.0 and React 19.3.1.

## 8. Repository layout

```
chainSight/
├── docs/            product, architecture, decisions (ADRs), plan, backend, api, sdk, ui
├── web/             Next.js dashboard (prototype in mock mode on typed fixtures today)
├── server/          FastAPI API + worker (Round 3)
├── sdk/python/      chainsight package: agent + tool surfaces (Round 3)
├── demo/            three A2A agents, mock token service, mock orders tool, scenarios S1–S7
└── deploy/          docker-compose.yml, env examples
```

Flat monorepo so each workstream owns one top-level folder ([ADR-0012](../decisions/0012-flat-monorepo-layout.md)).

## 9. Decisions

| ADR | Decision |
|---|---|
| [0001](../decisions/0001-record-architecture-decisions.md) | Record architecture decisions as ADRs (MADR format) |
| [0002](../decisions/0002-observe-and-verify-only-fail-open.md) | Observe and verify only; SDKs fail open |
| [0003](../decisions/0003-separate-claim-evidence-verification.md) | Claim, evidence and verification are separate records; no verification ⇒ `unverified` |
| [0004](../decisions/0004-context-propagation-a2a-metadata-and-w3c-headers.md) | Context in an A2A extension (message metadata) and W3C `traceparent`/`baggage`; caller-generated IDs |
| [0005](../decisions/0005-credential-fingerprints-keyed-hmac.md) | Credentials described by keyed HMAC fingerprints and parsed scopes; never sent |
| [0006](../decisions/0006-role-scoped-ingest-keys.md) | Role-scoped ingest keys: agent keys cannot write tool records |
| [0007](../decisions/0007-modular-monolith-fastapi.md) | Modular monolith: one FastAPI codebase, API and worker processes |
| [0008](../decisions/0008-postgres-store-and-job-queue.md) | PostgreSQL as event store, read model and job queue; no broker in v1 |
| [0009](../decisions/0009-deterministic-versioned-rules-engine.md) | Deterministic, versioned rules engine at settlement; no ML |
| [0010](../decisions/0010-nextjs-dashboard-with-bff.md) | Next.js dashboard with a BFF proxy; polling for live runs |
| [0011](../decisions/0011-contract-first-api-and-generated-types.md) | Contract-first API: snake_case JSON, OpenAPI → generated TS types; the dashboard runs in mock mode on typed fixtures until the API exists |
| [0012](../decisions/0012-flat-monorepo-layout.md) | Flat monorepo layout |
| [0013](../decisions/0013-metadata-only-privacy-model.md) | Metadata-only privacy model with retention |
| [0014](../decisions/0014-one-python-package-two-sdk-surfaces.md) | One Python package with agent and tool surfaces |
| [0015](../decisions/0015-causal-ordering-and-run-settlement.md) | Causal ordering and run settlement windows |
| [0016](../decisions/0016-dashboard-auth-local-accounts.md) | Dashboard auth: local accounts and session cookies; SSO out of scope |

## 10. Known limits and how the design leaves room

| Limit in v1 | Path later |
|---|---|
| Tool records are trusted because of the key, not signed | Signed tool receipts (Ed25519 per tool key) — compatible with the same event |
| Python only; A2A + plain HTTP adapters | LangGraph adapter next (proposal), then CrewAI; TypeScript SDK |
| Polling for live runs | Server-sent events from the API |
| Application-level tenant scoping | Postgres row-level security as defence in depth |
| No heuristic linking of orphan calls | Optional linking with a visible "inferred" label |
| Single region, small scale | Partition `raw_events` by month; read replicas |
