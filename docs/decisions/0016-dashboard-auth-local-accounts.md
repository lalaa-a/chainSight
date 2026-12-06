# ADR-0016: Dashboard authentication with local accounts

- Status: Accepted
- Date: 2026-12-06
- Deciders: Team zeroShot
- Related: [overview §3-§4](../architecture/overview.md#4-components-of-the-api-service-and-worker-c4-level-3), [ADR-0006](0006-role-scoped-ingest-keys.md), [ADR-0010](0010-nextjs-dashboard-with-bff.md), [ADR-0013](0013-metadata-only-privacy-model.md)

## Context and problem statement

Developers open the dashboard to investigate runs, create projects and keys, and change settings. The dashboard needs user authentication and a way to tell which projects a user may see. Ingest uses API keys ([ADR-0006](0006-role-scoped-ingest-keys.md)); this ADR covers only humans using the web UI. The proposal puts single sign-on out of the first version.

## Decision drivers

- Single sign-on is out of scope for v1 (proposal §6).
- No email infrastructure to build or pay for in the first version.
- Self-hosters need authentication that works offline from external identity providers.
- Session credentials must not be reachable from browser JavaScript ([ADR-0010](0010-nextjs-dashboard-with-bff.md)).
- Tenant boundary: every query is scoped by `project_id`.

## Considered options

1. SSO through OIDC (out of scope for v1).
2. Magic links by email (needs email sending infrastructure).
3. Local accounts: email and password hashed with argon2id, with httpOnly, SameSite session cookies held by the BFF.

## Decision outcome

Chosen option: "local accounts", because it works without external services and fits self-hosting.

- Registration and login with email and password; passwords are hashed with argon2id. The email is the login identifier and is account data of the dashboard, not part of any run event ([ADR-0013](0013-metadata-only-privacy-model.md)).
- The BFF ([ADR-0010](0010-nextjs-dashboard-with-bff.md)) holds the session in an httpOnly, SameSite cookie; the browser never sees a bearer token. The API resolves cookie to user to project role (`session` component in [overview §4](../architecture/overview.md#4-components-of-the-api-service-and-worker-c4-level-3)).
- Proposed: per-project roles `owner` and `member`. Owners manage keys, settings and membership; members read runs and reports. Finer roles are deferred.
- SSO (OIDC) is a later addition through a new ADR; local accounts remain as the self-host fallback.
- Session lifetime, cookie names, password policy and rate limits are not fixed here.

## Consequences

- Good: no dependency on an identity provider or email service; one `docker compose up` still works.
- Good: tokens stay out of browser storage; CSRF exposure is reduced by SameSite cookies, with BFF checks to be added.
- Bad: ChainSight now stores password hashes and must handle reset, lockout and credential-stuffing concerns that SSO would delegate.
- Bad: no password reset by email in v1 unless email is configured; an owner-driven reset is a stop-gap (Proposed).
- Neutral: two roles are enough for the prototype; the schema allows more.

## Confirmation

- Test: passwords are stored only as argon2id hashes; no plaintext in the database or logs.
- Playwright and API tests: unauthenticated requests to `/api/v1` are rejected; a `member` cannot create or revoke keys; a user cannot read another project's runs.
- Review check: cookies are set httpOnly and SameSite, and no client component handles a session token.
- Cross-project access tests run in CI ([overview §6](../architecture/overview.md#6-cross-cutting-concerns)).

## Pros and cons of the options

### SSO / OIDC

- Good: no passwords to store; enterprise-friendly.
- Bad: out of scope for v1; needs an identity provider; hard to self-host.

### Magic links

- Good: no passwords.
- Bad: requires email sending; self-hosting needs mail configuration.

### Local accounts

- Good: self-contained; simple.
- Bad: ChainSight takes on credential storage and recovery.

## More information

- Proposal §6 (single sign-on not in the first version).
- [ADR-0010](0010-nextjs-dashboard-with-bff.md), [ADR-0006](0006-role-scoped-ingest-keys.md)
