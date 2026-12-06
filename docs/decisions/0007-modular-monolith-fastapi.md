# ADR-0007: Modular monolith on FastAPI

- Status: Accepted
- Date: 2026-12-06
- Deciders: Team zeroShot
- Related: [overview §3-§4, §7](../architecture/overview.md#4-components-of-the-api-service-and-worker-c4-level-3), [ADR-0008](0008-postgres-store-and-job-queue.md), [ADR-0009](0009-deterministic-versioned-rules-engine.md), [ADR-0012](0012-flat-monorepo-layout.md)

## Context and problem statement

The server side of ChainSight has three jobs: ingest events, answer dashboard queries and compute verdicts and findings after runs settle. How should it be split into deployable units, given a team of four, free-tier hosting and a self-host option via Docker?

## Decision drivers

- Four people, four workstreams; limited time before Round 3.
- Free-tier hosting and a single `docker compose up` for self-hosting.
- Shared domain models (events, runs, hops, steps) used by ingest, projections and findings.
- The proposal's stack: Python, FastAPI, Postgres.
- Cheap, exact tests for the findings oracle (S1-S7).

## Considered options

1. Microservices: separate ingest, query and findings services.
2. Serverless functions per endpoint and job.
3. Modular monolith: one codebase and one image, run as an API process and a worker process.

## Decision outcome

Chosen option: "modular monolith", because it keeps shared models in one place and minimises operational surface for a small team.

- One codebase in `server/`, one Docker image, two entry points: the API service (FastAPI, Pydantic v2, SQLAlchemy 2 async) and the worker (settlement, verdicts, findings, aggregation, retention).
- Module boundaries per [overview §4](../architecture/overview.md#4-components-of-the-api-service-and-worker-c4-level-3): `ingest`, `projections`, `verdicts`, `findings`, `query`, `admin`, `auth`, `jobs`, `db`.
- The `findings` package is pure: no I/O; it takes a run graph and returns findings, so the oracle tests are cheap and exact ([ADR-0009](0009-deterministic-versioned-rules-engine.md)).
- Other modules reach the database only through `db`; `findings` imports nothing from `db`.
- Self-hosting runs the same containers from one Compose file.

## Consequences

- Good: one repository, one image, one deploy; shared Pydantic models are used by ingest, projector and rules.
- Good: API and worker scale independently as processes even though they share code.
- Good: easy local development and CI.
- Bad: boundaries are enforced by convention and tests, not by the network; a careless import can couple modules.
- Bad: a heavy worker job and the API share a codebase release cycle.
- Neutral: splitting a module into a service later remains possible because the boundaries are explicit.

## Confirmation

- Import-boundary check in CI (for example an import linter): `findings` may not import `db`, `fastapi` or I/O libraries.
- Review check: new modules appear in the list above or an ADR amends it.
- Test: the API and worker start from the same image with different commands in the Compose file.

## Pros and cons of the options

### Microservices

- Good: independent scaling and deployment.
- Bad: network contracts, deployment and observability for each service; too much for four people and free-tier hosting.

### Serverless functions

- Good: no servers to manage.
- Bad: the worker needs long-running, queue-polling behaviour; connection handling to Postgres and a self-host story are harder. The free-tier limits of any provider are not verified here.

### Modular monolith

- Good: simple, shared models, one deployment.
- Bad: discipline needed to keep modules separate.

## More information

- [overview §3 containers](../architecture/overview.md#3-containers-c4-level-2) and [§7 technology stack](../architecture/overview.md#7-technology-stack)
- [ADR-0008](0008-postgres-store-and-job-queue.md), [ADR-0012](0012-flat-monorepo-layout.md)
