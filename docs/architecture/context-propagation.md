# Context propagation and credential observation

> **Status:** Accepted for v1 · **Owner:** SDK & context-passing workstream · **Canonical:** yes for the wire format of the ChainSight context.

The Agent SDK must carry **one trace ID and the chain (A→B→C)** across every handoff, and both SDKs must describe the credential on every call **without ever sending the credential**. This page fixes both formats. Decisions: [ADR-0004](../decisions/0004-context-propagation-a2a-metadata-and-w3c-headers.md), [ADR-0005](../decisions/0005-credential-fingerprints-keyed-hmac.md).

## 1. What travels, and what never does

| Travels with every call | Never travels |
|---|---|
| `trace_id` (32 hex) | Tokens, API keys, passwords, cookies |
| The span the callee is a child of: `hop_id` for agent calls, `step_id` for tool calls (16 hex) | Prompts, message parts, tool arguments or results |
| `chain`: agent names so far, caller last | User names, emails or other personal data (only the pseudonymous `principal_ref`) |
| `principal_ref` (`u_` + 12 hex, omitted while the SDK has not yet fetched the salt) and, opt-in, a non-personal `principal_alias` | |
| `attempt` number (tool calls only) | |

## 2. The envelope

```json
{
  "v": 1,
  "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
  "hop_id": "b7ad6b7169203331",
  "chain": ["support-agent", "billing-agent"],
  "principal_ref": "u_7f3a9c21d0e4",
  "principal_alias": "demo-operator"
}
```

Constraints: agent names match `^[a-z0-9][a-z0-9._-]{0,62}$`; `chain` holds at most 16 names (agents may appear twice, e.g. call-backs); the serialized envelope is at most 2 KB. A receiver ignores unknown fields; a different major `v` is treated as **missing context**, with a warning.

## 3. Carrying it over A2A

ChainSight is an [A2A extension](https://a2a-protocol.org/latest/specification/) identified by the URI

```
https://github.com/lalaa-a/chainSight/ext/trace/v1
```

| Side | What the SDK does |
|---|---|
| Agent card (callee) | Declares `{"uri": "<URI>", "description": "ChainSight trace context", "required": false}` in `capabilities.extensions`. Not required, so callers without ChainSight still work |
| Caller (A2A client) | A `ClientCallInterceptor` (`before`) generates `hop_id`, adds the URI to `message.extensions`, puts the envelope in `message.metadata["<URI>"]`, sends the `A2A-Extensions: <URI>` header, and also sets `traceparent` / `baggage` (§4) on HTTP transports. It then emits `hop.sent` with the outbound credential description |
| Callee (A2A server) | A wrapper around `AgentExecutor.execute(context, event_queue)` reads `context.message.metadata["<URI>"]`, falling back to the HTTP headers. It records `context.task_id` and `context.context_id` — the IDs the A2A **server** assigns — and emits `hop.received` with the inbound credential description, then runs the wrapped executor inside the received context |
| Callee status updates | `TaskStatusUpdateEvent`s published by the executor (`completed`, `failed`, …) are recorded as `hop` claims |

Why the caller names the hop: in A2A the server creates the task ID, so the caller cannot tie a permission to a task when the call starts. The caller-generated `hop_id` names the handoff before the call; the server's `task_id` is attached when the callee records `hop.received`.

> The `a2a-sdk` interceptor API has changed between releases (older releases used a single `intercept(...)` method; current ones use `before`/`after`). Pin the SDK version in the demo and test the adapter against it.

## 4. Carrying it over plain HTTP (agent → tool, or non-A2A agents)

[W3C Trace Context](https://www.w3.org/TR/trace-context/) plus [W3C Baggage](https://www.w3.org/TR/baggage/):

```http
traceparent: 00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01
baggage: cs.v=1,cs.chain=support-agent>billing-agent>orders-agent,cs.principal=u_7f3a9c21d0e4,cs.attempt=2
```

- `traceparent` parent-id = the `step_id` (tool calls) or `hop_id` (agent calls).
- `cs.chain` joins names with `>`; `cs.alias` carries the optional alias; `cs.attempt` starts at 1 and stays on the same `step_id` across retries.
- Standard headers mean an OpenTelemetry-instrumented service passes them through, and a later version can export to OTel without changing the format.

## 5. When context is missing

| Situation | What is recorded | What the dashboard shows |
|---|---|---|
| Callee gets no context | It starts a new run rooted at itself, with `context: missing` on `hop.received` | Run marked **orphan**; setup page counts "calls arriving without context" per agent |
| Caller sent `hop.sent`, no matching `hop.received` arrives before settlement | Hop with `received_at = null` | **Chain broken** marker on that hop: "context lost, or the call never arrived" |
| Tool gets no context | `tool.report` with `context: missing`, no `trace_id` | Counted on the setup page as unlinked tool records; never silently attached to a run |

No heuristic linking (by time or agent pair) in v1: a wrong link would be worse than a visible gap.

## 6. Describing a credential

Both SDKs describe every credential they attach or receive with the same object:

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

**Fingerprint.** `fp = "fp_" + hex(HMAC-SHA256(project_fingerprint_salt, SHA-256(credential_bytes)))[:20]`, computed in-process. The SDK keeps only `SHA-256(credential_bytes)` once it has seen a credential and computes the keyed value when it sends the event, because the salt may still be on its way at start-up; the raw credential is never held in the SDK's queue, and no event leaves without a keyed fingerprint. The salt is a per-project secret that the SDK fetches once with its key (`GET /v1/sdk/config`) and keeps in memory. Keyed hashing stops anyone with database access from confirming a guessed low-entropy credential (such as a default admin ID, kagent #3052) and stops fingerprints being matched across projects. Rotating the salt starts a new `salt_epoch`; F2 compares fingerprints only within one epoch.

**Scopes and claims.** For a JWT, the SDK decodes the payload **without verifying the signature** — ChainSight observes, it does not authorize — and keeps only `scope`/`scp`, `aud`, the `act` (RFC 8693 actor) chain and `exp`. The `sub` claim is never stored; at the root it becomes `principal_ref`. For an opaque credential (API key, service-account key), the developer declares scopes once: `cs.credential(value, scopes=[...], kind="own")`; otherwise `scope_source` is `unknown`.

## 7. Classifying the credential on an outbound call

Done by the caller's SDK and re-checked by the server:

```text
inbound = the credential this agent received for the current task
receiver = the agent or tool being called
if outbound.fp == inbound.fp and receiver ∉ outbound.aud:      kind = forwarded
elif obtained through cs.exchange(...) or JWT has an act claim: kind = exchanged
elif registered with cs.credential(kind="own"):                kind = own
else:                                                          kind = unknown
# server-side only: an `own` fp used by ≥ 2 agents             → shared
```

Forwarding means handing a credential to a party it was not issued for. An agent that presents an exchanged token at the tool named in its audience is using it as intended, so the audience check comes first; when the audience is unknown (opaque credentials), equal fingerprints count as `forwarded`.

When the developer uses the SDK's exchange helper (or reports one with `cs.record_exchange(...)`), the SDK also emits `credential.exchanged` with **requested vs granted scopes**. That single record is what pinpoints the cause in the WSO2 #49 pattern: the exchange succeeded, but the granted token carried only `openid`.

## 8. Principal

At the root, the SDK sets `principal_ref = "u_" + hex(HMAC-SHA256(salt, SHA-256(subject)))[:12]`, where `subject` is the inbound token's `sub` or a value the developer passes to `cs.start_run(principal=...)`. `principal_alias` (≤ 64 characters) is opt-in and meant for synthetic or role labels such as `demo-operator`; the docs and the SDK warn against putting names or emails in it. This is how the dashboard can say *"on behalf of demo-operator via support-agent → billing-agent → orders-agent"* where the tool's own log says only `service-account-7`.
