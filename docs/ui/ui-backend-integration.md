# Dashboard and backend integration

> **Status:** Draft for Round 2 · **Owner:** WS3

How the Next.js dashboard in `web/` reads from the ChainSight API. Screens are specified in [ui-spec.md](ui-spec.md); response shapes are canonical in `web/src/lib/api/types.ts`. Decisions: [ADR-0010](../decisions/0010-nextjs-dashboard-with-bff.md) (dashboard with BFF), [ADR-0011](../decisions/0011-contract-first-api-and-generated-types.md) (contract first, generated types), [ADR-0016](../decisions/0016-dashboard-auth-local-accounts.md) (local accounts). Read path sequence: [diagrams.md section 5](../architecture/diagrams.md#5-dashboard-read-path).

Next.js 16 specifics (server components, route handlers, cookies, caching, revalidation) are described here by intent only. Verify against the Next.js 16 docs in `web/node_modules/next/dist/docs/` before implementing.

Items marked **Proposed** are collected under [Open questions](#open-questions).

## 1. Layers

```mermaid
flowchart LR
    B["Browser<br/>(client components)"]
    S["Next.js server<br/>server components"]
    R["BFF route handler<br/>/api/cs/[...path]"]
    A["ChainSight API<br/>/api/v1"]
    P[("PostgreSQL")]
    M["Mock layer<br/>web/src/lib/mock/"]

    B -->|"page request + session cookie"| S
    B -->|"polling, mutations"| R
    S -->|"server-side fetch, cookie forwarded"| A
    R -->|"proxy, cookie forwarded"| A
    A --> P
    S -.->|"mode = mock"| M
    R -.->|"mode = mock"| M
```

| Layer | Responsibility | Never |
|---|---|---|
| Browser | Renders client components (drawers, filters, copy, polling hook) | Holds or reads the session token; calls the API origin directly |
| Next.js server components | Initial data fetch per route via the data-access layer; forward the session cookie | Cache runs or run detail |
| BFF route handler `/api/cs/[...path]` | Same-origin proxy for client-side polling and mutations; attaches the cookie; maps errors | Add business logic; expose a path outside `/api/v1` |
| API `/api/v1` | Authorization (session -> user -> project membership), queries, problem responses | - |
| PostgreSQL | Store | Reached only by the API |

Single seam: all code that needs data imports from `web/src/lib/api/client.ts`. No component or page calls `fetch` against the API directly. That one file decides mock vs live, so screens are identical in both modes.

## 2. Data-access layer contract

`web/src/lib/api/client.ts` exposes one async function per endpoint. All functions take the project slug first, throw a typed `ApiError` (section 7) on failure, and return the types below unchanged. Paths are relative to `${CHAINSIGHT_API_URL}/api/v1`.

| Function | Endpoint | Returns | Screen(s) |
|---|---|---|---|
| `listProjects()` | `GET /projects` | `ProjectSummary[]` | Projects, project switcher |
| `listRuns(project, query)` | `GET /projects/{project}/runs` (query: `RunsQuery`) | `RunsPage` | Runs list, live strip |
| `getRun(project, traceId)` | `GET /projects/{project}/runs/{trace_id}` | `RunDetail` | Run chain (and polling) |
| `getHop(project, traceId, hopId)` | `GET /projects/{project}/runs/{trace_id}/hops/{hop_id}` | `HopDetail` | Hop drawer |
| `getStep(project, traceId, stepId)` | `GET /projects/{project}/runs/{trace_id}/steps/{step_id}` | `StepDetail` | Verification drawer |
| `getPermissions(project, window)` | `GET /projects/{project}/permissions?window=7d\|30d` | `PermissionsReport` | Permissions report |
| `getSetup(project)` | `GET /projects/{project}/setup` (**Proposed** path) | `SetupStatus` | Setup |
| `listKeys(project)` | `GET /projects/{project}/keys` | `ApiKey[]` | Settings |
| `exportRun(project, traceId)` | `GET /projects/{project}/runs/{trace_id}/export` | `EvidenceBundle` | Run chain (Export evidence) |
| `getSettings(project)` (added to the Round 2 brief's list) | `GET /projects/{project}/settings` | `ProjectSettings` | Settings, Permissions (sensitive patterns) |

Mutations: `POST /projects` -> `ProjectSummary` (the projects page's "New project" form; the slug is derived from the name until edited, and success goes to the project's Setup), `POST /projects/{project}/keys` -> `CreatedApiKey` (secret returned once), `POST /projects/{project}/keys/{key_id}/revoke` -> `ApiKey`, `PATCH /projects/{project}/settings` -> `ProjectSettings`. They are server actions in `lib/api/project-actions.ts` (Settings page, and Setup step 2, where the form stays mounted so creating the last missing key still shows its secret), not BFF calls. The project slug and key id are checked against the API's formats before they go into a path. Every key created on a visit stays listed with its secret until the page is left; `createKey` takes only the form, so a shown secret is not posted back as the action's previous state. Each action sends JSON with the session cookie and the browser's `Origin` through `send()` in `lib/api/upstream.ts`, then calls `refresh()` so the page re-reads. Next.js checks the action's `Origin`; the API checks it again and authorises the owner. A 403 shows "Only a project owner can make this change."; a 422 names the field. The settings action also checks each scope entry against the API's patterns first, to name the bad entry in plain words. Revoking takes two clicks ("Revoke", then "Revoke now"). In `mock` mode the forms render and every submit answers that the sample-data demo does not save changes.

Notes:

- The window parameter name and values (`window`, `7d`/`30d`) follow `PermissionsReport.window.label`.
- `RunsQuery.sort` defaults to `attention` (order in [domain-model section 5](../architecture/domain-model.md#5-run-status)). The dashboard always sends it explicitly.
- `limit` defaults to 50 (max 200); the dashboard sends 50.
- `getRun` carries everything the run page needs. Drawers fetch `getHop` / `getStep` on demand; the page may render drawer headers from `RunDetail.hops` / `steps` meanwhile. **Prototype:** the run page calls `getHop` and `getStep` for every hop and step on the server and passes them to the client drawers, so a drawer opens without a request and a deep link works on first paint. Round 3 decides per payload size whether to keep this or fetch on demand.
- Filters live in the URL and are read on the server: the runs page passes `searchParams` (`status`, `finding`, `q`, `sort`) to `listRuns` after validating them (`lib/search-params.ts`; unknown values are dropped), and the permissions page passes `window`. A filter change is a `router.replace` that re-renders the server component; no client-side filtering.
- The sensitive-scope patterns for the permissions matrix come from `getSettings().sensitive_scope_patterns`.
- Ids taken from the page URL (`traceId`, `hopId`, `stepId`) are URL-encoded before they go into an API path in live mode, like the project slug.

## 3. Mock and live modes

| Mode | Set by | Behaviour |
|---|---|---|
| `mock` (Round 2 default) | `CHAINSIGHT_API_MODE=mock` | `client.ts` returns fixtures from `web/src/lib/mock/` after a small artificial delay (150-400 ms) so loading states are visible; filtering, sorting and counts are computed in the mock layer to match `RunsQuery`; the sample-data badge is shown |
| `live` | `CHAINSIGHT_API_MODE=live` | `client.ts` calls `${CHAINSIGHT_API_URL}/api/v1/...`, forwards the session cookie, maps problems to `ApiError` |

| Variable | Used by | Example | Notes |
|---|---|---|---|
| `CHAINSIGHT_API_MODE` | Server only | `mock` | Missing or invalid value falls back to `mock` in development and fails at startup in production (**Proposed**) |
| `CHAINSIGHT_API_URL` | Server only | `http://api:8000` | Required in `live`; never prefixed for client exposure |

The two variables are read on the server; the browser learns the mode only through the sample-data badge prop rendered by the server. To switch: set the variables in `web/.env.local` (or the compose file) and restart the dev server. No code change.

Mode equivalence rule: the mock and live implementations of each function share one TypeScript signature and one set of return types, enforced by the compiler; a contract test runs the same assertions against both (Round 3).

## 4. Auth flow

Applies to `live` mode (the prototype has no auth). Reference: [ADR-0016](../decisions/0016-dashboard-auth-local-accounts.md).

```mermaid
sequenceDiagram
    autonumber
    actor D as Developer
    participant Br as Browser
    participant N as Next.js (pages + BFF)
    participant API as API /api/v1

    D->>Br: open /p/acme-support/runs
    Br->>N: GET page (no session)
    N-->>Br: redirect /login?next=...
    D->>Br: email + password
    Br->>N: POST login (server action)
    N->>API: POST /auth/login
    API-->>N: 200 + Set-Cookie (HttpOnly session)
    N-->>Br: same cookie set on the dashboard origin, redirect to next
    Br->>N: GET page (cookie)
    N->>API: GET /projects/... (cookie forwarded)
    API-->>N: 200 data
    N-->>Br: rendered page
```

| Rule | Detail |
|---|---|
| Session | Created and owned by the API. The cookie is `HttpOnly`, `Secure` (except local http development), `SameSite=Lax`, scoped to the dashboard origin. Exact cookie name and lifetime are defined by the API (ADR-0016). |
| Forwarding | Server components and the BFF read the incoming cookie on the server and attach it to the upstream request. The cookie value never appears in props, HTML, or client bundles. |
| No tokens in client JS | The dashboard holds no API tokens, no `localStorage`/`sessionStorage` credentials, no `NEXT_PUBLIC_` secrets. Ingest API keys (`csk_agent_...`, `csk_tool_...`) are a separate concern: they are shown once on creation and never used by the dashboard to call the query API. |
| Authorization | Entirely server-side in the API (project membership). The UI hides nothing for security; 403 is the source of truth. |
| Logout | `POST` through the BFF; API invalidates the session and clears the cookie. |
| CSRF | `GET` requests are side-effect free. Mutating requests go through the BFF only, which (a) requires `SameSite=Lax` cookies, (b) rejects requests whose `Origin` header does not match the dashboard origin, and (c) requires a custom header `X-ChainSight-CSRF` (**Proposed**) that cross-site forms cannot set. No CSRF token storage in the browser. |
| Redirect after login | Only same-origin relative `next` values are accepted. |
| Implementation | `lib/api/session.ts`: `signIn` and `signOut` server actions (Next.js checks a server action's `Origin` itself). They forward the browser's `Origin` to the API, refusing a request that has none rather than substituting one, and copy the API's `cs_session` cookie onto the dashboard origin (`HttpOnly`, `SameSite=Lax`, `Secure` in production). `next` is parsed as a URL against a placeholder origin and refused if it holds control characters or a backslash or its parsed path starts with `//`, so neither `/\t/evil.com` nor `/.//evil.com` can become `//evil.com` in the browser. `src/proxy.ts` sends a request without the cookie to `/login?next=…` before rendering; `live()` sends only `cs_session` upstream and redirects to `/login` on a 401 (an expired session). Helpers that must never become server actions live in `lib/api/upstream.ts`. |
| Client IP | The API throttles sign-in per client IP and reads it from the last `X-Forwarded-For` entry when the BFF is in `CHAINSIGHT_TRUSTED_PROXY_IPS`. The dashboard forwards the last entry of its own incoming `X-Forwarded-For` only when `CHAINSIGHT_TRUST_FORWARDED_FOR=true`, which a deployment sets when an edge proxy in front of Next.js appends the real peer. Without that edge the header is whatever the browser sent, so nothing is forwarded and sign-ins share the BFF's address in the IP bucket (the per-email bucket still applies). |
| Proxies that rewrite `Host` | Next.js compares a server action's `Origin` with `Host`. Behind a proxy that changes `Host`, list the public origin in `experimental.serverActions.allowedOrigins` rather than loosening the check. |
| Prototype | `mock` mode has no API session. It still walks through sign-in: `/login` accepts one published demo account (`lib/demo-account.ts`, shown on the page with a "Use the demo account" button), the proxy requires its cookie, and Sign out clears it. The account guards nothing, since every screen shows fixtures. |

## 5. Caching and freshness

| Data | Rule |
|---|---|
| Runs list (`listRuns`) and run detail (`getRun`, `getHop`, `getStep`) | **Uncached**: every request goes to the API. Runs settle and can re-open; stale findings would mislead. |
| Permissions report, setup status | Uncached in v1 (data volumes are small). Round 3 may allow short revalidation (**Proposed**: no). |
| Projects list, settings, keys | Uncached; they change rarely, but caching adds invalidation cost for no benefit |
| Static assets | Standard framework build caching |
| Mock mode | Fixtures held in module memory; responses are fresh copies each call |

How uncached fetching is expressed in Next.js 16 (per-request opt-out of data caching, dynamic rendering) must be verified against the Next.js 16 docs in `web/node_modules/next/dist/docs/`; intent is "never serve a stored response for these paths".

### Polling

| Rule | Detail |
|---|---|
| When | Only while the displayed run's `status = running` (equivalently `settled = false` with no `ended_at`), **and** the tab is visible (Page Visibility API) |
| Interval | 3 s (range 3-5 s; **Proposed** 3 s with +/- 20% jitter to avoid lockstep) |
| What | `getRun` through the BFF (`/api/cs/projects/{project}/runs/{trace_id}`); the runs list polls `listRuns` with the current query while any run is running (the live strip) |
| Stop | On `settled = true` / status other than `running`; on tab hidden (resume with an immediate fetch when visible); on unmount; on 4xx (do not retry 401/403/404) |
| Backoff | On 5xx or network error: 5 s, 10 s, 20 s, capped at 30 s; show the retry banner after the second failure; a successful response resets the interval |
| Settlement | On the transition to settled, do one final fetch, announce "Run settled: <status>" in a polite live region, and remove "Provisional" tags |
| Re-open | A late event can re-open a settled run ([domain-model section 5](../architecture/domain-model.md#5-run-status)). The page does not poll after settlement; the next navigation or manual refresh shows the re-opened state (v1 trade-off) |
| Open drawers | Polling refreshes the hop/step drawer data only if the drawer is open (`getHop` / `getStep` re-fetched with the page) |
| Implementation | `components/live-refresh.tsx` calls `router.refresh()` instead of fetching through a BFF: the server components re-read the API (uncached), so the header, steps, findings and any open drawer update together, and no client copy of the data exists. Live mode only (the sample data never changes). The run page polls while `settled = false`, which covers the provisional phase after the root claim, so "Provisional" tags go when the run settles; the runs list polls while any run is `running`; Setup polls until the first event, an agent and a tool have all been seen (its "every call carried context" and "every tool report linked" checks appear only once agents or tools have reported, since they are vacuous before). A failed refresh shows the route's error panel rather than backing off (v1 trade-off). The settle announcement is a polite live region. |

## 6. Pagination

| Item | Spec |
|---|---|
| Style | Cursor. `RunsPage.next_cursor` is passed as `RunsQuery.cursor`; `null` means last page |
| Default | `limit=50`, maximum 200 |
| UI | "Load more" button below the table appends the next page; the cursor is held in client state, not in the URL (filters and search are in the URL) |
| Counts | `RunsPage.counts` is for the whole filtered project window, not the page; tab counts always use it |
| Consistency | Cursors are opaque; when the filter changes the list resets and the cursor is discarded. A `400` for an expired cursor resets to page one |
| Prototype | Single page; `next_cursor = null`; the mock layer still honours `limit` and `cursor` so the contract is exercised |
| Live strip | Is not paginated: it is derived from `listRuns({ status: "running" })` |

## 7. Error mapping

The API returns RFC 9457 problem details (`Problem`: `type`, `title`, `status`, `detail?`, `instance?`). `client.ts` converts any non-2xx response into `ApiError { status, problem }`; network failures become `ApiError { status: 0 }`.

| Status | UI result | Notes |
|---|---|---|
| 401 | Redirect to `/login?next=<current route>` | No cookie: `proxy.ts` redirects with `next`. Expired session: `live()` redirects to `/login` (without `next`) |
| 403 | "You don't have access to this project" page with a link to Projects | Shown in place of the page content, shell stays |
| 404 | "Not found" state ("No run with this trace id in <project>") with a link back to the list | Used for unknown project, run, hop or step; an unknown hop/step in a drawer shows an in-drawer message instead of a page |
| 400 / 422 | Inline "Those filters aren't valid" with Reset (e.g. bad cursor, bad `window`) | Should not occur from the UI; log to console in development |
| 429 | Retry banner with "Try again in a moment"; polling backs off | Honour `Retry-After` if present |
| 5xx, network | Retry banner "Couldn't load this page" + Retry button; previous data stays visible if already loaded | Do not show `detail` text to the user unless the API marks it safe (**Proposed**: show `title` only) |

Problem `title` is shown in a collapsed "Details" disclosure along with `instance` (a request id) for support. Error boundaries per route segment keep the shell alive.

## 8. Export download

| Item | Spec |
|---|---|
| Evidence | "Export evidence (JSON)" saves the `EvidenceBundle` (`bundle_version`, `generated_at`, `project`, `run`, `hops`, `steps`, `sha256`). Live: `exportRun`, `GET .../export` through the BFF, `Accept: application/json`. Prototype: the button assembles the bundle in the browser from the run, hops and steps already on the page; there is no `exportRun` in `client.ts` yet |
| File | `chainsight-<trace_id>.json`, UTF-8, pretty-printed with 2 spaces |
| Mechanism | Live: the button is a plain link (no `download` attribute) to the route handler `/p/{project}/runs/{trace_id}/export`, which passes the API's bundle through unchanged (compact JSON) with its `Content-Disposition: attachment` and `no-store`. An error has no attachment disposition, so it shows as a short text page instead of being saved as the bundle: a missing or expired session redirects to `/login?next=<run>`, 404 says the run is gone, an unreachable API (30 s timeout) or other failure is a 502. Prototype: the browser builds and saves the blob |
| Integrity | Live: `sha256` is computed server-side over the canonical JSON of the other fields (query-api section 8); the UI displays it ("SHA-256 <first 12>…") after export and does not recompute. Prototype: the browser computes it with Web Crypto over the same canonical form (keys sorted, no whitespace). The file itself is pretty-printed, so to verify: parse it, drop `sha256`, canonicalise, hash, compare |
| Content | Metadata and hashes only (no prompts, payloads or raw tokens), as [domain-model section 7](../architecture/domain-model.md#7-invariants) |
| Errors | Same mapping as section 7; failure shows a toast "Export failed" with Retry |
| Permissions report | The report's "Export report (JSON)" serialises the loaded `PermissionsReport` in the browser (no endpoint; **Proposed**) |
| Mock mode | As the prototype row above: assembled and hashed in the browser from fixture data |

## 9. Type generation and drift check

| Stage | Round 2 | Round 3 |
|---|---|---|
| Source of truth | `web/src/lib/api/types.ts` (hand-written; backend must match) | FastAPI OpenAPI schema ([ADR-0011](../decisions/0011-contract-first-api-and-generated-types.md)) |
| Generation | none | `openapi-typescript` generates `web/src/lib/api/schema.d.ts` from the API's `/openapi.json` |
| Public types | `types.ts` | `types.ts` becomes a thin re-export layer aliasing generated types to the current names (`RunSummary`, `HopDetail`, ...), so screens do not change |
| Drift check | none | CI job regenerates the file and fails if `git diff --exit-code` shows a change; a second check fails if the OpenAPI snapshot differs from the running API |
| Naming guard | Types use the canonical enum names from [domain-model section 3](../architecture/domain-model.md#3-canonical-enums) | CI asserts generated enums equal `RunStatus`, `ClaimStatus`, `Verdict`, `CredentialKind`, `Severity`, `FindingCode` literal unions |
| Update flow | Edit `types.ts`, update fixtures, update backend | Change the API, regenerate, fix compile errors in `web/` |

The header comment in `types.ts` mentions `docs/api/query-api.md`; that file is written from `types.ts` by the API workstream.

## 10. Fixtures rules

Fixtures live in `web/src/lib/mock/` and implement the same functions as live mode.

| # | Rule |
|---|---|
| 1 | Typed against `types.ts`: every fixture is annotated with its read-model type so drift fails the build |
| 2 | Satisfy the oracle: S1-S7 produce exactly the verdicts, findings (rule, code, severity, subject, key) and run statuses in [findings-rules.md section 7](../architecture/findings-rules.md#7-scenario-catalogue-and-test-oracle) |
| 3 | Internally consistent: `RunSummary` fields equal values derived from the matching `RunDetail` (step counts, finding counts, `top_finding`, `chain`, `tools`, `status`); `finding_ids` on hops and steps resolve to `findings`; `HopDetail`/`StepDetail` agree with `HopSummary`/`StepSummary`; `removed_scopes = held - delegated`, `added_scopes = delegated - held`; `StepDetail.explanation` follows the Claimed / Verified / Record pattern |
| 4 | Derived lists are computed, not copied: `RunsPage.counts` is computed from the run list |
| 5 | Include a few clean filler runs (all `verified`, no findings), and **one running run** (`status = running`, `settled = false`, `ended_at = null`, `duration_ms = null`) to exercise the live strip and polling |
| 6 | Cover UI states: one run with a telemetry gap, one orphan run (`orphan = true`), one hop with `received_at = null` and `context = missing`. These may be extra fixtures or variants of filler runs and must not change the S1-S7 oracle runs (**Proposed**) |
| 7 | Synthetic only: invented names (`demo-operator`, `acme-support`), ids as random hex of the correct length (`trace_id` 32 hex, `hop_id` and `step_id` 16 hex, `fp_` + 20 hex, `u_` + 12 hex, `fnd_` + 12 hex); no real emails, tokens, keys, URLs or customer data; key `prefix` values are fake |
| 8 | Deterministic: fixed absolute timestamps (6 Dec 2026, UTC; the UI shows no relative times); ids derived from a seed string by a hash (`lib/mock/ids.ts`), so they look random and never change between builds |
| 9 | S1 uses the exact wording from the domain model and findings docs for titles, explanations and summary |
| 10 | A fixture test (unit) asserts rule 2 and rule 3 on every run |

## 11. Switching the prototype to live mode (Round 3 checklist)

1. Confirm the API exposes every endpoint in section 2 and publishes `/openapi.json` (ADR-0011).
2. Run `openapi-typescript` against it; replace the hand-written bodies of `types.ts` with aliases to generated types; fix compile errors; commit the generated file.
3. Add the CI drift check (section 9).
4. Implement the `live` branch of each function in `client.ts`: base URL from `CHAINSIGHT_API_URL`, cookie forwarded from the incoming request, `Problem` -> `ApiError` (section 7).
5. Implement the BFF route handler `/api/cs/[...path]`: allow-list `/api/v1` paths, forward method, body and cookie, enforce Origin and CSRF header for non-GET, pass through status and problem body. Verify route-handler APIs against the Next.js 16 docs.
6. Build `/login`, logout, and the 401 redirect (ADR-0016); keep the cookie HttpOnly. **Done.**
7. Mark the data functions uncached (section 5) and verify with the Next.js 16 docs how fetch caching is opted out.
8. Add the polling hook (section 5): visibility-aware, 3 s, stops on settle. **Done** (`LiveRefresh`, section 5).
9. Enable cursor "Load more" and the mutations (create/revoke key, settings). Mutations **done** (section 2).
10. **Done.** Hide the "Prototype synthetic data" badge when `CHAINSIGHT_API_MODE=live` (still shown for demo data via the API's project flag if needed).
11. Seed the backend with S1-S7 via the demo suite and compare live responses with the mock fixtures (same findings, verdicts, statuses). The [demo agents](../../demo/README.md) now produce S1-S7, and CI checks their stored findings, verdicts and statuses against the catalogue, in the database and on screen; comparing the live responses with the fixtures field by field is still open. `server/scripts/seed_dev.py` seeds the same runs from hand-built events.
12. Set `CHAINSIGHT_API_MODE=live` and `CHAINSIGHT_API_URL`; restart; walk the journey (Runs -> Run -> Hop -> Verification -> Permissions -> Export) and run the accessibility checks in [ui-spec.md section 9](ui-spec.md#9-accessibility-wcag-21-aa). `npm run test:e2e:live` automates part of this walk (setup, S1 to S7, drawers, permissions, export); CI runs it on the compose stack.
13. Remove or keep the mock layer behind the mode switch for demos and tests. **Kept:** the demo, and `web/e2e` (`npm run test:e2e`), which checks sign-in, the `next` redirect rules, sign-out, the run journey and the demo's answers to every form in mock mode. Live mode is still checked by hand against a local API.

## Open questions

| # | Question | Proposed answer |
|---|---|---|
| Q1 | Endpoints missing from `types.ts` comments: setup, settings, key mutations, revoke | **Resolved:** the paths in section 2, as the API serves them |
| Q2 | Where do the sensitive-scope patterns and ruleset version for the UI come from? | **Resolved:** `getSettings` returns `ProjectSettings`, which now carries a read-only `ruleset_version`. Earlier alternative: add `sensitive_scopes` to `PermissionsReport` |
| Q3 | Permissions cards list findings that belong to no run; how to link them? | **Resolved:** `AgentPermissions.findings[]` lists run-level findings, each with its `trace_id` |
| Q4 | `RunSummary` has no per-hop data for the runs-list break marker | **Resolved:** `RunSummary.flagged_hop` (`from_agent`, `to_agent`, `reason`) |
| Q5 | Should the page re-poll a settled run to catch re-opening? | No in v1 |
| Q6 | CSRF header name and whether the API also checks `Origin` | `X-ChainSight-CSRF`, check in both |
| Q7 | Export delivered as blob in JS or server `Content-Disposition` link | Server link in live mode |
| Q8 | Rate limits for polling (3 s per open run tab) | Revisit with API workstream |
