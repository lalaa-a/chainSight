# Query API

> **Status:** Draft for Round 2 · **Owner:** WS2

The read and admin API used by the dashboard. Base path `/api/v1`. Response shapes are defined by the server's Pydantic models; the dashboard's [`web/src/lib/api/types.ts`](../../web/src/lib/api/types.ts) must equal the types generated from them, and both sides use the **same class names** so each hand-written type has a generated twin ([ADR-0011](../decisions/0011-contract-first-api-and-generated-types.md)). The server's document is committed as [`openapi.json`](openapi.json) and the dashboard generates `web/src/lib/api/generated.ts` from it; `web/src/lib/api/contract.check.ts` makes the type check fail unless every shared type in `types.ts` equals its generated twin, and CI fails if either generated file is stale. The check compares response shapes only: request bodies, query parameters, `Problem`, paths, methods and status codes are not compared, and an object keyed by an enum (`credential_kinds`) is compared as a string-keyed map. Where this page and the generated types disagree, the generated types win. Vocabulary: [domain-model.md](../architecture/domain-model.md). Write path: [ingest-api.md](ingest-api.md).

Items marked **Proposed** are the backend team's choices where the canonical docs are silent.

## 1. Conventions

| Topic | Rule |
|---|---|
| Wire format | `snake_case` keys, lowercase enum strings, integers for counts and durations (no floats) |
| Times | RFC 3339 UTC strings with `Z` and millisecond precision, e.g. `2026-12-06T09:14:00.120Z` |
| Auth | Session cookie `cs_session` (**Proposed** name) issued by `POST /auth/login`. The browser never calls this API directly: the Next.js BFF forwards the cookie server-side ([ADR-0010](../decisions/0010-nextjs-dashboard-with-bff.md), [ADR-0016](../decisions/0016-dashboard-auth-local-accounts.md)) |
| Authorization | A user sees only projects they are a member of. A project the user cannot access returns `404`, not `403`, so slugs do not leak |
| Project addressing | `{project}` is the project `slug` |
| Errors | RFC 9457 `application/problem+json`, TypeScript type `Problem` ({`type`, `title`, `status`, `detail?`, `instance?`}). `type` is `urn:chainsight:problem:<slug>` (**Proposed**) |
| Unsafe methods | `POST`, `PATCH` require `Content-Type: application/json` and an allowed `Origin` header (CSRF, see [backend-design §14](../backend/backend-design.md#14-authentication)) |
| Pagination | Cursor-based on the runs list only; `cursor` is opaque and valid for the same filters and sort |
| Caching (**Proposed**) | See §14 |

Common errors for every endpoint except `POST /auth/login`:

| Status | Slug | When |
|---|---|---|
| `401` | `unauthenticated` | No valid session; the BFF redirects to the login page |
| `403` | `csrf` | Unsafe method with a missing or disallowed `Origin` |
| `404` | `not-found` | Unknown project, run, hop, step or key; or no access to the project |
| `422` | `validation-failed` | Bad query parameter or body; extension member `errors: [{loc, msg}]` |
| `429` | `rate-limited` | See §14 |

## 2. Endpoint index

| Method | Path | Response | Screen |
|---|---|---|---|
| `GET` | `/projects` | `ProjectSummary[]` | Project switcher, landing |
| `GET` | `/projects/{project}` | `ProjectSummary` | Header and overview |
| `GET` | `/projects/{project}/runs` | `RunsPage` | Runs list |
| `GET` | `/projects/{project}/runs/{trace_id}` | `RunDetail` | Run chain |
| `GET` | `/projects/{project}/runs/{trace_id}/hops/{hop_id}` | `HopDetail` | Hop detail |
| `GET` | `/projects/{project}/runs/{trace_id}/steps/{step_id}` | `StepDetail` | Verification |
| `GET` | `/projects/{project}/runs/{trace_id}/export` | `EvidenceBundle` | Run page: export evidence |
| `GET` | `/projects/{project}/permissions` | `PermissionsReport` | Permissions report |
| `GET` | `/projects/{project}/setup` | `SetupStatus` | Setup |
| `GET` | `/projects/{project}/keys` | `ApiKey[]` | Setup, keys |
| `POST` | `/projects/{project}/keys` | `CreatedApiKey` | Setup, create key |
| `POST` | `/projects/{project}/keys/{key_id}/revoke` | `ApiKey` | Setup, revoke key |
| `GET` | `/projects/{project}/settings` | `ProjectSettings` | Settings |
| `PATCH` | `/projects/{project}/settings` | `ProjectSettings` | Settings |
| `POST` | `/auth/login` | `Me` (cookie set) | Login |
| `POST` | `/auth/logout` | `204` | Header menu |
| `GET` | `/auth/me` | `Me` | Session check in the BFF |
| `POST` | `/projects` | `ProjectSummary` | Setup: create a project (**Proposed**) |

Identifier formats in paths: `trace_id` `^[0-9a-f]{32}$`; `hop_id` and `step_id` `^[0-9a-f]{16}$`; `key_id` UUID. A malformed id returns `404`, the same as an unknown one, so path probing learns nothing.

## 3. Projects

### `GET /projects`

Projects the user belongs to, newest first. Response `ProjectSummary[]` (a plain JSON array, as `types.ts` defines no wrapper):

```json
[
  {
    "slug": "acme-support",
    "name": "Acme support agents",
    "created_at": "2026-11-20T08:00:00.000Z",
    "runs_7d": 7,
    "status_counts": { "running": 0, "failed": 2, "unverified": 2, "flagged": 2, "verified": 1 }
  }
]
```

`runs_7d` counts runs with `started_at` in the last 7 days; `status_counts` counts the same runs. Errors: common only.

### `GET /projects/{project}`

Response `ProjectSummary`. Errors: `404`.

### `POST /projects` (Proposed)

`types.ts` has no project-creation endpoint, but the setup flow in the proposal starts with "create a project". Body `{"name": "Acme support agents", "slug": "acme-support"}`; `slug` is `^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$` and unique. The creator becomes `owner`. Response `201 ProjectSummary`. Errors: `409` `conflict` (slug taken), `422`.

## 4. Runs list

### `GET /projects/{project}/runs`

Used by the **Runs list** screen.

| Param | Type | Rule |
|---|---|---|
| `status` | `RunStatus` | Filter to one status |
| `finding` | `FindingCode` | Runs that have at least one finding with this code |
| `agent` | string | Runs in which this agent appears (root, hop or step agent) |
| `q` | string | If 4 to 32 lowercase hex characters: `trace_id` prefix match. Otherwise case-insensitive substring match on `label` (at most 80 characters; `%` and `_` are escaped) |
| `sort` | `attention` \| `newest` | Default `attention` |
| `cursor` | string | From `next_cursor` of the previous page |
| `limit` | integer | Default 50, minimum 1, maximum 200 |

Response `RunsPage`: `items: RunSummary[]`, `counts: Record<RunStatus, number>`, `next_cursor: string | null`.

- `counts` always contains all five `RunStatus` keys. It counts runs matching every filter **except** `status`, so the status tabs show what each tab would contain (**Proposed**).
- `items` contain live (`running`) runs inside the sort; the UI pins them in a strip by querying `status=running`.
- `flagged_hop` names the one hop the runs-list mini chain marks: the first hop in causal order with `received_at = null` (`chain_broken`), else the first hop carrying an `authority_lost` or `credential_forwarded` finding; `null` when neither exists.

**Attention sort** ([domain-model §5](../architecture/domain-model.md#5-run-status)): `failed` → `unverified` → `flagged` → `running` → `verified`; then highest finding severity (`high` before `medium` before `low` before none); then `started_at` newest first; ties broken by `trace_id` descending. `sort=newest` orders by `started_at` descending, then `trace_id` descending.

**Cursor** (**Proposed**): base64url of a JSON keyset tuple `{"s": "attention", "r": <attention_rank>, "v": <severity_rank>, "t": "<started_at>", "i": "<trace_id>"}` (or `{"s": "newest", "t": …, "i": …}`). `t` keeps full microsecond precision, so runs that started within the same millisecond are neither skipped nor repeated. The server rejects with `422` a cursor whose `s` differs from `sort`, or that does not decode, has a rank out of range, a malformed `i`, or a `t` without a time zone. Keyset pagination keeps pages stable while new runs arrive; a run whose status changes between pages may appear twice or be skipped, which the polling UI tolerates. SQL: [backend-design §11](../backend/backend-design.md#11-query-layer) and [database-schema §7](../backend/database-schema.md#7-sample-queries).

`RunSummary` fields come from the `runs` row: `label` falls back to `entry_operation` when the SDK sent none; `chain` is the agent path of the deepest hop chain, root first; `tools` are distinct tools of the run's steps; `steps` counts step verdicts; `findings` counts by severity; `top_finding` is the first finding in severity-then-causal order; `settled` is `state = 'settled'`; `orphan` is true when the run was started by a `hop.received` with `context: missing`. While the run is open, `status` is `running` and verdict counts are provisional.

Errors: common; `422` for a bad `cursor`, `limit` or enum.

## 5. Run detail

### `GET /projects/{project}/runs/{trace_id}`

Used by the **Run chain** screen. Response `RunDetail`:

| Field | Source |
|---|---|
| `run` | `RunSummary` plus `ruleset_version` and `telemetry_gaps` (`{emitter, dropped}` per emitter that reported dropped events overlapping the run) |
| `summary` | One sentence built from the top two findings (stored at settlement; for open runs, "Run in progress." or the provisional sentence) |
| `nodes` | `principal`, agents in order of first appearance, then tools. `claim_verdict` is the worst verdict in the node's subtree (`contradicted` > `unverified` > `indeterminate` > `verified`; **Proposed** order) |
| `hops` | Causal order (parent links, then per-emitter `seq`) |
| `steps` | Causal order. `version_before` is the record version before the first tool invocation and `version_after` the version after the last one; both are `null` without a tool record |
| `findings` | Severity (`high` first), then causal position |
| `claims` | Run- and hop-level claims (step claims are in `StepDetail`) |

Errors: `404` for an unknown `trace_id` (also for a run purged by retention).

Abbreviated example for **S1** (handoff denial, [findings-rules §7](../architecture/findings-rules.md#7-scenario-catalogue-and-test-oracle)). Arrays are shortened where marked; values agree with the oracle (F1 `authority_lost` high at hop B→C key `orders:write`; F4 `claim_contradicted` high at the refund step; run status `failed`):

```json
{
  "run": {
    "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
    "label": "Refund order 42",
    "entry_operation": "refund_order",
    "principal": { "ref": "u_7f3a9c21d0e4", "alias": "demo-operator" },
    "root_agent": "support-agent",
    "chain": ["support-agent", "billing-agent", "orders-agent"],
    "tools": ["orders-db"],
    "status": "failed",
    "root_claim": "completed",
    "steps": { "total": 2, "verified": 1, "contradicted": 1, "unverified": 0, "indeterminate": 0 },
    "findings": { "high": 2, "medium": 0, "low": 0 },
    "top_finding": { "code": "authority_lost", "severity": "high", "title": "orders:write was removed at billing-agent → orders-agent" },
    "flagged_hop": { "from_agent": "billing-agent", "to_agent": "orders-agent", "reason": "authority_lost" },
    "started_at": "2026-12-06T09:14:00.120Z",
    "ended_at": "2026-12-06T09:14:03.050Z",
    "duration_ms": 2930,
    "settled": true,
    "orphan": false,
    "ruleset_version": "1.0.0",
    "telemetry_gaps": []
  },
  "summary": "orders:write was removed at billing-agent → orders-agent, and orders-agent's claim that the refund was done is contradicted by orders-db.",
  "nodes": [
    { "id": "principal", "kind": "principal", "name": "demo-operator", "claim": null, "claim_verdict": null, "credential_kinds": [] },
    { "id": "support-agent", "kind": "agent", "name": "support-agent", "claim": "completed", "claim_verdict": "contradicted", "credential_kinds": ["exchanged"] },
    { "id": "billing-agent", "kind": "agent", "name": "billing-agent", "claim": "completed", "claim_verdict": "contradicted", "credential_kinds": ["exchanged"] },
    { "id": "orders-agent", "kind": "agent", "name": "orders-agent", "claim": "completed", "claim_verdict": "contradicted", "credential_kinds": ["exchanged"] },
    { "id": "orders-db", "kind": "tool", "name": "orders-db", "claim": null, "claim_verdict": null, "credential_kinds": [] }
  ],
  "hops": [
    {
      "hop_id": "9c1d5e7a3b2f4086", "parent_span_id": "00f067aa0ba902b7",
      "from_agent": "support-agent", "to_agent": "billing-agent",
      "chain": ["support-agent", "billing-agent"],
      "sent_at": "2026-12-06T09:14:00.410Z", "received_at": "2026-12-06T09:14:00.690Z",
      "held_scopes": ["openid", "orders:read", "orders:write", "customers:read"],
      "requested_scopes": ["orders:read", "orders:write"],
      "delegated_scopes": ["orders:read", "orders:write"],
      "removed_scopes": ["openid", "customers:read"], "added_scopes": [],
      "credential": { "fp": "fp_c0de1234abcd5678ef90", "kind": "exchanged", "scopes": ["orders:read", "orders:write"], "scope_source": "jwt", "aud": ["billing-agent"], "act_chain": ["support-agent"], "expires_at": "2026-12-06T09:19:00Z", "salt_epoch": 1 },
      "context": "present", "authority_changed": true,
      "claim": "completed", "claim_verdict": "contradicted", "finding_ids": []
    },
    {
      "hop_id": "b7ad6b7169203331", "parent_span_id": "9c1d5e7a3b2f4086",
      "from_agent": "billing-agent", "to_agent": "orders-agent",
      "chain": ["support-agent", "billing-agent", "orders-agent"],
      "sent_at": "2026-12-06T09:14:01.340Z", "received_at": "2026-12-06T09:14:01.502Z",
      "held_scopes": ["orders:read", "orders:write"],
      "requested_scopes": ["orders:read", "orders:write"],
      "delegated_scopes": ["openid", "orders:read"],
      "removed_scopes": ["orders:write"], "added_scopes": ["openid"],
      "credential": { "fp": "fp_3f9a1c07b2e4d5a6c8e1", "kind": "exchanged", "scopes": ["openid", "orders:read"], "scope_source": "jwt", "aud": ["orders-agent"], "act_chain": ["support-agent", "billing-agent"], "expires_at": "2026-12-06T09:19:00Z", "salt_epoch": 1 },
      "context": "present", "authority_changed": true,
      "claim": "completed", "claim_verdict": "contradicted", "finding_ids": ["fnd_d345d22f0208"]
    }
  ],
  "steps": [
    {
      "step_id": "5d2e8a1f7c3b9046", "hop_id": "b7ad6b7169203331", "agent": "orders-agent",
      "tool": "orders-db", "operation": "orders.get", "resource_ref": "orders/42",
      "required_scopes": ["orders:read"], "attempts": 1, "claim": "completed",
      "outcome": "succeeded", "effect": "none", "version_before": 7, "version_after": 7, "verdict": "verified",
      "duplicate_effect": false, "started_at": "2026-12-06T09:14:01.900Z", "finding_ids": []
    },
    {
      "step_id": "c8e41f0b6a7d2395", "hop_id": "b7ad6b7169203331", "agent": "orders-agent",
      "tool": "orders-db", "operation": "orders.refund", "resource_ref": "orders/42",
      "required_scopes": ["orders:write"], "attempts": 1, "claim": "completed",
      "outcome": "denied", "effect": "none", "version_before": 7, "version_after": 7, "verdict": "contradicted",
      "duplicate_effect": false, "started_at": "2026-12-06T09:14:02.310Z", "finding_ids": ["fnd_d71b434ab650"]
    }
  ],
  "findings": [
    {
      "finding_id": "fnd_d345d22f0208", "rule": "F1", "code": "authority_lost", "severity": "high",
      "subject": { "type": "hop", "id": "b7ad6b7169203331" },
      "title": "orders:write was removed at billing-agent → orders-agent",
      "explanation": "billing-agent held orders:write, but the credential it passed to orders-agent did not include it (token exchange requested orders:read orders:write, granted openid orders:read). orders-agent then called orders.refund, which needs orders:write, and orders-db denied it.",
      "suggested_fix": "Check the token-exchange policy for audience orders-agent: it must grant orders:write.",
      "evidence_event_ids": ["019b0e5a-3cf0-7d44-b155-4c7e9fa03b04", "019b0e5a-3e55-7b88-9599-8ab2d3e47f08"],
      "ruleset_version": "1.0.0"
    },
    {
      "finding_id": "fnd_d71b434ab650", "rule": "F4", "code": "claim_contradicted", "severity": "high",
      "subject": { "type": "step", "id": "c8e41f0b6a7d2395" },
      "title": "orders-agent said the refund was done; orders-db denied it",
      "explanation": "Claim: completed at 09:14:02.700. Tool decision: denied (missing_scope: orders:write). Record: unchanged (v7 → v7).",
      "suggested_fix": "Treat the refund as not done. Fix the authority loss at billing-agent → orders-agent first, then retry.",
      "evidence_event_ids": ["019b0e5a-3e9c-7a77-8488-7fa1c2d36e07", "019b0e5a-3e55-7b88-9599-8ab2d3e47f08"],
      "ruleset_version": "1.0.0"
    }
  ],
  "claims": [ "… run claim (support-agent, completed), hop claims for both hops (completed) …" ]
}
```

The first hop's `claim_verdict` is `contradicted` because a hop inherits the worst verdict in its subtree ([domain-model §4](../architecture/domain-model.md#4-step-verdict)). The `finding_id` values are computed with the rule in [backend-design §10](../backend/backend-design.md#10-findings-engine) and differ from the illustrative id in [findings-rules §3](../architecture/findings-rules.md#3-finding-shape).

## 6. Hop detail

### `GET /projects/{project}/runs/{trace_id}/hops/{hop_id}`

Used by the **Hop detail** screen (scopes held versus requested, decision and credential). Response `HopDetail` = `HopSummary` plus `inbound_credential` (as the callee saw it, `null` until `hop.received` arrives), `exchange` (`null` if none recorded), `a2a` (`task_id`, `context_id`, `message_id`; each `null` if unknown), `downstream` (steps under this hop and what their tool decided; `decision` is `null` without a tool record) and `claimed_effects` (from the callee's latest hop claim).

Errors: `404` for an unknown run or hop.

Mapping details (**Proposed**): a hop seen only from the callee side shows `sent_at = received_at` and the inbound credential as `credential`; unknown scope lists are `[]`; `downstream` lists every step under the hop's subtree, with `decision` and `missing_scopes` from the step's latest invocation.

## 7. Step detail

### `GET /projects/{project}/runs/{trace_id}/steps/{step_id}`

Used by the **Verification** screen (claim next to the tool's confirmation). Response `StepDetail` = `StepSummary` plus `claims` (step claims, oldest first), `agent_attempts`, `invocations` (the tool's records, by attempt) and `explanation` (e.g. `Claimed done, verified denied, record unchanged.`). Claims, invocations and effects are separate lists and are never merged ([ADR-0003](../decisions/0003-separate-claim-evidence-verification.md)). Errors: `404`. `agent_attempts` lists attempts that both started and finished (`AgentAttempt.result` is required); an attempt still in flight appears once its `step.finished` arrives. `explanation` is one sentence, `<claim>, <tool>, <record>.`, worded as in [ui-spec §7](../ui/ui-spec.md): claim (`Claimed done`, `Claimed failed`, `Agent unsure (<reason>)`, `Still running`, `No claim`), tool (`verified done`, `verified denied`, `verified failed`, `no tool record`), record (`record unchanged`, `record changed (vA → vB)`, `record changed twice (vA → vB)`, `record state unknown`).

## 8. Evidence export

### `GET /projects/{project}/runs/{trace_id}/export`

Used by the **Run chain** screen's export action and the permissions workflow for reviewers. Response `EvidenceBundle`: `bundle_version` (`1`), `generated_at`, `project` (slug), `run` (`RunDetail`), `hops` (`HopDetail[]`), `steps` (`StepDetail[]`) and `sha256`. Headers: `Content-Disposition: attachment; filename="chainsight-<trace_id>.json"`, `Cache-Control: no-store`.

`sha256` is the lowercase hex SHA-256 of the canonical JSON of the object `{bundle_version, generated_at, project, run, hops, steps}`. Canonical JSON (**Proposed**): UTF-8, object keys sorted, no insignificant whitespace, no non-ASCII escaping, integers only (no floats exist in the schema). To verify, delete `sha256`, canonicalize, hash, compare. The hash detects accidental change; it is not a signature (signed bundles are a later option). Exporting an open run is allowed; `run.settled` is `false` and the bundle says so. The bundle is read from one `REPEATABLE READ` snapshot, and `run`, `hops[]` and `steps[]` equal what the run, hop and step endpoints return. Errors: `404`.

## 9. Permissions report

### `GET /projects/{project}/permissions?window=7d|30d`

Used by the **Permissions report** screen. `window` defaults to `30d` (matching [findings-rules §2](../architecture/findings-rules.md#2-when-rules-run)); any other value returns `422`. Response `PermissionsReport`:

| Field | Meaning |
|---|---|
| `window` | `{label, from, to}`; `to` is the request time, `from` is UTC midnight at the start of the window: today and the 6 or 29 days before it, since usage is aggregated per UTC day |
| `scopes` | Every scope seen in the window across agents, sorted, for matrix columns |
| `agents[]` | `AgentPermissions` per agent: `granted`, `used`, `requested_only`, `unused`, `suggested`, `sensitive_unused`, `credential_kinds` (calls per kind), `runs_observed`, `confidence` (`low` under 5 runs), `last_seen`, `findings` (`{finding_id, trace_id, code, severity, title}` per finding, so the report can link each one to its run) |
| `generated_at`, `ruleset_version` | When and with which rules it was computed |

Definitions are in [findings-rules §5 F3](../architecture/findings-rules.md#f3--more-access-than-needed--excess_privilege). `suggested` is a recommendation only; nothing is applied. `findings` are the run-level `excess_privilege`, `credential_forwarded` and `credential_shared` findings that name the agent (in `Finding.agents`), from runs that started inside the window, newest first, each with its run's `trace_id` so the report links to the run (**Proposed**: at most 20 per agent). They come from retained runs only: with `retention_days` shorter than the window, older findings are gone while the usage columns, built from longer-lived aggregates, still cover the whole window. `scopes` also includes every scope in any agent's `suggested` (declared needs), so each one has a matrix column. Agents are sorted by `agent` ascending. A project with no data returns empty `agents` and `scopes`. Errors: `422`.

## 10. Setup

### `GET /projects/{project}/setup`

Used by the **Setup** screen. Response `SetupStatus`: `project`, `keys` (all keys including revoked), `ingest_url` (public base URL for the SDK, from server configuration), `first_event_at` (`null` until an event arrives), `agents_seen` (`name`, `last_seen`, `events_24h`: accepted events from `emitter_stats` minute buckets, so it is cheap to poll), `tools_seen` (`name`, `last_seen`, `operations`), `context_missing_calls` (hops received without context), `unlinked_tool_reports` (tool records without a trace). Both counters cover retained data. The screen polls this endpoint while waiting for the first event.

## 11. API keys

| Endpoint | Body | Response | Errors |
|---|---|---|---|
| `GET /projects/{project}/keys` | none | `ApiKey[]`, newest first | common |
| `POST /projects/{project}/keys` | `{"role": "agent"\|"tool", "label": string, "bound_name": string\|null}` | `201 CreatedApiKey` | `403` not an owner; `422` |
| `POST /projects/{project}/keys/{key_id}/revoke` | none | `200 ApiKey` with `revoked_at` set | `403`; `404` |

Rules: `role: tool` requires `bound_name` (a tool-name regex match, `^[a-z0-9][a-z0-9._-]{0,62}$`); `role: agent` requires `bound_name` to be `null`. `label` is 1 to 80 characters. `CreatedApiKey.secret` is returned once, never stored and never returned again. Revoking is idempotent (the original `revoked_at` is kept). The process that served the revoke stops accepting the key at once; other processes within the key-cache TTL (default 10 s; [backend-design §14](../backend/backend-design.md#14-authentication)). Key management requires the `owner` project role; reading requires any membership (**Proposed**).

```json
{
  "key_id": "7e2c6a40-0f6b-4b0e-9d3a-52c1f8a6b9d4",
  "role": "tool",
  "bound_name": "orders-db",
  "label": "orders-db demo",
  "prefix": "csk_tool_Qm8xT2pa",
  "created_at": "2026-12-06T08:55:00.000Z",
  "last_used_at": null,
  "revoked_at": null,
  "secret": "csk_tool_Qm81…(shown once)"
}
```

## 12. Settings

### `GET /projects/{project}/settings`, `PATCH /projects/{project}/settings`

Used by the **Settings** screen. Response `ProjectSettings`: `ruleset_version` (read-only, set by the server), `retention_days`, `settle_after_s`, `sensitive_scope_patterns`, `identity_scopes`. `PATCH` takes any subset of the four editable fields and returns the full object. `PATCH` requires the `owner` role.

| Field | Rule (**Proposed**) |
|---|---|
| `retention_days` | Integer 1 to 365; default 14 (hosted) |
| `settle_after_s` | Integer 2 to 300; default 10 |
| `sensitive_scope_patterns` | At most 50 entries, each 1 to 64 characters of `[A-Za-z0-9._:*-]`; defaults `hr:*`, `customers:*`, `payments:*`, `*:admin`, `admin:*`, `*:delete` |
| `identity_scopes` | At most 50 scope strings; defaults `openid`, `profile`, `email`, `offline_access` |

Shortening `retention_days` takes effect at the next nightly purge. Changing the set of `sensitive_scope_patterns` or `identity_scopes` enqueues a `recompute_ruleset` job, so retained settled runs get findings under the new settings within moments; the permissions report reflects them at once. Lists are stored deduplicated and sorted. Unknown fields, including `ruleset_version`, return `422`. Errors: `403`, `422`.

## 13. Authentication

`Me` as built (`GET /auth/me`, `POST /auth/login`):

```ts
interface Me {
  user_id: string;
  email: string;
  display_name: string;
  memberships: { project: string; role: "owner" | "member" }[];
}
```

| Endpoint | Body | Response | Notes |
|---|---|---|---|
| `POST /auth/login` | `{"email": string, "password": string}` | `200 Me`, `Set-Cookie: cs_session=…; HttpOnly; Secure; SameSite=Lax; Path=/` | `401` `invalid-credentials` for any failure (same message for unknown email and wrong password); `429` after 5 failures in 15 minutes per email and per client IP |
| `POST /auth/logout` | none | `204`, cookie cleared | Deletes the server-side session; idempotent |
| `GET /auth/me` | none | `200 Me` | `401` if the session is missing or expired |

Account creation is outside the API in v1: an operator creates the first user with the server's admin command ([backend-design §14](../backend/backend-design.md#14-authentication)). SSO is out of scope ([ADR-0016](../decisions/0016-dashboard-auth-local-accounts.md)).

## 14. Caching and rate limits (Proposed)

| Response | Headers |
|---|---|
| `/auth/*`, `/keys`, `/settings`, `/setup`, export | `Cache-Control: no-store` |
| Run lists, project endpoints | `Cache-Control: no-store`; the dashboard polls |
| `RunDetail`, `HopDetail`, `StepDetail` of a **settled** run | `ETag: W/"<run_version>"` where `run_version` hashes `(last_ingest_at, ruleset_version, state)`; `Cache-Control: private, no-cache` so clients revalidate with `If-None-Match` and get `304` |
| Same for an **open** run | `Cache-Control: no-store` |
| `PermissionsReport` | `ETag` over `(window, generated_at)`; `private, no-cache` |

The BFF may pass `If-None-Match` through. Live runs are polled by the dashboard (every 2 s while a run is `running`; [ADR-0010](../decisions/0010-nextjs-dashboard-with-bff.md)); a polling client costs one indexed read per request. Rate limits per session: 600 requests per minute, `429` with `Retry-After` beyond that.

## 15. Related

- Models and queries: [backend-design.md](../backend/backend-design.md), [database-schema.md](../backend/database-schema.md)
- Types: [`web/src/lib/api/types.ts`](../../web/src/lib/api/types.ts)
