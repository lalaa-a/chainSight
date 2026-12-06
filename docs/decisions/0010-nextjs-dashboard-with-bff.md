# ADR-0010: Next.js dashboard with a BFF proxy

- Status: Accepted
- Date: 2026-12-06
- Deciders: Team zeroShot
- Related: [overview §3, §7, §10](../architecture/overview.md#3-containers-c4-level-2), [ADR-0011](0011-contract-first-api-and-generated-types.md), [ADR-0016](0016-dashboard-auth-local-accounts.md), [ADR-0012](0012-flat-monorepo-layout.md)

## Context and problem statement

The dashboard shows the runs list, run chain, hop detail, verification, permissions report, setup and settings. It needs authenticated access to the query API, must keep credentials out of the browser, and in Round 2 must work as a prototype before the backend exists. The proposal's stack names React/Next.js. How should the dashboard fetch data and authenticate?

## Decision drivers

- Proposal stack: React/Next.js.
- Keep session credentials out of browser JavaScript; one origin for the browser.
- Prototype in Round 2 on synthetic data; real API in Round 3.
- Live-ish view of running runs without heavy infrastructure.
- Four-person team; one frontend owner.

## Considered options

1. A Vite single-page app calling the API directly, with tokens held in the browser.
2. Next.js App Router with server-side data fetching and BFF route handlers that proxy `/api/v1` using the session cookie.
3. Server-rendered Python templates served by the API.

## Decision outcome

Chosen option: "Next.js App Router with a BFF", because it matches the proposal stack and keeps tokens out of the browser.

- Pages fetch on the server (React Server Components); client components are used for interactivity only.
- BFF route handlers proxy `/api/v1/*` to the API service, attaching the session. The browser talks to one origin ([ADR-0016](0016-dashboard-auth-local-accounts.md)).
- Running runs are refreshed by polling every 3 to 5 seconds; server-sent events from the API are a later improvement ([overview §10](../architecture/overview.md#10-known-limits-and-how-the-design-leaves-room)).
- The Round 2 prototype in `web/` runs on typed fixtures that render the seven scenarios S1-S7; the data layer switches to the real API in Round 3 without changing pages ([ADR-0011](0011-contract-first-api-and-generated-types.md)).
- Stack: Next.js (App Router), React, TypeScript, Tailwind CSS ([overview §7](../architecture/overview.md#7-technology-stack)).

## Consequences

- Good: no tokens or API keys in browser storage; cookies are httpOnly.
- Good: server rendering gives fast first paint for the run chain and hop pages.
- Good: fixtures let the UI be built and tested before the backend.
- Bad: an extra hop (browser, BFF, API) and a Node runtime to host alongside the Python services.
- Bad: polling adds some load and up to a few seconds of staleness for running runs.
- Neutral: the frontend is a second language and toolchain, separated by the OpenAPI contract.

## Confirmation

- Playwright tests: the runs list, run chain and hop pages render all S1-S7 fixtures; a running-run fixture refreshes without a full page reload.
- Review check: no client component reads or stores a session token; the browser never calls the API origin directly.
- CI: the prototype builds with the pinned versions in `web/package.json`.

## Pros and cons of the options

### Vite SPA with browser tokens

- Good: simple deployment (static files).
- Bad: tokens in browser storage are exposed to XSS; CORS configuration; no server rendering.

### Next.js with BFF

- Good: proposal stack; secure session handling; server rendering.
- Bad: extra runtime and proxy layer.

### Server-rendered Python templates

- Good: one language, one deployment.
- Bad: not the proposal's stack; weaker fit for an interactive chain view; frontend work would block on the backend.

## More information

- [overview §3 containers](../architecture/overview.md#3-containers-c4-level-2)
- [ADR-0011](0011-contract-first-api-and-generated-types.md), [ADR-0016](0016-dashboard-auth-local-accounts.md)
