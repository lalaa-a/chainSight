# Implementation plan

> **Status:** Updated 30 Dec 2026 · **Owner:** WS4

How the four workstreams build ChainSight. Phases and milestones: [roadmap.md](roadmap.md). Tests: [testing-strategy.md](testing-strategy.md). Risks: [risk-register.md](risk-register.md). Effort sizes are a **planning estimate** for one person: S up to 2 days, M up to 1 week, L over 1 week (Proposed scale). The "Lead (team to assign)" cells are intentionally empty.

## 1. Workstreams

| WS | Name | Mission | Owned folders | Lead (team to assign) |
|---|---|---|---|---|
| WS1 | SDKs and context passing | Capture authority, claims and tool evidence in the team's own processes without breaking them | `sdk/python/` | |
| WS2 | Ingest and findings | Accept events safely, correlate them, compute verdicts and F1-F5 | `server/` | |
| WS3 | Dashboard | Explain one run on one page; fixtures first, then live | `web/` | |
| WS4 | Demo, testing and documentation | Make the system provable: scripted scenarios, tests, CI, docs, research | `demo/`, `deploy/`, `docs/`, `.github/`, `CONTRIBUTING.md` | |

## 2. Interfaces between workstreams

| Interface | Provider | Consumers | Canonical source |
|---|---|---|---|
| Event schema (`run.started`, `hop.sent`, `hop.received`, `credential.exchanged`, `step.started`, `step.finished`, `claim.reported`, `tool.report`) | WS2 | WS1, WS4 | [ingest-api.md](../api/ingest-api.md), [domain-model.md](../architecture/domain-model.md) |
| Context envelope and credential classification | WS1 | WS2, WS4 | [context-propagation.md](../architecture/context-propagation.md) |
| Read models (runs, run, hop, step, permissions, export) | WS2 | WS3 | [query-api.md](../api/query-api.md), `web/src/lib/api/types.ts` |
| Findings oracle S1-S7 | WS2 (rules), WS4 (fixtures and runner) | WS1, WS3, WS4 | [findings-rules §7](../architecture/findings-rules.md#7-scenario-catalogue-and-test-oracle) |
| Ingest keys (agent role, tool role) | WS2 | WS1, WS3, WS4 | [ADR-0006](../decisions/0006-role-scoped-ingest-keys.md) |
| Compose stack and CI | WS4 | all | `deploy/`, `.github/` |

## 3. Workstream plans

**State on 30 Dec 2026.** WS1: 01 to 11 done; 12 (SDK documentation) partly: the setup lines are in sdk-design and on the Setup page, the package README is a stub. WS2: done ([server/README.md](../../server/README.md)), except window-level F2/F3 findings. WS3: done, except live tests beyond S1 (WS3-10). WS4: 01 and 04 to 12 done ([demo/README.md](../../demo/README.md)); 02 and 03 (interviews, broken-run exercise) not recorded here; 13 to 15 not started. Milestones: [roadmap §8](roadmap.md#8-milestones).

Tasks reference sizes (S/M/L). "Depends on" lists task IDs or gates (M4 contract freeze, M5 walking skeleton).

### 3.1 WS1 - SDKs and context passing

Deliverables: `chainsight` package with `chainsight.agent` and `chainsight.tool` ([ADR-0014](../decisions/0014-one-python-package-two-sdk-surfaces.md)); A2A adapter; plain-HTTP helpers. Design: [sdk-design.md](../sdk/sdk-design.md). Provides: events to ingest, context envelope. Consumes: ingest API, keys.

| ID | Task | Depends on | Size | Acceptance |
|---|---|---|---|---|
| WS1-01 | Package skeleton, config (endpoint, key, project), version pin | - | S | `pip install -e sdk/python` works; import of both surfaces succeeds |
| WS1-02 | Envelope model, ID generation (trace, hop, step), 2 KB and 16-chain limits | WS1-01 | S | Unit tests for constraints in [context-propagation §2](../architecture/context-propagation.md#2-the-envelope); unknown major `v` treated as missing |
| WS1-03 | Exporter: bounded queue, batch (1 s or 200 events), gzip, retry with backoff, drop-oldest counter, fail-open | WS1-01 | M | Chaos test: ingest down or slow, host call latency and result unchanged; drop counter reported |
| WS1-04 | Emit `run.started` through exporter (walking skeleton) | WS1-03, M4 | S | Event visible in the database in compose |
| WS1-05 | Credential describer: HMAC fingerprint, scope parsing (`scope`, `scp`), kind classification | WS1-02 | M | Fingerprint stable and keyed; raw token never in any emitted event (canary) |
| WS1-06 | A2A adapter: put envelope in message metadata, emit `hop.sent` and `hop.received`, record server-assigned task ID | WS1-02, WS1-05 | L | Three-agent chain emits correct hop graph; missing context recorded as `missing` |
| WS1-07 | Token-exchange observation: `credential.exchanged` with requested and granted scopes | WS1-05 | M | S1 exchange (requested `orders:read orders:write`, granted `openid orders:read`) emitted |
| WS1-08 | Step wrapper: `step.started` / `step.finished`, `traceparent` and `baggage` on tool calls, attempts, idempotency key | WS1-02 | M | S4 shows two attempts on one step |
| WS1-09 | Claim reporting: `claim.reported` for run, hop and step; A2A task status updates | WS1-06 | M | All four `ClaimStatus` values emitted correctly |
| WS1-10 | Tool SDK: read context, `tool.report` received/decided/changed with version and digest, manifest publish | WS1-02, M4 | L | S2 commit v3 to v4 reported; denial reports `missing_scopes`; replayed idempotency flagged |
| WS1-11 | Benchmark harness for hot path | WS1-03, WS1-08 | M | Reproduces the method in [testing-strategy §6](testing-strategy.md#6-latency-benchmark-method) |
| WS1-12 | SDK documentation and two-line setup example | WS1-06, WS1-10 | S | Matches proposal setup flow; copy-paste works against compose |

### 3.2 WS2 - Ingest and findings

Deliverables: FastAPI API and worker in `server/`; Alembic migrations; rules engine. Design: [backend-design.md](../backend/backend-design.md), [database-schema.md](../backend/database-schema.md). Provides: ingest and query APIs, findings. Consumes: events from WS1.

| ID | Task | Depends on | Size | Acceptance |
|---|---|---|---|---|
| WS2-01 | Server skeleton, config, `/healthz`, `/readyz`, migrations setup | - | S | Starts in compose; migrations apply on empty DB |
| WS2-02 | Contract freeze: ingest schema + OpenAPI skeleton agreed with WS1, WS3 | - | M | M4 reached; drift check wired in CI |
| WS2-03 | Key auth: hash lookup, role, bound tool name | WS2-01 | M | Agent key posting `tool.report` returns 403; tool key bound to another tool rejected |
| WS2-04 | Validator (Pydantic, `extra=forbid`, size caps) and idempotent append on `event_id` | WS2-02 | M | Unknown field rejected; duplicate event deduplicated; counters exposed |
| WS2-05 | Projector: runs, hops, steps, claims, verifications, evidence (one transaction with append) | WS2-04 | L | S1-S7 event streams project to expected rows |
| WS2-06 | Walking-skeleton query: runs list reads the projected run | WS2-05 | S | Dashboard live mode lists the run from WS1-04 |
| WS2-07 | Job queue (`SKIP LOCKED`), settler per [domain-model §5](../architecture/domain-model.md#5-run-status) | WS2-05 | M | Run settles after window; late event re-opens it |
| WS2-08 | Verdict matrix and run-status rollup (pure functions) | WS2-07 | M | Exhaustive matrix test passes |
| WS2-09 | Rules F1 and F4 | WS2-08 | M | S1 and S6 oracle |
| WS2-10 | Rules F2 and F3 (run level) | WS2-08 | M | S3 and S7 oracle |
| WS2-11 | Rule F5 | WS2-08 | S | S4 and S5 oracle |
| WS2-12 | Query API: run, hop, step, findings, summary sentence | WS2-09 | L | Responses match `types.ts` and OpenAPI |
| WS2-13 | Permissions aggregation (agent window) and nightly job | WS2-10 | M | `granted`, `used`, `unused`, `suggested`, confidence per [findings-rules §5 F3](../architecture/findings-rules.md#f3--more-access-than-needed--excess_privilege) |
| WS2-14 | Admin: projects, keys, settings, local-account sessions ([ADR-0016](../decisions/0016-dashboard-auth-local-accounts.md)) | WS2-03 | M | Setup flow: create project, copy key |
| WS2-15 | Retention purger; export endpoint | WS2-12 | M | Data older than retention removed; export contains cited events |
| WS2-16 | Cross-project isolation tests | WS2-12 | S | Project A cannot read project B in any endpoint |

### 3.3 WS3 - Dashboard

Deliverables: Next.js app in `web/`: runs list, run chain, hop detail, verification, permissions report, setup, settings. Design: [ui-spec.md](../ui/ui-spec.md), [ui-backend-integration.md](../ui/ui-backend-integration.md). Provides: UI. Consumes: read models.

| ID | Task | Depends on | Size | Acceptance |
|---|---|---|---|---|
| WS3-01 | Typed fixtures of S1-S7 matching `types.ts` and the oracle | - | M | Fixtures equal findings-rules §7 (codes, severities, subjects, statuses) |
| WS3-02 | Runs list with status ordering and live strip | WS3-01 | M | Order per [domain-model §5](../architecture/domain-model.md#5-run-status) |
| WS3-03 | Run chain view with highlighted handoff and summary sentence | WS3-01 | L | S1 highlights hop B to C |
| WS3-04 | Hop detail: held vs requested scopes, decision, credential kind | WS3-01 | M | S1 shows exchange requested vs granted |
| WS3-05 | Verification panel: claim, tool outcome, record change side by side | WS3-01 | M | S1 reads "Claimed done, verified denied, record unchanged" |
| WS3-06 | Permissions report and evidence export UI | WS3-01 | M | S3 and S7 show granted, used, suggested |
| WS3-07 | Data layer with fixtures/live switch and BFF proxy | M4 | M | Env flag switches modes; no code change in screens |
| WS3-08 | Live mode: polling, provisional verdict marking, telemetry-gap banner | WS3-07, WS2-06 | M | Running run updates; verdicts marked provisional until settled |
| WS3-09 | Setup flow, settings, login | WS2-14 | M | Create project and copy key end to end |
| WS3-10 | Playwright tests per journey step (fixtures, then live) | WS3-05 | M | Per [testing-strategy §9](testing-strategy.md#9-ui-tests) |
| WS3-11 | Accessibility and empty/error states pass | WS3-08 | S | No blocking issues in a manual check list (Proposed) |

### 3.4 WS4 - Demo, testing and documentation

Deliverables: `demo/` (three scripted A2A agents, mock token service, mock orders tool with versioned records, scenario runner), `deploy/` compose, CI, docs, research. Provides: oracle runner, environments. Consumes: everything.

| ID | Task | Depends on | Size | Acceptance |
|---|---|---|---|---|
| WS4-01 | Docs baseline (product, architecture, plan) merged | - | L | M1 |
| WS4-02 | Primary research: recruitment, consent form, incident interviews | - | M | Sessions held; notes anonymised |
| WS4-03 | Primary research: broken three-agent-run exercise | WS4-02 | M | Metrics recorded per protocol |
| WS4-04 | CI skeleton: web lint/build, Python lint/unit placeholders | - | S | Required checks on `main` |
| WS4-05 | `deploy/` compose: Postgres, API, worker, dashboard | WS2-01 | M | `docker compose up` gives healthy stack |
| WS4-06 | Mock token service (exchange with configurable grants) | - | M | Can grant narrower scopes than requested (S1) |
| WS4-07 | Mock orders tool with versioned orders and Tool SDK | WS1-10 | M | `orders.get`, `orders.refund` bump version; denial leaves it unchanged |
| WS4-08 | Scripted deterministic agents A, B, C | WS1-06, WS4-06 | L | Same script yields same events every run |
| WS4-09 | Scenario runner and S1-S7 scripts | WS4-07, WS4-08 | L | Each scenario produces its oracle row |
| WS4-10 | Scenario oracle test in CI | WS4-09, WS2-11 | M | M7: exact equality on findings, verdicts, statuses |
| WS4-11 | Privacy canary and chaos tests | WS4-09 | M | Zero hits; runs unaffected with ingest down |
| WS4-12 | Latency benchmark run and report | WS1-11, WS4-09 | M | M9 |
| WS4-13 | Usability study: materials, pilot, sessions, analysis | WS4-09, WS3-08 | L | M10 |
| WS4-14 | Hosted demo and reset script | WS4-05, WS4-10 | M | Passes S1-S7 on the hosted instance |
| WS4-15 | Buyer validation conversations | WS4-14 | M | M11 |

## 4. Critical path

```mermaid
flowchart LR
    A["WS2-02 / M4<br/>contract freeze"] --> B["WS1-04 + WS2-06 + WS3-07<br/>walking skeleton M5"]
    B --> C["WS1-06 + WS1-10<br/>A2A adapter + Tool SDK"]
    B --> D["WS2-05<br/>projector"]
    C --> E["WS4-09<br/>S1-S7 scripts"]
    D --> F["WS2-08 to WS2-11<br/>verdicts and rules"]
    E --> G["WS4-10<br/>oracle green M7"]
    F --> G
    G --> H["WS3-08 live mode M8"]
    G --> I["WS4-13 usability M10"]
    G --> J["WS4-14 hosted demo M11"]
```

## 5. Integration points

| Point | When | What must be true | Gate |
|---|---|---|---|
| Contract freeze | M4 | Ingest schema, query API and `types.ts` agree; later changes need a PR to the contract doc reviewed by WS2 and affected consumers | WS1-04, WS3-07 start |
| Walking skeleton | M5 | `run.started` from SDK reaches the dashboard in compose | All Phase 2.2-2.6 tasks |
| Capture + ingest complete | M6 | Contract tests and canary pass | Scenario work |
| Scenario suite green | M7 | S1-S7 equal the oracle | Usability study, hosted demo |
| Live dashboard | M8 | Playwright journey green in live mode | Study materials |

## 6. Definition of Ready / Done

| Definition of Ready (task may start) | Definition of Done (task may close) |
|---|---|
| Acceptance criterion written and testable | Acceptance met; relevant tests pass in CI |
| Dependencies done or stubbed by fixtures | Docs updated; ADR added if architecture changed |
| Contract it touches is frozen or the change is agreed with the owner | Reviewed per [CONTRIBUTING.md](../../CONTRIBUTING.md); no secrets or real customer data |
| Size estimated; if L, split or justified | UI changes include screenshots; oracle rows untouched or updated in findings-rules first |

## 7. Environments

| Environment | Purpose | Contents | Notes |
|---|---|---|---|
| Local compose | Development and the self-host story | Postgres, API, worker, dashboard, demo agents, mock token service, mock orders tool | `deploy/`; see [deployment.md](../architecture/deployment.md) |
| Local web only | UI work on fixtures | `npm run dev` in `web/` | No backend needed |
| CI | Gate for merges | Postgres service, scenario suite, Playwright on fixtures | Stages in [testing-strategy §8](testing-strategy.md#8-ci-pipeline) |
| Hosted demo | Round 3 showcase | Synthetic data only, reset script, one project | Provider and limits to be verified when chosen (not assumed) |

## 8. Fixtures to live switch

The dashboard consumes read models through one data layer. In fixtures mode it returns the typed S1-S7 data; in live mode it calls the BFF, which proxies `/api/v1` to the API service. Screens do not change between modes; only the data source and the provenance of data do. Fixtures are regenerated from the oracle, and a test asserts live responses for S1-S7 equal the fixtures (after ID normalisation, Proposed). Details: [ui-backend-integration.md](../ui/ui-backend-integration.md), [ADR-0010](../decisions/0010-nextjs-dashboard-with-bff.md), [ADR-0011](../decisions/0011-contract-first-api-and-generated-types.md).

## 9. Weekly cadence

| Ritual | Frequency (Proposed) | Content |
|---|---|---|
| Demo | Weekly | Each workstream shows what runs; the walking skeleton is demoed until M5, then the scenario suite status |
| Contract review | Weekly, 30 min | Open contract changes, drift check results, owners decide |
| Risk review | Weekly, 10 min | Early warning signals from [risk-register.md](risk-register.md) |
| Planning | Weekly | Pull tasks that meet Definition of Ready; update milestone status |

## 10. Responsibility matrix

R = does the work, A = accountable, C = consulted, I = informed. Individual leads are assigned by the team.

| Area | WS1 | WS2 | WS3 | WS4 |
|---|---|---|---|---|
| Event schema and ingest API | C | A/R | I | C |
| Context envelope, SDKs | A/R | C | I | C |
| Rules, verdicts, findings oracle | C | A/R | C | R (scenarios) |
| Query API and read models | I | A/R | C | I |
| Dashboard and fixtures | I | C | A/R | C |
| Demo agents, mock tools, scenario runner | R | C | I | A/R |
| CI, compose, hosted demo | C | C | C | A/R |
| Testing strategy and benchmarks | R (harness) | R (unit, contract) | R (UI) | A |
| Research and usability study | I | I | C | A/R |
| Documentation | R (SDK docs) | R (backend, API) | R (UI docs) | A |
