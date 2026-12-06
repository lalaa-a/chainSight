# ADR-0008: PostgreSQL as event store, read model and job queue

- Status: Accepted
- Date: 2026-12-06
- Deciders: Team zeroShot
- Related: [overview §3, §10](../architecture/overview.md#3-containers-c4-level-2), [domain-model §2](../architecture/domain-model.md#2-entities), [ADR-0007](0007-modular-monolith-fastapi.md), [ADR-0013](0013-metadata-only-privacy-model.md), [ADR-0015](0015-causal-ordering-and-run-settlement.md)

## Context and problem statement

ChainSight must keep every ingested event (so findings can be recomputed), maintain queryable views of runs, hops and steps, and run background jobs (settlement, findings, aggregation, retention). Where does this data and work live?

## Decision drivers

- Proposal stack includes Postgres; Docker self-host in one Compose file.
- Findings must be recomputable from raw events (invariant 6) and ingest must be idempotent on `(project_id, event_id)`.
- Small team and small data volume for v1; avoid extra infrastructure.
- Reads need to be consistent right after ingest so the dashboard can poll running runs.

## Considered options

1. A broker (Kafka or Redis) in front of Postgres.
2. A columnar store for events alongside Postgres.
3. Postgres only: append-only `raw_events` (JSONB), normalized projections written in the same transaction, and a `jobs` table claimed with `FOR UPDATE SKIP LOCKED`.

## Decision outcome

Chosen option: "Postgres only", because it meets v1 needs with one system to run, back up and self-host.

- Ingest: authenticate, validate, dedupe on `(project_id, event_id)`, append to `raw_events`, update projections (runs, hops, steps, claims, verifications, evidence) and enqueue a settle job, all in one transaction.
- Jobs: a `jobs` table; workers claim rows with `FOR UPDATE SKIP LOCKED`, so replicas share work safely.
- Projections can be rebuilt from `raw_events`; findings are recomputed from projections ([ADR-0009](0009-deterministic-versioned-rules-engine.md)).
- Every table carries `project_id`; queries are scoped in one repository layer.
- Growth path: partition `raw_events` by time, then read replicas ([overview §10](../architecture/overview.md#10-known-limits-and-how-the-design-leaves-room)). Row-level security is a later defence in depth.

## Consequences

- Good: one datastore; transactional ingest means a stored event is always projected and enqueued, or none of it is.
- Good: at-least-once SDK delivery is safe thanks to idempotent ingest.
- Good: self-hosting is one database container.
- Bad: queue throughput and event volume are bounded by Postgres; no load numbers have been measured yet, so the ceiling is unknown.
- Bad: JSONB `raw_events` grows without partitioning; retention purging ([ADR-0013](0013-metadata-only-privacy-model.md)) must keep up.
- Neutral: a broker can be introduced later behind the `jobs` module without changing the event contract.

## Confirmation

- Test: posting the same `event_id` twice stores one raw event and one projection change.
- Test: kill the process mid-ingest; no raw event exists without its projection and job.
- Test: two workers claiming concurrently never process the same job twice.
- Test: rebuilding projections from `raw_events` reproduces the S1-S7 results.
- Review check: queries without a `project_id` scope are rejected; cross-project access tests in CI.

## Pros and cons of the options

### Broker plus Postgres

- Good: decouples ingest from processing; high throughput.
- Bad: another system to run and self-host; at-least-once handling across two stores.

### Columnar store for events

- Good: fast analytics at large scale.
- Bad: overkill for synthetic demo volumes; second store; no transactional projection.

### Postgres only

- Good: simple, transactional, self-hostable.
- Bad: scaling ceiling later.

## More information

- [overview §6 multi-tenancy and failure handling](../architecture/overview.md#6-cross-cutting-concerns)
- PostgreSQL `SELECT ... FOR UPDATE SKIP LOCKED` documentation.
- [ADR-0007](0007-modular-monolith-fastapi.md), [ADR-0015](0015-causal-ordering-and-run-settlement.md)
