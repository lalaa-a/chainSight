# Ingest API

> **Status:** Draft for Round 2 · **Owner:** WS2

The write path used by the Agent SDK and the Tool SDK. Base path `/v1`. Vocabulary, identifiers and enums are canonical in [domain-model.md](../architecture/domain-model.md); credential objects in [context-propagation.md §6](../architecture/context-propagation.md#6-describing-a-credential). Read side: [query-api.md](query-api.md). Server design: [backend-design.md](../backend/backend-design.md).

Items marked **Proposed** are the backend team's choices where the canonical docs are silent; they are open for review.

## 1. Endpoints

| Method | Path | Key role | Purpose |
|---|---|---|---|
| `POST` | `/v1/events` | agent or tool | Send a batch of events |
| `PUT` | `/v1/tools/{tool}/manifest` | tool, bound to `{tool}` | Publish the operations a tool declares |
| `GET` | `/v1/sdk/config` | agent or tool | Fetch the fingerprint salt, limits and flush hints |

All bodies are JSON (`Content-Type: application/json`). `POST /v1/events` may be gzip-compressed (`Content-Encoding: gzip`). Wire format is `snake_case`, lowercase enum strings, RFC 3339 UTC timestamps ([ADR-0011](../decisions/0011-contract-first-api-and-generated-types.md)).

## 2. Authentication and authorization

```http
Authorization: Bearer csk_agent_7Hq2…        # agent role
Authorization: Bearer csk_tool_Qm81…         # tool role, bound to one tool
```

| Property | Rule |
|---|---|
| Format | `csk_agent_<32 base62>` or `csk_tool_<32 base62>`; shown once at creation; stored as SHA-256 hash plus a display prefix, the role prefix and the first 8 secret characters (`csk_agent_7Hq2b9Xa`) ([ADR-0006](../decisions/0006-role-scoped-ingest-keys.md)) |
| Project | A key belongs to exactly one project; `project_id` is never sent by the client |
| Role `agent` | May send the seven agent event types below. `emitter.kind` must be `agent` |
| Role `tool` | May send `tool.report` only, and may `PUT` the manifest of its bound tool only. `emitter.kind` must be `tool` and `emitter.name` must equal the key's `bound_name` |
| Revoked or unknown key | `401` |

| Event type | Agent key | Tool key |
|---|---|---|
| `run.started`, `hop.sent`, `hop.received`, `credential.exchanged`, `step.started`, `step.finished`, `claim.reported` | yes | **no** |
| `tool.report` | **no** | yes |
| `PUT /v1/tools/{tool}/manifest` | no | yes, own tool only |
| `GET /v1/sdk/config` | yes | yes |

Role mismatch behaviour (the architecture sequence in [diagrams.md §4](../architecture/diagrams.md#4-ingest-settlement-and-findings) says "403 for those events, others accepted"):

| Batch content | Response |
|---|---|
| Every event is forbidden for the key | `403` problem, nothing stored |
| Some events forbidden | `202`; forbidden ones appear in `rejected` with `reason` `forbidden_event_type` or `emitter_mismatch` (**Proposed**) |

Agent names are self-declared by the agent key (an agent key is per project, not per agent). Only tool identity is enforced by the key; this is the trust boundary of invariant 3 in the domain model.

## 3. Event envelope

Every event, regardless of `type`:

| Field | Type | Rule |
|---|---|---|
| `event_id` | string | UUIDv7 (version nibble `7`); the idempotency key |
| `schema_version` | integer | `1` |
| `type` | string | One of the eight types in §4 |
| `trace_id` | string or null | 32 lowercase hex, not all zeros. `null` only for a `tool.report` whose `data.context` is `missing` |
| `span_id` | string | 16 lowercase hex: `hop_id` for hop events, `step_id` for step events, the run's root span for `run.started`. For `claim.reported` and `credential.exchanged` it is the span of the subject or hop. For `tool.report` it is the `invocation_id` (**Proposed**) |
| `parent_span_id` | string or null | 16 lowercase hex or null. `hop.sent`: enclosing hop or the run's root span. `step.started`: enclosing `hop_id` (the run root span when the root agent calls the tool). `tool.report`: the `step_id` (null if missing) |
| `emitter` | object | `{kind, name, sdk, instance_id}` |
| `occurred_at` | string | RFC 3339 UTC with `Z` and millisecond precision, e.g. `2026-12-06T09:14:03.218Z` |
| `seq` | integer | Starts at 1 per emitter instance and increases by 1 per event the SDK creates (gaps mean dropped events) |
| `data` | object | Type-specific, see §4 |

`emitter` fields: `kind` (`agent` or `tool`), `name` (agent or tool name), `sdk` (e.g. `chainsight-python/0.1.0`), `instance_id` (process-unique string chosen by the SDK).

## 4. Event types and `data`

`?` marks optional fields; optional fields may be omitted or `null`. `credential` is the object below.

```json
{
  "fp": "fp_3f9a1c07b2e4d5a6c8e1",
  "kind": "exchanged",
  "scopes": ["openid", "orders:read"],
  "scope_source": "jwt",
  "aud": ["orders-agent"],
  "act_chain": ["support-agent", "billing-agent"],
  "expires_at": "2026-12-06T10:15:00Z",
  "salt_epoch": 1
}
```

`kind` is a `CredentialKind` (`own`, `exchanged`, `forwarded`, `shared`, `unknown`); `scope_source` is `jwt`, `declared` or `unknown`; `expires_at` may be `null`. The server re-checks `forwarded` (fingerprint equals the caller's inbound fingerprint) and derives `shared` itself ([domain-model §6](../architecture/domain-model.md#6-authority-model)).

| `type` | Sent by | `data` fields |
|---|---|---|
| `run.started` | agent | `principal_ref`, `principal_alias?`, `entry_operation`, `label?`, `inbound_credential` |
| `hop.sent` | agent (caller) | `to_agent`, `chain`, `protocol` (`a2a`\|`http`), `a2a` {`message_id`, `context_id?`}, `held_scopes`, `requested_scopes`, `delegated_scopes`, `credential` (outbound) |
| `hop.received` | agent (callee) | `from_agent`, `chain`, `context` (`present`\|`missing`), `a2a` {`task_id`, `context_id`}, `inbound_credential` |
| `credential.exchanged` | agent | `hop_id?`, `method` (`rfc8693`\|`custom`), `audience`, `subject_fp`, `requested_scopes`, `granted_scopes`, `result_fp` |
| `step.started` | agent, per attempt | `tool`, `operation`, `resource_ref?`, `attempt`, `idempotency_key_hash?`, `credential` (outbound) |
| `step.finished` | agent, per attempt | `attempt`, `result` (`response`\|`timeout`\|`error`), `http_status?`, `duration_ms` |
| `claim.reported` | agent | `subject` {`type`: `run`\|`hop`\|`step`, `id`}, `status` (`ClaimStatus`), `reason_code?`, `claimed_effects` [{`tool`, `operation`, `resource_ref?`}] |
| `tool.report` | tool | `invocation_id`, `step_id`, `attempt`, `operation`, `caller` {`agent`, `chain`}, `context`, `credential` (inbound, as the tool saw it), `received_at`, `decision` {`result`, `reason_code`, `required_scopes`, `missing_scopes`}, `outcome`, `effect` {`kind`, `resource_ref`, `version_before`, `version_after`, `digest_after`}, `idempotency` {`key_hash`, `replayed`}, `duration_ms` |

Notes:

| Topic | Rule |
|---|---|
| `claim.reported` subject ids | `run`: the `trace_id`; `hop`: the `hop_id`; `step`: the `step_id` (**Proposed**: run subject id is the `trace_id`) |
| `claim.reported` envelope | `span_id` equals `subject.id` for hop and step claims; the run's root span for run claims |
| `hop.received` without context | `context` is `missing`, `from_agent` is `null`, `chain` is `[<own name>]`, and the event carries a fresh `trace_id` rooted at the callee. The server creates an orphan run ([context-propagation §5](../architecture/context-propagation.md#5-when-context-is-missing)) |
| `tool.report` without context | `context` is `missing`, `trace_id` is `null`, `step_id` is `null`, `caller` is `{agent: null, chain: []}`; counted in `unlinked_tool_reports`, never attached to a run |
| Step attempts | All attempts of one step share the `step_id`; `attempt` starts at 1 |
| Scope lists | Sets of strings; order is not significant |
| `effect` when `kind` is `none` | `version_before` may equal `version_after` (S1: 7 and 7); `digest_after` may be `null` |
| Raw credentials, prompts, payloads | Never present. Unknown fields are rejected, not dropped ([ADR-0013](../decisions/0013-metadata-only-privacy-model.md)) |

## 5. `POST /v1/events`

### Request

```http
POST /v1/events HTTP/1.1
Authorization: Bearer csk_agent_7Hq2…
Content-Type: application/json
Content-Encoding: gzip
X-ChainSight-Dropped: 0

{ "events": [ <event>, … ] }
```

| Item | Rule |
|---|---|
| Body | `{"events": [...]}`, 1 to 500 events |
| Size | At most 512 KB as sent, compressed or not (`413` above; an uncompressed body is therefore also capped at 512 KB); at most 4 MB after decompression (**Proposed**, zip-bomb guard); each event at most 16 KB serialized (**Proposed**) |
| `X-ChainSight-Dropped` | Optional non-negative integer: events the SDK dropped since its last successful batch. Recorded as a telemetry gap against the batch's emitter (first valid event's `emitter.name` and `instance_id`; **Proposed**: one batch carries one emitter instance). A value that is not a non-negative integer is ignored rather than failing the batch (**Proposed**, fail-open). A batch whose events are all duplicates is a retry of a committed batch, so its count is not added again; a batch whose events are all rejected records no count |
| Ordering | Not required. Events may arrive in any order, in any batch, and repeatedly |

### Response `202 Accepted`

```json
{
  "accepted": 7,
  "duplicates": 1,
  "rejected": [
    { "index": 3, "event_id": "019b0e5a-3c70-7d52-9a10-6e0f3b8a1c24", "reason": "unknown field: data.prompt" }
  ]
}
```

| Field | Meaning |
|---|---|
| `accepted` | Events stored for the first time |
| `duplicates` | Events whose `(project_id, event_id)` already existed; ignored, counted as success |
| `rejected` | One entry per rejected event: `index` in the request, `event_id` (null if unreadable), `reason` (machine prefix, then detail) |

`accepted + duplicates + len(rejected)` equals the request's event count. Rejected events must not be resent unchanged; the SDK logs them and drops them.

Rejection reasons (prefix before the colon, **Proposed**):

| Prefix | Cause |
|---|---|
| `schema_invalid` | Missing or wrong-type field, unknown field (`extra=forbid`), regex or size violation, enum outside the canonical set |
| `unsupported_schema_version` | `schema_version` is neither current nor previous |
| `unknown_type` | `type` is not one of the eight types |
| `forbidden_event_type` | Event type not allowed for the key's role |
| `emitter_mismatch` | Tool key whose `emitter.name` is not its bound tool, or `emitter.kind` does not match the key role |
| `trace_id_required` | `trace_id` is `null` outside the `tool.report` missing-context case |
| `occurred_at_out_of_range` | More than 24 h in the future, or older than the project's `retention_days` |

### Idempotency and delivery

| Property | Behaviour |
|---|---|
| Key | `(project_id, event_id)` |
| Semantics | At-least-once delivery is safe: the raw event is inserted with `ON CONFLICT DO NOTHING`; projections are only updated for newly inserted events |
| Duplicate with different content | Treated as a duplicate; the first copy wins, also when both copies are in one batch. The planned warning log is not implemented yet (**Proposed**) |
| Partial failure | The batch is processed in one transaction. If it fails, nothing is stored and the response is `5xx`; the SDK retries the whole batch |
| Out-of-order | The projector tolerates any order (`hop.received` before `hop.sent`, `tool.report` before `step.started`, claims before the run starts); see [backend-design.md](../backend/backend-design.md) |

### Full example: S1 (handoff denial)

Scenario S1, "Refund order #42", from [findings-rules §7](../architecture/findings-rules.md#7-scenario-catalogue-and-test-oracle) and [domain-model §8](../architecture/domain-model.md#8-worked-example--the-handoff-denial-run-s1): `support-agent` → `billing-agent` → `orders-agent` → `orders-db`. The token exchange at billing-agent → orders-agent requested `orders:read orders:write` and was granted `openid orders:read`; the refund is denied for missing `orders:write` (record v7 → v7); orders-agent still claims `completed`.

Identifiers used in the examples (synthetic):

| Name | Value |
|---|---|
| `trace_id` | `4bf92f3577b34da6a3ce929d0e0e4736` |
| run root span | `00f067aa0ba902b7` |
| hop `h1` support-agent → billing-agent | `9c1d5e7a3b2f4086` |
| hop `h2` billing-agent → orders-agent | `b7ad6b7169203331` |
| step `orders.get` | `5d2e8a1f7c3b9046` |
| step `orders.refund` | `c8e41f0b6a7d2395` |
| `principal_ref` | `u_7f3a9c21d0e4` (alias `demo-operator`) |

**Agent batch** (agent key; one SDK instance per agent, so a real run spreads these over several batches; shown in one array for readability, and showing one event of each agent type):

```json
{
  "events": [
    {
      "event_id": "019b0e5a-3c10-7a11-8b2e-1d4f6a9c0e01",
      "schema_version": 1,
      "type": "run.started",
      "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
      "span_id": "00f067aa0ba902b7",
      "parent_span_id": null,
      "emitter": { "kind": "agent", "name": "support-agent", "sdk": "chainsight-python/0.1.0", "instance_id": "support-7d9f" },
      "occurred_at": "2026-12-06T09:14:00.120Z",
      "seq": 1,
      "data": {
        "principal_ref": "u_7f3a9c21d0e4",
        "principal_alias": "demo-operator",
        "entry_operation": "refund_order",
        "label": "Refund order 42",
        "inbound_credential": {
          "fp": "fp_a91c3e5d7f2b4c6e8d01", "kind": "own",
          "scopes": ["openid", "orders:read", "orders:write", "customers:read"],
          "scope_source": "jwt", "aud": ["support-agent"], "act_chain": [],
          "expires_at": "2026-12-06T10:00:00Z", "salt_epoch": 1
        }
      }
    },
    {
      "event_id": "019b0e5a-3c4e-7b02-9f31-2a5c7d8e1f02",
      "schema_version": 1,
      "type": "hop.sent",
      "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
      "span_id": "9c1d5e7a3b2f4086",
      "parent_span_id": "00f067aa0ba902b7",
      "emitter": { "kind": "agent", "name": "support-agent", "sdk": "chainsight-python/0.1.0", "instance_id": "support-7d9f" },
      "occurred_at": "2026-12-06T09:14:00.410Z",
      "seq": 2,
      "data": {
        "to_agent": "billing-agent",
        "chain": ["support-agent", "billing-agent"],
        "protocol": "a2a",
        "a2a": { "message_id": "msg-5e1f", "context_id": null },
        "held_scopes": ["openid", "orders:read", "orders:write", "customers:read"],
        "requested_scopes": ["orders:read", "orders:write"],
        "delegated_scopes": ["orders:read", "orders:write"],
        "credential": {
          "fp": "fp_c0de1234abcd5678ef90", "kind": "exchanged",
          "scopes": ["orders:read", "orders:write"], "scope_source": "jwt",
          "aud": ["billing-agent"], "act_chain": ["support-agent"],
          "expires_at": "2026-12-06T09:19:00Z", "salt_epoch": 1
        }
      }
    },
    {
      "event_id": "019b0e5a-3d02-7c33-8a44-3b6d8e9f2a03",
      "schema_version": 1,
      "type": "hop.received",
      "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
      "span_id": "b7ad6b7169203331",
      "parent_span_id": "9c1d5e7a3b2f4086",
      "emitter": { "kind": "agent", "name": "orders-agent", "sdk": "chainsight-python/0.1.0", "instance_id": "orders-3a21" },
      "occurred_at": "2026-12-06T09:14:01.502Z",
      "seq": 1,
      "data": {
        "from_agent": "billing-agent",
        "chain": ["support-agent", "billing-agent", "orders-agent"],
        "context": "present",
        "a2a": { "task_id": "task-91c2", "context_id": "ctx-77ab" },
        "inbound_credential": {
          "fp": "fp_3f9a1c07b2e4d5a6c8e1", "kind": "exchanged",
          "scopes": ["openid", "orders:read"], "scope_source": "jwt",
          "aud": ["orders-agent"], "act_chain": ["support-agent", "billing-agent"],
          "expires_at": "2026-12-06T09:19:00Z", "salt_epoch": 1
        }
      }
    },
    {
      "event_id": "019b0e5a-3cf0-7d44-b155-4c7e9fa03b04",
      "schema_version": 1,
      "type": "credential.exchanged",
      "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
      "span_id": "b7ad6b7169203331",
      "parent_span_id": "9c1d5e7a3b2f4086",
      "emitter": { "kind": "agent", "name": "billing-agent", "sdk": "chainsight-python/0.1.0", "instance_id": "billing-5c10" },
      "occurred_at": "2026-12-06T09:14:01.330Z",
      "seq": 4,
      "data": {
        "hop_id": "b7ad6b7169203331",
        "method": "rfc8693",
        "audience": "orders-agent",
        "subject_fp": "fp_c0de1234abcd5678ef90",
        "requested_scopes": ["orders:read", "orders:write"],
        "granted_scopes": ["openid", "orders:read"],
        "result_fp": "fp_3f9a1c07b2e4d5a6c8e1"
      }
    },
    {
      "event_id": "019b0e5a-3e20-7e55-a266-5d8fa0b14c05",
      "schema_version": 1,
      "type": "step.started",
      "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
      "span_id": "c8e41f0b6a7d2395",
      "parent_span_id": "b7ad6b7169203331",
      "emitter": { "kind": "agent", "name": "orders-agent", "sdk": "chainsight-python/0.1.0", "instance_id": "orders-3a21" },
      "occurred_at": "2026-12-06T09:14:02.310Z",
      "seq": 4,
      "data": {
        "tool": "orders-db",
        "operation": "orders.refund",
        "resource_ref": "orders/42",
        "attempt": 1,
        "idempotency_key_hash": null,
        "credential": {
          "fp": "fp_3f9a1c07b2e4d5a6c8e1", "kind": "exchanged",
          "scopes": ["openid", "orders:read"], "scope_source": "jwt",
          "aud": ["orders-agent"], "act_chain": ["support-agent", "billing-agent"],
          "expires_at": "2026-12-06T09:19:00Z", "salt_epoch": 1
        }
      }
    },
    {
      "event_id": "019b0e5a-3e6a-7f66-b377-6e90b1c25d06",
      "schema_version": 1,
      "type": "step.finished",
      "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
      "span_id": "c8e41f0b6a7d2395",
      "parent_span_id": "b7ad6b7169203331",
      "emitter": { "kind": "agent", "name": "orders-agent", "sdk": "chainsight-python/0.1.0", "instance_id": "orders-3a21" },
      "occurred_at": "2026-12-06T09:14:02.455Z",
      "seq": 5,
      "data": { "attempt": 1, "result": "response", "http_status": 403, "duration_ms": 145 }
    },
    {
      "event_id": "019b0e5a-3e9c-7a77-8488-7fa1c2d36e07",
      "schema_version": 1,
      "type": "claim.reported",
      "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
      "span_id": "c8e41f0b6a7d2395",
      "parent_span_id": "b7ad6b7169203331",
      "emitter": { "kind": "agent", "name": "orders-agent", "sdk": "chainsight-python/0.1.0", "instance_id": "orders-3a21" },
      "occurred_at": "2026-12-06T09:14:02.700Z",
      "seq": 6,
      "data": {
        "subject": { "type": "step", "id": "c8e41f0b6a7d2395" },
        "status": "completed",
        "reason_code": null,
        "claimed_effects": [ { "tool": "orders-db", "operation": "orders.refund", "resource_ref": "orders/42" } ]
      }
    }
  ]
}
```

Remaining S1 agent events not shown (same shapes): the `hop.received` for `h1` at billing-agent, the `hop.sent` for `h2` (`held_scopes` `orders:read orders:write`, `requested_scopes` `orders:read orders:write`, `delegated_scopes` `openid orders:read`), the `orders.get` step events, and hop and run `claim.reported` events with status `completed` from orders-agent, billing-agent and support-agent.

**Tool batch** (tool key bound to `orders-db`), the denied refund, attempt 1:

```json
{
  "events": [
    {
      "event_id": "019b0e5a-3e55-7b88-9599-8ab2d3e47f08",
      "schema_version": 1,
      "type": "tool.report",
      "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
      "span_id": "2a1b3c4d5e6f7089",
      "parent_span_id": "c8e41f0b6a7d2395",
      "emitter": { "kind": "tool", "name": "orders-db", "sdk": "chainsight-python/0.1.0", "instance_id": "ordersdb-01" },
      "occurred_at": "2026-12-06T09:14:02.440Z",
      "seq": 2,
      "data": {
        "invocation_id": "2a1b3c4d5e6f7089",
        "step_id": "c8e41f0b6a7d2395",
        "attempt": 1,
        "operation": "orders.refund",
        "caller": { "agent": "orders-agent", "chain": ["support-agent", "billing-agent", "orders-agent"] },
        "context": "present",
        "credential": {
          "fp": "fp_3f9a1c07b2e4d5a6c8e1", "kind": "exchanged",
          "scopes": ["openid", "orders:read"], "scope_source": "jwt",
          "aud": ["orders-agent"], "act_chain": ["support-agent", "billing-agent"],
          "expires_at": "2026-12-06T09:19:00Z", "salt_epoch": 1
        },
        "received_at": "2026-12-06T09:14:02.331Z",
        "decision": {
          "result": "denied",
          "reason_code": "missing_scope",
          "required_scopes": ["orders:write"],
          "missing_scopes": ["orders:write"]
        },
        "outcome": "denied",
        "effect": {
          "kind": "none",
          "resource_ref": "orders/42",
          "version_before": 7,
          "version_after": 7,
          "digest_after": null
        },
        "idempotency": { "key_hash": null, "replayed": false },
        "duration_ms": 109
      }
    }
  ]
}
```

Response: `202` with `{"accepted": 1, "duplicates": 0, "rejected": []}`.

## 6. `PUT /v1/tools/{tool}/manifest`

Tool key bound to `{tool}`. The body replaces the tool's whole manifest (idempotent: the same body twice changes nothing).

```json
{
  "tool": "orders-db",
  "version": "0.3.0",
  "operations": [
    { "name": "orders.get", "required_scopes": ["orders:read"], "effect": "none", "idempotent": true, "resource_pattern": "orders/{id}" },
    { "name": "orders.refund", "required_scopes": ["orders:write"], "effect": "updated", "idempotent": false, "resource_pattern": "orders/{id}" }
  ]
}
```

| Field | Rule |
|---|---|
| `tool` | Must equal the path `{tool}` and the key's `bound_name`, else `403` |
| `version` | String, 1 to 32 characters, free-form (**Proposed**); recorded for display |
| `operations` | 1 to 200 entries; `name` unique within the manifest |
| `operations[].name` | `^[a-z0-9][a-z0-9._-]{0,95}$` (e.g. `orders.refund`) |
| `required_scopes` | 0 to 32 scope strings (see §8) |
| `effect` | `none`, `created`, `updated` or `deleted` (`EffectKind`) |
| `idempotent` | Boolean |
| `resource_pattern` | Optional, at most 128 characters, placeholders in braces |

Response `200`:

```json
{ "tool": "orders-db", "version": "0.3.0", "operations": 2, "changed": true }
```

`changed` is `false` when the stored manifest is identical. A changed manifest takes effect for subsequent settlements; already settled runs keep their findings until recomputed (**Proposed**).

## 7. `GET /v1/sdk/config`

```json
{
  "project": "acme-support",
  "fingerprint_salt": "base64-encoded-32-bytes",
  "salt_epoch": 1,
  "schema": { "current": 1, "accepted": [1] },
  "limits": {
    "max_batch_events": 500,
    "max_batch_bytes_gzip": 524288,
    "max_event_bytes": 16384,
    "label_max": 80,
    "alias_max": 64,
    "chain_max": 16
  },
  "flush": {
    "interval_ms": 1000,
    "max_events": 200,
    "max_queue_events": 10000,
    "backoff_initial_ms": 500,
    "backoff_max_ms": 30000
  },
  "server_time": "2026-12-06T09:14:00.000Z"
}
```

The response is `Cache-Control: no-store`: it contains the project's fingerprint salt, which SDKs keep in memory only. `project` is the project slug. `flush` values mirror the SDK defaults in [overview §6](../architecture/overview.md#6-cross-cutting-concerns) (1 s or 200 events); `max_queue_events` and the backoff values are **Proposed**. SDKs may fall back to built-in defaults if the call fails (fail-open, [ADR-0002](../decisions/0002-observe-and-verify-only-fail-open.md)).

## 8. Validation rules

Pydantic v2 models with `extra="forbid"` at every level, validated in strict mode: a value of the wrong JSON type (`"7"` for an integer, a number for a timestamp, a string for a list) is rejected, not coerced. Strings must be valid Unicode (a lone surrogate from a `\ud800` escape is rejected). A model failure rejects that event, never the batch; an unexpected error while validating one event also only rejects that event.

| Field | Rule |
|---|---|
| `event_id` | UUID, version 7 |
| `trace_id` | `^[0-9a-f]{32}$`, not all zeros |
| `span_id`, `parent_span_id`, `hop_id`, `step_id`, `invocation_id` | `^[0-9a-f]{16}$`, not all zeros |
| Agent names (`emitter.name` for agents, `to_agent`, `from_agent`, `chain[]`, `act_chain[]`, `caller.agent`) | `^[a-z0-9][a-z0-9._-]{0,62}$`; `chain` and `act_chain` at most 16 entries |
| Tool names (`emitter.name` for tools, `tool`) | Same regex as agent names |
| `emitter.instance_id` | `^[A-Za-z0-9._:-]{1,64}$` |
| `emitter.sdk` | `^[a-z0-9._-]{1,32}/[0-9A-Za-z.+-]{1,32}$` |
| `fp`, `subject_fp`, `result_fp` | `^fp_[0-9a-f]{20}$` |
| `principal_ref` | `^u_[0-9a-f]{12}$` |
| `principal_alias` | 1 to 64 characters, no control characters |
| `label` | 1 to 80 characters, no control characters |
| `entry_operation`, `operation` | `^[a-z0-9][a-z0-9._-]{0,95}$` |
| `resource_ref` | 1 to 128 characters, printable, no whitespace runs or control characters |
| Scope strings | `^[A-Za-z0-9._:/*-]{1,128}$`; lists of at most 64 |
| `aud`, `audience` | Strings of 1 to 128 characters; at most 16 entries |
| `reason_code` | `^[a-z0-9_]{1,64}$` |
| `a2a.*` ids | 1 to 128 characters, printable |
| `idempotency_key_hash`, `idempotency.key_hash` | `^[0-9a-f]{64}$` (the SDKs send HMAC-SHA256 keyed with the project salt, so short keys cannot be guessed from the database; the key itself never leaves the process) |
| `digest_after` | `^sha256:[0-9a-f]{64}$` |
| `attempt` | Integer 1 to 100 |
| `seq` | Integer 1 to 2^53 |
| `duration_ms`, `http_status`, `version_*` | Non-negative integers (`http_status` 100 to 599) |
| `occurred_at`, `received_at`, `expires_at` | RFC 3339 UTC |
| Enums | Exactly the values in [domain-model §3](../architecture/domain-model.md#3-canonical-enums) and §4 above |

Consistency rules between fields (**Proposed**, enforced as `schema_invalid`):

| Event | Rule |
|---|---|
| `tool.report` | `span_id` equals `data.invocation_id`; `parent_span_id` equals `data.step_id`; `trace_id` is null exactly when `data.context` is `missing`, and then `step_id` and `caller.agent` are null too (with context present they are required) |
| `claim.reported` | `span_id` equals `subject.id` for hop and step claims; a run claim's `subject.id` equals `trace_id`; `subject.id` has the shape of a trace id (run) or span id (hop, step) |
| `credential.exchanged` | With `data.hop_id`, `span_id` equals it |
| `hop.received` | `from_agent` is required when `context` is `present` and null when it is `missing` |
| `hop.sent` | `a2a` (with `message_id`) is required when `protocol` is `a2a`; it may be null for `http` |
| Timestamps | RFC 3339 with a literal `Z`; fractional seconds optional, up to 6 digits (`2026-12-06T09:14:03Z` and `…03.218Z` are both accepted) |

Order of checks, so the most useful reason is reported: object shape and 16 KB size, `unknown_type`, `unsupported_schema_version`, `forbidden_event_type`, `trace_id_required`, `schema_invalid`, `emitter_mismatch`, `occurred_at_out_of_range`. A batch answers `403` only when every event was refused for the key's role (`forbidden_event_type` or `emitter_mismatch`); a batch whose events all fail for other reasons is `202` with every event in `rejected`, so the SDK drops them instead of retrying.

String caps other than those above default to 128 characters (**Proposed**). Regexes and caps are single-sourced in `chainsight_server/ingest/schemas.py` and exposed through the OpenAPI document.

## 9. Versioning

| Item | Rule |
|---|---|
| Event schema | `schema_version` is `1`. Ingest accepts the current and the previous version; with only `1` defined, the accepted set is `[1]` |
| Additive change | New optional fields do not bump the version (old servers would reject them under `extra=forbid`, so SDKs must send new fields only after `GET /v1/sdk/config` lists a matching `schema.current`) (**Proposed**) |
| Breaking change | Bump `schema_version`; the server keeps accepting the previous one for at least one release |
| URL | `/v1` for ingest; `/api/v1` for the query API |
| Ruleset | `ruleset_version` (currently `1.0.0`) is a property of findings, not of events |

## 10. Rate limits (Proposed)

Token bucket per API key, enforced in-process on each API replica (limits are therefore per replica; assumption: one replica in the hosted demo).

| Limit | Value |
|---|---|
| Requests to `POST /v1/events` per key | 20 per second, burst 40 |
| Events per key | 2,000 per second sustained |
| Events per project | 5,000 per second sustained |
| `PUT /v1/tools/{tool}/manifest` | 6 per minute per key |
| `GET /v1/sdk/config` | 6 per minute per key |

| Key lookups that miss the server's key cache | 50 per second per process, across all callers (protects the database from random well-formed keys, which are checked before any per-key limit can apply) |

Exceeding a limit returns `429` with `Retry-After` (seconds). SDKs back off and keep their bounded queue; events dropped from a full queue are counted in `X-ChainSight-Dropped`.

## 11. Errors (RFC 9457)

Responses use `Content-Type: application/problem+json`. Members: `type`, `title`, `status`, `detail`, `instance` (the request id), plus extension members listed below. Problem `type` values are URNs of the form `urn:chainsight:problem:<slug>` (**Proposed**).

| Status | `type` slug | When |
|---|---|---|
| `401` | `unauthorized` | Missing, malformed, unknown or revoked key; `WWW-Authenticate: Bearer` |
| `403` | `forbidden` | Role may not send any event in the batch; tool key used on another tool's manifest |
| `413` | `payload-too-large` | Body over 512 KB after gzip, over 4 MB decompressed, or an unbounded stream |
| `415` | `unsupported-media-type` | Not `application/json`, or an unsupported `Content-Encoding` |
| `422` | `validation-failed` | Body is not valid JSON (including nesting too deep to parse), not one complete gzip member without trailing data, not `{"events": [...]}`, zero or more than 500 events, or a manifest fails validation; extension member `errors: [{loc, msg}]` |
| `429` | `rate-limited` | See §10; extension member `retry_after_s`. Also when too many unknown keys are being tried (§10) |
| `503` | `unavailable` | Database unavailable; `Retry-After` set; safe to retry the whole batch |

Per-event problems are never returned as `4xx` when at least one event is valid or duplicate; they are reported in `rejected`.

```json
{
  "type": "urn:chainsight:problem:forbidden",
  "title": "Key role cannot send these events",
  "status": 403,
  "detail": "Agent keys cannot send tool.report; use a tool key bound to the reporting tool.",
  "instance": "req_01JF3Z8Q4M"
}
```

## 12. Related

- Event-handling rules: [backend-design.md](../backend/backend-design.md)
- Tables: [database-schema.md](../backend/database-schema.md)
- Privacy model: [ADR-0013](../decisions/0013-metadata-only-privacy-model.md); ordering and settlement: [ADR-0015](../decisions/0015-causal-ordering-and-run-settlement.md)
