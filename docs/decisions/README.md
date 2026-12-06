# Architecture decision records

This folder holds the architecture decision records (ADRs) for ChainSight. Each ADR captures one significant decision: the context, the options we weighed, what we chose and what follows from it. The architecture itself is described in [../architecture/overview.md](../architecture/overview.md); ADRs explain *why* it looks that way.

Format: [MADR 4](https://adr.github.io/madr/). The choice is itself recorded in [ADR-0001](0001-record-architecture-decisions.md).

## Index

| No. | Title | Status | Decision in one line |
|---|---|---|---|
| [0001](0001-record-architecture-decisions.md) | Record architecture decisions | Accepted | Use MADR files in `docs/decisions/`, numbered, immutable once accepted |
| [0002](0002-observe-and-verify-only-fail-open.md) | Observe and verify only, fail open | Accepted | ChainSight never blocks or enforces; SDKs fail open |
| [0003](0003-separate-claim-evidence-verification.md) | Separate claim, evidence and verification | Accepted | Three records with a derived verdict; no verification means `unverified` |
| [0004](0004-context-propagation-a2a-metadata-and-w3c-headers.md) | Context propagation | Accepted | A2A extension in message metadata plus W3C `traceparent`/`baggage`; caller-generated IDs |
| [0005](0005-credential-fingerprints-keyed-hmac.md) | Credential fingerprints | Accepted | Keyed HMAC-SHA256 fingerprints (80 bits) and parsed scopes; tokens never sent |
| [0006](0006-role-scoped-ingest-keys.md) | Role-scoped ingest keys | Accepted | Agent and tool keys; tool keys bound to one tool name |
| [0007](0007-modular-monolith-fastapi.md) | Modular monolith on FastAPI | Accepted | One codebase and image, API and worker processes |
| [0008](0008-postgres-store-and-job-queue.md) | PostgreSQL store and job queue | Accepted | Postgres only: raw events, projections and jobs |
| [0009](0009-deterministic-versioned-rules-engine.md) | Deterministic, versioned rules engine | Accepted | Rules F1-F5 as a pure function with `ruleset_version`; no ML or LLM |
| [0010](0010-nextjs-dashboard-with-bff.md) | Next.js dashboard with BFF | Accepted | Server-side fetching and BFF proxy; polling for running runs |
| [0011](0011-contract-first-api-and-generated-types.md) | Contract-first API and generated types | Accepted | REST + OpenAPI, snake_case, generated TypeScript types |
| [0012](0012-flat-monorepo-layout.md) | Flat monorepo layout | Accepted | One repo, one top-level folder per workstream |
| [0013](0013-metadata-only-privacy-model.md) | Metadata-only privacy model | Accepted | Allow-listed metadata, no payloads or tokens, retention controls |
| [0014](0014-one-python-package-two-sdk-surfaces.md) | One Python package, two SDK surfaces | Accepted | `chainsight` with `chainsight.agent` and `chainsight.tool` |
| [0015](0015-causal-ordering-and-run-settlement.md) | Causal ordering and run settlement | Accepted | Causal order; settle on quiet windows; re-open on late events |
| [0016](0016-dashboard-auth-local-accounts.md) | Dashboard auth with local accounts | Accepted | Email + password, session cookies held by the BFF |

## Statuses

| Status | Meaning |
|---|---|
| Proposed | Under discussion in an open pull request |
| Accepted | Agreed and in force; the code and docs follow it |
| Deprecated | No longer relevant, with no replacement (the reason is stated in the ADR) |
| Superseded | Replaced by a newer ADR, which is linked from the old one |

## When to write an ADR

Write one when a decision is costly to reverse, crosses workstreams, changes a public contract (event schema, API, SDK surface, wire format), affects privacy or trust boundaries, or when a new teammate would reasonably ask "why did we do it this way?". Do not write one for local code style, small refactors or choices that can be changed in an afternoon.

## How to propose one

1. Copy the template below to `docs/decisions/NNNN-short-title.md` using the next free number.
2. Set `Status: Proposed` and fill in the sections. Link the canonical docs it touches.
3. Open a pull request. Discuss in the PR; at least one reviewer from each affected workstream approves.
4. On merge, set `Status: Accepted` and add a row to the index above.
5. To change an accepted decision, write a new ADR that supersedes it. Only the old ADR's status line and a link to its successor may be edited (see ADR-0001).

## Template

```markdown
# ADR-NNNN: <title>

- Status: Proposed
- Date: YYYY-MM-DD
- Deciders: <names or team>
- Related: <links to ADRs and canonical docs>

## Context and problem statement

<What forces are at play? State the problem as a question if useful.>

## Decision drivers

- <driver 1>
- <driver 2>

## Considered options

1. <option 1>
2. <option 2>
3. <option 3>

## Decision outcome

Chosen option: "<option>", because <reasons>.

## Consequences

- Good: <...>
- Bad: <...>
- Neutral: <...>

## Confirmation

<How compliance is checked: test, review, CI check.>

## Pros and cons of the options

### <option 1>

- Good: <...>
- Bad: <...>

## More information

<Links to canonical docs, related ADRs, external references.>
```
