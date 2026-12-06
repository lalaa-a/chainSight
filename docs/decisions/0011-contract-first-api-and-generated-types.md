# ADR-0011: Contract-first API and generated types

- Status: Accepted
- Date: 2026-12-06
- Deciders: Team zeroShot
- Related: [domain-model §3](../architecture/domain-model.md#3-canonical-enums), [overview §3, §7](../architecture/overview.md#7-technology-stack), [ADR-0007](0007-modular-monolith-fastapi.md), [ADR-0010](0010-nextjs-dashboard-with-bff.md)

## Context and problem statement

The Python backend and the TypeScript dashboard are built by different people at different times. The prototype in Round 2 runs on fixtures; the real API arrives in Round 3. How do we define the API so both sides stay in agreement and the frontend can start early?

## Decision drivers

- The backend is Python (FastAPI, Pydantic v2); the frontend is TypeScript.
- The domain model fixes names and enums; the wire format uses `snake_case` keys and lowercase enum strings everywhere.
- Parallel work between the dashboard and backend workstreams.
- Detect contract drift automatically.
- Consistent, machine-readable errors.

## Considered options

1. GraphQL.
2. tRPC (TypeScript-only; our backend is Python).
3. REST with an OpenAPI description generated from FastAPI and Pydantic models.

## Decision outcome

Chosen option: "REST + OpenAPI", because FastAPI produces the contract from the same Pydantic models used for validation, and it works with any client language.

- Ingest under `/v1`, query and admin under `/api/v1`.
- JSON is `snake_case` with lowercase enums exactly as in [domain-model §3](../architecture/domain-model.md#3-canonical-enums).
- Errors use RFC 9457 problem details (`application/problem+json`).
- TypeScript types are generated with `openapi-typescript` in Round 3. Until then `web/src/lib/api/types.ts` is the hand-written interim contract, kept identical to the domain model and the fixtures.
- A CI drift check regenerates the OpenAPI document and types and fails if the committed copies differ.

## Consequences

- Good: one source of truth (Pydantic models) for validation, docs and types.
- Good: the dashboard can build against fixtures typed by the interim contract and later swap in generated types.
- Good: the OpenAPI document also documents ingest for SDK authors.
- Bad: until Round 3 the hand-written types can drift from the backend; this is the accepted cost of starting the UI early.
- Bad: generated types add a build step and a CI check to maintain.
- Neutral: GraphQL-style flexible queries are not available; endpoints are shaped for the dashboard's pages.

## Confirmation

- CI drift check from Round 3: generated `openapi.json` and TypeScript types match the committed files.
- Contract tests: every response body validates against the schema, and every error is `application/problem+json`.
- Review check before Round 3: `types.ts` field names and enum values match [domain-model §3](../architecture/domain-model.md#3-canonical-enums) and the fixture data.

## Pros and cons of the options

### GraphQL

- Good: flexible queries; typed schema.
- Bad: additional server layer and tooling for a small, fixed set of pages; weaker fit with FastAPI.

### tRPC

- Good: end-to-end types with no codegen.
- Bad: requires a TypeScript backend; ours is Python.

### REST + OpenAPI

- Good: generated from existing models; language-neutral; familiar.
- Bad: codegen and drift checks needed.

## More information

- RFC 9457, Problem Details for HTTP APIs: https://www.rfc-editor.org/rfc/rfc9457
- `openapi-typescript`: https://github.com/openapi-ts/openapi-typescript
- [ADR-0010](0010-nextjs-dashboard-with-bff.md), [ADR-0007](0007-modular-monolith-fastapi.md)
