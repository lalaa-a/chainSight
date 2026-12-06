# Scope and requirements

> **Status:** Draft for Round 2 · **Owner:** WS4 (demo, testing and documentation) · Scope source: proposal section 6. Canonical names: [domain-model](../architecture/domain-model.md). Rationale: [vision.md](vision.md).

## 1. First version: WILL and WILL NOT

| First version WILL include | First version will NOT include |
|---|---|
| Three agents (A→B→C) and a mock orders tool | Blocking or enforcing permissions (observe and verify only) |
| Agent and tool SDKs for plain Python + A2A SDK | A new permission or token system |
| Ingest API, project keys, Postgres and Docker | Multiple frameworks (LangGraph would follow) |
| The five rule-based findings (F1–F5) | Machine-learning detection |
| Dashboard: runs list, run chain, hop detail, verification, permissions report | Storing prompts, payloads, raw tokens or real customer data |
| Three runs: handoff denial, authorized call, token passthrough (S1–S3; S4–S7 complete finding coverage) | Billing, single sign-on or large-scale deployment |

Priorities: all FRs below are **Must** for v1 unless marked **Should**.

## 2. Functional requirements

API endpoint paths are defined in [ingest-api](../api/ingest-api.md) and [query-api](../api/query-api.md); the traceability table (section 7) names endpoints by handler.

### 2.1 SDK capture (WS1)

| ID | Requirement | Acceptance criteria | Canonical |
|---|---|---|---|
| FR-01 | The Agent SDK starts a run at the root agent and emits `run.started` with `trace_id` and `principal_ref`. | A run appears with `root_agent`, `principal_ref` and `started_at`; no subject, name or email is sent. | [domain-model §1, §2](../architecture/domain-model.md#1-identifiers) |
| FR-02 | The Agent SDK wraps each A2A handoff, emitting `hop.sent` (caller) and `hop.received` (callee). | Each hop has `hop_id`, `from_agent`, `to_agent`, `chain[]`, A2A `task_id` attribute; hops are keyed by caller-generated `hop_id`. | [context-propagation §3](../architecture/context-propagation.md#3-carrying-it-over-a2a) |
| FR-03 | The Agent SDK describes every credential it attaches or receives: `fp`, `kind`, `scopes`, `aud`, `act_chain`, `expires_at`, `salt_epoch`. | Fingerprints are keyed HMAC computed in-process; a canary secret never appears in any event. | [context-propagation §6](../architecture/context-propagation.md#6-describing-a-credential) |
| FR-04 | The Agent SDK records token exchanges (`credential.exchanged`) with requested versus granted scopes. | S1 shows requested `orders:read orders:write`, granted `openid orders:read`. | [context-propagation §7](../architecture/context-propagation.md#7-classifying-the-credential-on-an-outbound-call) |
| FR-05 | The Agent SDK records tool-call steps per attempt (`step.started`, `step.finished` with `response`/`timeout`/`error`) and agent claims (`claim.reported`) with `ClaimStatus` and `claimed_effects[]`. | A2A `TaskStatusUpdateEvent`s become `hop` claims; retries share one `step_id`. | [domain-model §2](../architecture/domain-model.md#2-entities) |
| FR-06 | The Tool SDK reports, per invocation, what the tool received, decided and changed (`tool.report`): `decision`, `required_scopes`, `missing_scopes`, `outcome`, `effect`, `version_before/after`, `digest_after`, `idempotency.replayed`. | S1 refund shows `denied`, `missing_scope: orders:write`, `v7 → v7`. | [domain-model §2](../architecture/domain-model.md#2-entities) |
| FR-07 | The Tool SDK publishes a tool manifest (operations, `required_scopes`, `effect`). | Manifest accepted via the manifest endpoint; F1 falls back to it when a report lacks required scopes. | [findings-rules §4](../architecture/findings-rules.md#4-shared-definitions) |
| FR-08 | Setup takes two lines per component. | Agents: `cs.init(...)`, `cs.instrument_a2a()`; tool: `cst.init(...)` plus middleware. | [diagrams §12](../architecture/diagrams.md#12-setup-flow) |

### 2.2 Context propagation (WS1)

| ID | Requirement | Acceptance criteria | Canonical |
|---|---|---|---|
| FR-09 | One envelope (`v`, `trace_id`, `hop_id`, `chain`, `principal_ref`, optional `principal_alias`) travels in A2A message metadata under the ChainSight extension URI. | Envelope ≤ 2 KB; `chain` ≤ 16 names; unknown fields ignored; other major `v` treated as `missing`. | [context-propagation §2–3](../architecture/context-propagation.md#2-the-envelope) |
| FR-10 | Agent → tool calls carry W3C `traceparent` and `baggage`. | `cs.attempt` starts at 1 and stays on one `step_id` across retries. | [context-propagation §4](../architecture/context-propagation.md#4-carrying-it-over-plain-http-agent--tool-or-non-a2a-agents) |
| FR-11 | Missing context is visible, never guessed. | Callee without context starts an orphan run (`context: missing`); hop without `hop.received` shows chain broken; tool record without context is counted as unlinked; no heuristic linking. | [context-propagation §5](../architecture/context-propagation.md#5-when-context-is-missing) |
| FR-12 | Credential `kind` is classified by the caller SDK and re-checked server-side (`forwarded`, `exchanged`, `own`, `shared`, `unknown`). | S3 hop B→C is `forwarded`; S7 agents are `shared`. | [domain-model §6](../architecture/domain-model.md#6-authority-model) |

### 2.3 Ingest and keys (WS2)

| ID | Requirement | Acceptance criteria | Canonical |
|---|---|---|---|
| FR-13 | Batched, idempotent event ingest. | Re-sent `event_id` is deduplicated; at-least-once delivery is safe. | [overview §3, §6](../architecture/overview.md#3-containers-c4-level-2) |
| FR-14 | Role-scoped project keys: `agent` and `tool`; tool keys bound to one tool name; shown once, stored hashed. | Agent key posting `tool.report` gets `403`; revoked key is rejected. | [domain-model §1, §7](../architecture/domain-model.md#7-invariants) |
| FR-15 | Metadata only: unknown fields rejected, not dropped. | Canary-secret test finds nothing in the database after the demo suite. | [domain-model §7](../architecture/domain-model.md#7-invariants) |
| FR-16 | Dropped SDK events are reported and surfaced as a telemetry gap. | A run with dropped events labels `unverified` verdicts "possible telemetry gap". | [domain-model §7](../architecture/domain-model.md#7-invariants) |
| FR-17 | Per-project retention and settle settings (`retention_days`, `settle_after_s`, sensitive scopes). | Expired data is purged; settings change takes effect at next settlement. | [domain-model §2, §5](../architecture/domain-model.md#5-run-status) |

### 2.4 Verdicts and findings (WS2)

| ID | Requirement | Acceptance criteria | Canonical |
|---|---|---|---|
| FR-18 | Run settlement. | Run settles when its root claim is terminal and quiet for `settle_after_s` (default 10 s), or 120 s idle, or 15 min after start; a late event re-opens it and findings are recomputed. | [domain-model §5](../architecture/domain-model.md#5-run-status) |
| FR-19 | Step verdicts from the claim-versus-tool table. | Output equals the table including claimed-effect mismatch rule; no tool record never yields `verified`. | [domain-model §4](../architecture/domain-model.md#4-step-verdict) |
| FR-20 | Run status rollup and default ordering. | `running`/`failed`/`unverified`/`flagged`/`verified` evaluated in order; list order failed, unverified, flagged, running, verified. | [domain-model §5](../architecture/domain-model.md#5-run-status) |
| FR-21 | Rules F1–F5 emit the eight finding codes with severity, title, explanation, suggested fix and at least one `evidence_event_id`. | Stored findings, verdicts and statuses equal the S1–S7 oracle exactly; recompute gives identical `finding_id`s. | [findings-rules §5, §7](../architecture/findings-rules.md#5-the-rules) |
| FR-22 | Permission usage aggregation per agent, scope and day (`granted`, `used`, `requested_only`, `unused`, `suggested`, `runs_observed`, `confidence`). | `confidence` is `low` under 5 runs; suggestion is never applied automatically. | [findings-rules F3](../architecture/findings-rules.md#5-the-rules) |

### 2.5 Dashboard (WS3)

| ID | Screen | Requirement | Acceptance criteria | Canonical |
|---|---|---|---|---|
| FR-23 | Runs list | Recent runs with failed, unverified and flagged first; live runs pinned in a strip. | Default order per FR-20; each row shows status, root agent, `principal_alias`, top finding; filter by status. | [domain-model §5](../architecture/domain-model.md#5-run-status) |
| FR-24 | Run chain | A→B→C as a chain with the handoff where `authority_changed` highlighted; one-sentence summary from the top two findings. | Narrowing alone is not painted red; orphan runs and chain-broken hops are marked; claim roll-up shown per hop. | [findings-rules §6](../architecture/findings-rules.md#6-ordering-and-presentation), [domain-model §4](../architecture/domain-model.md#4-step-verdict) |
| FR-25 | Hop detail | Scopes `held`, `requested`, `delegated`, `removed`, `added`; decision and reason; credential `kind` (own, exchanged, forwarded, shared, unknown); recorded exchange. | S1 hop B→C shows `orders:write` removed and the exchange request/grant. | [domain-model §6](../architecture/domain-model.md#6-authority-model) |
| FR-26 | Verification | Claim, tool outcome and record change side by side per step; provisional marker before settlement; "retry de-duplicated by the tool" note. | S1 refund reads "Claimed done · Verified denied · Record unchanged". | [domain-model §4](../architecture/domain-model.md#4-step-verdict) |
| FR-27 | Findings | Every finding names its hop or step and links to its source events. | Click-through from finding to subject; evidence event IDs listed. | [findings-rules §3](../architecture/findings-rules.md#3-finding-shape) |
| FR-28 | Permissions report | Per agent: granted versus used scopes and a suggested narrower set over a window (default 30 days). | Columns per FR-22; low-confidence badge. | [findings-rules F3](../architecture/findings-rules.md#5-the-rules) |
| FR-29 | Export | Export a run as evidence for a reviewer. | Export contains run, hops, steps, claims, verifications, findings, `ruleset_version`; no credential or payload. Format: Proposed JSON (see section 6). | [overview §3](../architecture/overview.md#3-containers-c4-level-2) |
| FR-30 | Setup flow | Create a project, copy agent and tool keys, add SDK lines, see first events. | Setup page lists agents, tool, context health (calls without context, unlinked tool records); troubleshooting after 60 s with no events. | [diagrams §12](../architecture/diagrams.md#12-setup-flow) |
| FR-31 | Settings and keys | Create and revoke keys; set retention, settle window, sensitive scopes. | Key secret shown once; role and bound tool name visible. | [domain-model §2](../architecture/domain-model.md#2-entities) |
| FR-32 | Live updates | Running runs refresh by polling. | Tab-visible runs refresh about every 3 s until settled. | [diagrams §5](../architecture/diagrams.md#5-dashboard-read-path) |
| FR-33 | Dashboard access | Sign in with a local account; every query is project-scoped. | Cross-project access test fails closed. | [overview §6](../architecture/overview.md#6-cross-cutting-concerns) |

## 3. Non-functional requirements

From [overview, quality goals](../architecture/overview.md#quality-goals-in-priority-order), in priority order.

| ID | Quality | Requirement | Check |
|---|---|---|---|
| NFR-01 | Privacy | No credential, prompt or payload leaves the agent's process; only metadata, keyed fingerprints and a pseudonymous principal. | Ingest rejects unknown fields; canary-secret database scan |
| NFR-02 | Independence of evidence | Only the tool can write the tool's record. | Contract test: agent key posting `tool.report` gets `403` |
| NFR-03 | Correct findings | S1–S7 produce exactly the oracle. | Scenario tests in CI |
| NFR-04 | Overhead | SDK hot path adds < 1 ms p95 per instrumented call. | Latency benchmark |
| NFR-05 | Fail-open | A ChainSight outage never fails a run; bounded queue, background flush, drop-oldest with reported counter. | Chaos test with ingest down |
| NFR-06 | Explainability | Every finding names its hop or step and cites source events. | UI and API tests |
| NFR-07 | Time to diagnosis | Faster and more accurate than raw logs. | Usability exercise (raw logs and an observability trace as baselines) |
| NFR-08 | Tenancy | Every table carries `project_id`; every query is scoped by it. | Cross-project tests in CI |
| NFR-09 | Self-hostable | One `docker compose up` runs API, worker, database and dashboard. | Deployment smoke test ([deployment](../architecture/deployment.md)) |

Testing detail: [testing-strategy](../plan/testing-strategy.md). Security: [security-privacy](../architecture/security-privacy.md).

## 4. Round 2 versus Round 3

| Round 2 (documentation and design) | Round 3 (build and validate) |
|---|---|
| Architecture docs and ADRs | Working Agent and Tool SDKs |
| Clickable UI prototype on fixture data for S1–S7 | Ingest API and worker |
| Planned primary research: incident interviews and broken-run exercise ([user-journeys §6](user-journeys.md#6-planned-round-2-research)) | Live dashboard on real data |
| Requirements, journeys, glossary | Demo (three A2A agents, mock token service, mock orders tool) |
| | Usability study and latency benchmark |
| | Hosted demo; validate who would pay |

Schedule: [roadmap](../plan/roadmap.md), [implementation-plan](../plan/implementation-plan.md).

## 5. Assumptions, constraints, dependencies

| Type | Item |
|---|---|
| Assumption | Target teams use plain Python or the A2A SDK, and can add two lines of SDK code per component. |
| Assumption | Tools can be instrumented so the tool, not the agent, reports its own record. |
| Assumption | Developers can recruit or find participants for the planned research (not yet done). |
| Constraint | Four-person team; free-tier hosting; synthetic data only; no paid partners, special hardware or private datasets. |
| Constraint | Observe and verify only; use the team's existing credentials. |
| Dependency | `a2a-sdk` interceptor API (changed between releases; pin the version). |
| Dependency | Stack: Python/FastAPI, PostgreSQL, React/Next.js ([overview §7](../architecture/overview.md#7-technology-stack)). |

## 6. Out of scope but designed for

| Item | How the design leaves room |
|---|---|
| LangGraph adapter (then CrewAI, TypeScript SDK) | Adapters sit on a framework-free core |
| Signed tool receipts | Ed25519 per tool key, same event |
| Server-sent events | Replace polling later |
| Postgres row-level security | Defence in depth over application scoping |
| Optional inferred orphan linking | Would carry a visible "inferred" label |

See [overview §10](../architecture/overview.md#10-known-limits-and-how-the-design-leaves-room).

**Proposed:** export is a downloadable JSON document of the run (format settled in [query-api](../api/query-api.md)); a printable view may follow.

## 7. Traceability

Journey steps are from proposal section 7. Endpoint names are query handlers from [overview §4](../architecture/overview.md#4-components-of-the-api-service-and-worker-c4-level-3); exact paths are in [query-api](../api/query-api.md) and [ingest-api](../api/ingest-api.md). Fully known paths: `GET /api/v1/projects/{slug}/runs`, `GET …/runs/{trace_id}`, `GET …/hops/{hop_id}`, `POST /v1/events`, `PUT /v1/tools/{tool}/manifest`, `GET /v1/sdk/config`.

| Journey step | FRs | Screen | API endpoint |
|---|---|---|---|
| Setup: create project, copy key, add SDK lines | FR-08, FR-14, FR-30, FR-31 | Setup flow, settings/keys | Admin: projects, keys; ingest `POST /v1/events`, `GET /v1/sdk/config` |
| Capture (behind the scenes) | FR-01–FR-07, FR-09–FR-13, FR-15–FR-16 | none | `POST /v1/events`, `PUT /v1/tools/{tool}/manifest` |
| 1. Runs list | FR-18, FR-20, FR-23, FR-32 | Runs list | `GET …/runs` |
| 2. Run chain | FR-19, FR-21, FR-24, FR-27 | Run chain | `GET …/runs/{trace_id}` |
| 3. Hop detail | FR-12, FR-25 | Hop detail | `GET …/hops/{hop_id}` |
| 4. Verification | FR-19, FR-26 | Verification | step query handler (`GET …/steps/{step_id}`, Proposed path) |
| 5. Permissions report and export | FR-22, FR-28, FR-29 | Permissions report | permissions query handler and export query handler (paths in query-api) |
