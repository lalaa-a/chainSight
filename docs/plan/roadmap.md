# Roadmap

> **Status:** Updated 30 Dec 2026 · **Owner:** WS4

Phases, goals, deliverables and exit criteria for ChainSight, from the proposal to a validated build. All durations are relative weeks and a **planning estimate**; the team fixes calendar dates against the competition schedule. Task-level detail: [implementation-plan.md](implementation-plan.md). Risks: [risk-register.md](risk-register.md). Scope: [../product/scope.md](../product/scope.md).

## 1. Phases at a glance

| Phase | Competition stage | Planning estimate | Goal | State |
|---|---|---|---|---|
| 0 Proposal | Submission 1 | done (30 Nov 2026) | Problem, scope, team, success measures, risks | Done |
| 1 Round 2 | Screens + primary research | Weeks 1-3 | Architecture and ADRs, dashboard prototype on fixtures, primary research | Done, except the interviews and the broken-run exercise (M3) |
| 2 MVP build | Round 3 (build) | Weeks 4-11 | Working system: SDKs, ingest, worker, dashboard live, demo S1-S7 | Built; the SDK and demo are in review |
| 3 Round 3 validation | Round 3 (validation) | Weeks 12-15 | Usability study, latency benchmark, hosted demo, buyer validation | Benchmark reported; the rest not started |
| Later | After the competition | not estimated | LangGraph adapter, signed tool receipts, SSE, TypeScript SDK, RLS | Backlog |

## 2. Phase 0 - Proposal (done)

| Item | Detail |
|---|---|
| Deliverable | [Submission 1 PDF](../Submission-%201-zeroShot.pdf), tags `submission-1` and `submission_1` on `main` |
| Fixed by the proposal | Scope (three agents + mock orders tool, five findings, five screens), success measures, four risks, user journey, planned research |

## 3. Phase 1 - Round 2: screens and primary research

**Goal:** show that the design is coherent and the problem is real, without a running backend.

| Deliverable | Where | Owner |
|---|---|---|
| Product docs (vision, scope, journeys, glossary) | [../product/](../product/) | WS4 |
| Architecture, domain model, findings rules, context propagation, diagrams | [../architecture/](../architecture/) | WS2 |
| ADRs 0001-0016 | [../decisions/README.md](../decisions/README.md) | all |
| API contracts (ingest, query) | [../api/](../api/) | WS2 |
| UI spec and UI-backend integration | [../ui/](../ui/) | WS3 |
| Dashboard prototype on typed fixtures of S1-S7 | `web/` | WS3 |
| Primary research: developer incident interviews | notes anonymised, summary in `docs/research/` (Proposed path) | WS4 |
| Primary research: broken three-agent-run exercise | protocol in [testing-strategy.md](testing-strategy.md#7-usability-study-protocol) | WS4 |

**Exit criteria**

- Every document above exists, uses the canonical names, and links resolve.
- `npm run build` and `npm run lint` pass in `web/`; all five journey screens render S1-S7 from fixtures.
- Interviews and exercise run per protocol, with consent and anonymisation; the summary reports only what was observed (no invented results).
- Contracts reviewed by the owning workstream and consumers (milestone M4 may land at the end of this phase).

## 4. Phase 2 - MVP build

Order matters: the **walking skeleton** comes first so every later task integrates into a running system.

| Step | Content | Workstreams | Planning estimate |
|---|---|---|---|
| 2.1 Walking skeleton | One event end to end: SDK emits `run.started` -> `POST /v1/events` -> Postgres -> run visible in the dashboard in live mode. CI, compose and migrations exist | WS1, WS2, WS3, WS4 | Weeks 4-5 |
| 2.2 SDK core + A2A adapter | Envelope, IDs, credential describer, exporter (bounded queue, fail-open), A2A interceptor, Tool SDK | WS1 | Weeks 5-8 |
| 2.3 Ingest + projections | Key auth with roles, validator (`extra=forbid`), dedupe, projector for runs, hops, steps, claims, verifications | WS2 | Weeks 5-8 |
| 2.4 Worker + verdicts + F1-F5 | Settlement, verdict matrix, run status, five rules, ruleset `1.0.0` | WS2 | Weeks 7-10 |
| 2.5 Dashboard live mode | Query API client, polling, setup flow, permissions report, export | WS3 | Weeks 7-10 |
| 2.6 Demo environment S1-S7 | Three scripted A2A agents, mock token service, mock orders tool, scenario runner, compose | WS4 (with WS1) | Weeks 8-11 |

**Exit criteria**

- Scenario suite replays S1-S7 through the real SDKs, ingest and worker; stored findings, verdicts and run statuses equal [findings-rules §7](../architecture/findings-rules.md#7-scenario-catalogue-and-test-oracle) exactly.
- Privacy canary test: zero hits in the database after the suite.
- Fail-open chaos test passes; `docker compose up` brings up the full stack.
- Dashboard in live mode shows all seven runs with the same content as fixtures.

## 5. Phase 3 - Round 3 validation

| Activity | Output | Proposal measure |
|---|---|---|
| Usability study vs baselines (raw logs, observability trace) | Time to identify failing handoff, correctness, record-changed answer per condition | Compare diagnosis accuracy and time |
| Latency benchmark | p50/p95/p99 instrumented vs uninstrumented, hardware reported | Added latency per call |
| Oracle run on the hosted demo | CI-equivalent S1-S7 pass against the hosted instance | All five findings tested against known outcomes |
| Hosted demo | Public synthetic-data instance, reset script | Demo independent of paid partners |
| Buyer validation | Conversations with engineering managers and security teams; what they would pay for (to be validated, per the proposal) | Proposal section 2 |

**Exit criteria:** all four measurements reported with method and limitations; hosted demo reachable and resettable; buyer notes summarised without overclaiming.

## 6. Later

| Item | Source | Note |
|---|---|---|
| LangGraph adapter | Proposal scope ("would follow") | Sits on the framework-free core |
| Signed tool receipts (Ed25519) | [overview §10](../architecture/overview.md#10-known-limits-and-how-the-design-leaves-room) | Same `tool.report` event |
| Server-sent events | overview §10 | Replaces polling |
| TypeScript SDK | overview §10 | After the Python surfaces are stable |
| Postgres row-level security | overview §10 | Defence in depth |
| CrewAI adapter, orphan-call linking, F5 v1.1 candidate | overview §10, findings-rules §5 | Optional |

## 7. Timeline (planning estimate)

Axis numbers are weeks from the start of Phase 1; the chart is relative, not calendar-dated.

```mermaid
gantt
    title ChainSight roadmap - relative weeks (planning estimate)
    dateFormat X
    axisFormat %s
    section Phase 1 Round 2
    Architecture and ADRs           :p1a, 0, 2s
    UI prototype on fixtures        :p1b, 0, 3s
    Primary research                :p1c, 1, 2s
    section Phase 2 MVP build
    Walking skeleton                :crit, p2a, 3, 2s
    SDK core and A2A adapter        :p2b, 4, 4s
    Ingest and projections          :p2c, 4, 4s
    Worker verdicts and F1 to F5    :p2d, 6, 4s
    Dashboard live mode             :p2e, 6, 4s
    Demo environment S1 to S7       :p2f, 7, 4s
    section Phase 3 validation
    Latency benchmark               :p3a, 11, 1s
    Usability study                 :p3b, 11, 3s
    Hosted demo                     :p3c, 11, 2s
    Buyer validation                :p3d, 11, 4s
```

## 8. Milestones

State on 30 Dec 2026:

| ID | State | Evidence, or what is missing |
|---|---|---|
| M1 | Done | `docs/` |
| M2 | Done | `web/`, `web/e2e` |
| M3 | Partly | Submission 3 reports a survey of 17 people and an A2A discussion. No incident interviews or timed broken-run exercise are recorded in this repository |
| M4 | Done | `server/tests/test_contract.py`, `web/src/lib/api/contract.check.ts` |
| M5 | Done | `deploy/`, CI job `live` |
| M6 | Done | `server/tests/test_ingest_api.py`; canary scan in `demo/tests/test_oracle.py` |
| M7 | Done | `demo/tests/test_oracle.py`: S1-S7 equal the catalogue |
| M8 | Partly | The live Playwright journey covers S1; S2-S7 are checked in the database, not on screen |
| M9 | Done, one laptop | 0.23 ms added at p95 ([testing-strategy §6](testing-strategy.md#6-latency-benchmark-method)); two open items there |
| M10 | Not started | A draft [study pack](../research/usability-study.md) exists; the log and trace versions of each task, a pilot and participants are needed |
| M11 | Not started | Needs a host for the API, worker and database |

Definitions:

| ID | Milestone | Exit criteria | Ties to |
|---|---|---|---|
| M1 | Docs baseline | Product, architecture, ADRs 0001-0016, API, SDK, UI docs merged; links resolve | Phase 1 |
| M2 | Prototype on fixtures | S1-S7 fixtures render on all five screens; `build` and `lint` pass | Proposal journey (section 7) |
| M3 | Primary research done | Incident interviews and broken-run exercise complete; consent recorded; anonymised summary written | Proposal section 3.1 |
| M4 | Contract freeze v1 | [ingest-api.md](../api/ingest-api.md), [query-api.md](../api/query-api.md) and `web/src/lib/api/types.ts` agree; OpenAPI drift check in CI | [ADR-0011](../decisions/0011-contract-first-api-and-generated-types.md) |
| M5 | Walking skeleton | One event from SDK to dashboard in compose; CI runs lint, unit, build | Phase 2 |
| M6 | Capture and ingest complete | Contract tests green (incl. agent key posting `tool.report` -> 403); privacy canary zero hits | Quality goals 1 and 2 |
| M7 | Oracle green | S1-S7 stored findings, verdicts, statuses equal findings-rules §7 exactly | Success measure: five findings vs known outcomes |
| M8 | Live dashboard | Playwright journey passes in live mode on S1-S7 | Explainability |
| M9 | Latency reported | Benchmark run per method; target < 1 ms p95 hot path stated against measured result, hardware reported | Success measure: added latency |
| M10 | Usability study reported | Both baselines run, metrics per participant, limitations stated | Success measure: accuracy and time vs raw logs |
| M11 | Hosted demo + buyer validation | Hosted instance passes S1-S7; buyer conversations summarised | Proposal section 2 |

Dependencies: M4 gates WS1, WS2 and WS3 live work; M5 gates everything in 2.2-2.6; M7 gates M10 and M11.
