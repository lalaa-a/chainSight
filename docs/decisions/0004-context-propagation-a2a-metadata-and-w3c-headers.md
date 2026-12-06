# ADR-0004: Propagate context in an A2A extension and W3C headers

- Status: Accepted
- Date: 2026-12-06
- Deciders: Team zeroShot
- Related: [context-propagation](../architecture/context-propagation.md), [domain-model §1](../architecture/domain-model.md#1-identifiers), [ADR-0005](0005-credential-fingerprints-keyed-hmac.md), [ADR-0014](0014-one-python-package-two-sdk-surfaces.md), [ADR-0015](0015-causal-ordering-and-run-settlement.md)

## Context and problem statement

ChainSight must carry one trace ID and the chain (A to B to C) across every handoff, and correlate the caller's record of a hop with the callee's. In A2A the server, not the caller, creates the task ID, so a permission cannot be tied to a task when the call starts (A2A specification, proposal §1). Frameworks may also drop context at a boundary (proposal risk register). How should context travel?

## Decision drivers

- The caller must be able to name the hop before the call is sent.
- Use what A2A and HTTP already provide; do not require callers or callees to change their stack.
- Keep door open to OpenTelemetry without depending on it.
- Missing context must be detectable and visible, not silently guessed.
- Never carry tokens, prompts or personal data.

## Considered options

1. Rely on A2A task IDs.
2. Custom HTTP headers only.
3. Require the OpenTelemetry SDK in every agent and tool.
4. An A2A extension (envelope in `message.metadata` keyed by the extension URI) plus W3C `traceparent` and `baggage` on HTTP, with caller-generated hop and step IDs.

## Decision outcome

Chosen option: "A2A extension plus W3C headers with caller-generated IDs", because it solves the task-ID problem, rides on standard mechanisms and degrades visibly.

- Extension URI: `https://github.com/lalaa-a/chainSight/ext/trace/v1`, declared (not required) in the callee's agent card. Envelope in `message.metadata["<URI>"]`; the URI is also in `message.extensions` and the `A2A-Extensions` header. Format, limits (16 chain names, 2 KB) and field names are in [context-propagation §2-§3](../architecture/context-propagation.md).
- Agent to tool and non-A2A calls: `traceparent` plus `baggage` (`cs.v`, `cs.chain`, `cs.principal`, `cs.alias`, `cs.attempt`) per W3C Trace Context and Baggage.
- `trace_id` (32 hex) is created at the root; `hop_id` and `step_id` (16 hex) are created by the caller before the call. A2A `task_id`, `context_id` and `message_id` are stored as attributes only.
- Missing context produces an orphan run, a "chain broken" hop or an unlinked tool record; there is no heuristic linking in v1 ([context-propagation §5](../architecture/context-propagation.md)).

## Consequences

- Good: hops are named before the callee exists in the record, so tool-denial causes can be traced to the handoff.
- Good: callers without ChainSight still interoperate because the extension is optional.
- Good: standard headers pass through OpenTelemetry-instrumented services, and a later export to OTel does not change the format.
- Bad: one adapter per framework is needed; the A2A adapter is first, LangGraph later.
- Bad: the `a2a-sdk` interceptor API has changed between releases (single `intercept(...)` versus `before`/`after`), so the SDK version must be pinned in the demo and the adapter tested against it.
- Bad: frameworks that strip metadata or headers still lose context; this is detected, not prevented.
- Neutral: an envelope version `v` allows a future format; a different major version is treated as missing context.

## Confirmation

- Contract test: the envelope round-trips through an A2A call between two demo agents and the callee's `hop.received` carries the caller's `hop_id` and the server's `task_id`.
- Scenario tests: S1-S7 run across three real A2A agents and the mock tool with the full chain intact.
- Missing-context tests: a call without context yields an orphan run; an unmatched `hop.sent` yields a "chain broken" marker.
- Adapter test pinned to the exact `a2a-sdk` version in the lockfile; a version bump must pass it.

## Pros and cons of the options

### A2A task IDs

- Good: no new IDs.
- Bad: assigned by the server, unknown at call start; cannot name the hop beforehand.

### Custom headers only

- Good: simple.
- Bad: non-standard; not visible to A2A-level tooling; lost on non-HTTP transports.

### Require the OpenTelemetry SDK

- Good: mature ecosystem.
- Bad: heavy dependency for target users; does not carry chain or principal natively; not required by A2A.

### A2A extension plus W3C headers

- Good: standards-based; works for A2A and plain HTTP.
- Bad: adapter maintenance; dependent on SDK interceptor APIs.

## More information

- A2A specification: https://a2a-protocol.org/latest/specification/
- W3C Trace Context: https://www.w3.org/TR/trace-context/ and W3C Baggage: https://www.w3.org/TR/baggage/
- [context-propagation.md](../architecture/context-propagation.md)
