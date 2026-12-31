# ChainSight documentation

ChainSight answers three questions about a multi-agent AI run: who allowed it, through which agent, and did it really happen? These documents take the Round 1 proposal ([Submission- 1-zeroShot.pdf](<Submission- 1-zeroShot.pdf>)) to a buildable design. The build is in [`server/`](../server/README.md), [`sdk/python/`](../sdk/python/README.md), [`web/`](../web/README.md) and [`demo/`](../demo/README.md); what is done and what is open is in the [roadmap's milestones](plan/roadmap.md#8-milestones).

Start with the [product vision](product/vision.md), then the [architecture overview](architecture/overview.md). Words with a fixed meaning (claim, evidence, verification, hop, step) are defined in the [domain model](architecture/domain-model.md); every other document uses its names.

## Product

| Document | What it covers |
|---|---|
| [vision.md](product/vision.md) | The problem, evidence that it exists, target users, alternatives, success measures, non-goals |
| [scope.md](product/scope.md) | What v1 will and will not do; functional and non-functional requirements; Round 2 versus Round 3; traceability |
| [user-journeys.md](product/user-journeys.md) | Personas, the setup flow and the main investigation journey, with a worked S1 walkthrough |
| [glossary.md](product/glossary.md) | Short definitions, each linked to its canonical source |

## Architecture

| Document | What it covers |
|---|---|
| [overview.md](architecture/overview.md) | C4 context, containers and components; quality goals; stack; repository layout; decision index |
| [domain-model.md](architecture/domain-model.md) | **Canonical.** Identifiers, entities, enums, verdict rules, run status, credential kinds, invariants |
| [context-propagation.md](architecture/context-propagation.md) | **Canonical.** How the trace id and the chain travel across A2A hops, and how credentials are described without sending them |
| [findings-rules.md](architecture/findings-rules.md) | **Canonical.** Rules F1 to F5, their wording, and scenarios S1 to S7 as the test oracle |
| [security-privacy.md](architecture/security-privacy.md) | What is stored, threat model, keys, salts, retention |
| [deployment.md](architecture/deployment.md) | Local, self-hosted, CI and hosted demo setups |
| [diagrams.md](architecture/diagrams.md) | Mermaid diagrams: event pipeline, capture and ingest sequences, scenarios S1, S3, S4 and S5, run lifecycle, step verdict, deployment, setup |

## Decisions

[decisions/](decisions/README.md) holds the architecture decision records (MADR format), ADR-0001 to ADR-0016.

## Interfaces

| Document | What it covers |
|---|---|
| [ingest-api.md](api/ingest-api.md) | Write API (`/v1`) used by the SDKs: event types, batching, keys, errors |
| [query-api.md](api/query-api.md) | Read and admin API (`/api/v1`) used by the dashboard; shapes match [`web/src/lib/api/types.ts`](../web/src/lib/api/types.ts) |
| [sdk-design.md](sdk/sdk-design.md) | The Python package with its agent and tool surfaces |

## Backend

| Document | What it covers |
|---|---|
| [backend-design.md](backend/backend-design.md) | FastAPI service and worker: ingest, settlement, rules engine, jobs, query layer, configuration |
| [database-schema.md](backend/database-schema.md) | PostgreSQL 16 schema, indexes, sample queries, retention and purge |

## Dashboard

| Document | What it covers |
|---|---|
| [ui-spec.md](ui/ui-spec.md) | Every screen, its states, copy, accessibility and responsive rules; what the prototype built and what waits for Round 3 |
| [ui-backend-integration.md](ui/ui-backend-integration.md) | Data layer, mock and live modes, auth flow, caching, polling, errors, export, fixture rules |

## Plan

| Document | What it covers |
|---|---|
| [implementation-plan.md](plan/implementation-plan.md) | Workstreams and their interfaces, critical path, definitions of ready and done, the fixtures-to-live switch |
| [roadmap.md](plan/roadmap.md) | Phases, deliverables and exit criteria |
| [testing-strategy.md](plan/testing-strategy.md) | Test levels, how the proposal's success measures are measured, CI gates |
| [risk-register.md](plan/risk-register.md) | Risks with likelihood, impact and mitigation; pre-agreed cuts |

## Research

| Document | What it covers |
|---|---|
| [usability-study.md](research/usability-study.md) | Draft pack for running the usability study: consent, order, script, answer key, results sheet |

## Conventions

- **Proposed** marks a choice made in these documents that the team has not yet confirmed.
- Canonical documents win on conflict: domain model for names, context propagation for the wire format, findings rules for rule behaviour, `types.ts` for dashboard response shapes.
- Diagrams are Mermaid, so they render on GitHub and change in review like text.
- Data in examples is synthetic (`demo-operator`, `acme-support`); ids in samples are illustrative.
