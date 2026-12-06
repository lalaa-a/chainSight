# ADR-0002: Observe and verify only; SDKs fail open

- Status: Accepted
- Date: 2026-12-06
- Deciders: Team zeroShot
- Related: [overview §1](../architecture/overview.md#1-what-the-architecture-must-do), [ADR-0003](0003-separate-claim-evidence-verification.md), [ADR-0013](0013-metadata-only-privacy-model.md), [ADR-0015](0015-causal-ordering-and-run-settlement.md)

## Context and problem statement

ChainSight explains permission failures in multi-agent runs. It could also try to prevent them by sitting in the request path and allowing or denying calls. The proposal's scope states that the first version will not include "blocking or enforcing permissions (observe and verify only)" and will not introduce a new permission or token system. We need to fix what that means for the architecture, in particular what happens when ChainSight itself is slow or down.

## Decision drivers

- Scope: observe and verify only; use the team's existing credentials.
- A diagnostic tool must never be the reason a customer's workflow fails.
- Low overhead per instrumented call (quality goal 4 in the overview: under 1 ms p95 on the SDK hot path).
- A four-person team cannot also build and operate a policy engine.

## Considered options

1. Inline enforcement gateway or proxy that authenticates and applies policy.
2. An optional "warn" mode in the SDK that logs or raises a warning when a call looks wrong.
3. Out-of-band observe-and-verify: SDKs send copies of metadata after the fact; nothing in ChainSight decides anything on the request path.

## Decision outcome

Chosen option: "out-of-band observe-and-verify", because it matches the scope, adds no decision latency, and cannot break a run.

Rules that follow:

- SDKs record events into a bounded in-memory queue and export them in the background (flush at 1 s or 200 events, retry with backoff).
- When the queue is full the SDK drops the oldest event and increments a counter. The counter is reported to ingest and the dashboard labels affected verdicts "possible telemetry gap" ([domain-model §7](../architecture/domain-model.md#7-invariants), invariant 9).
- Any SDK exception is caught and logged; it is never raised into the host application.
- ChainSight reads credentials passively in-process; it never issues, validates or proxies them.

## Consequences

- Good: no added decision latency beyond the SDK hot path (building the event and enqueueing it).
- Good: a ChainSight outage never breaks a run; the chaos test with ingest down must pass.
- Good: a much smaller system to build and to secure.
- Bad: ChainSight cannot prevent harm, only explain it afterwards. The findings say what should change; a human applies it.
- Bad: dropped events create visible gaps, so some steps show `unverified` or `indeterminate` that a complete record would resolve.
- Neutral: a "warn" mode or enforcement could be considered later through a new ADR; the event schema does not preclude it.

## Confirmation

- Chaos test: run scenario S2 with ingest unreachable; the run completes with the same result and the SDK reports no exception.
- Queue test: overflow the bounded queue; the oldest events are dropped, the counter increments and the next successful flush carries it.
- Latency benchmark for the SDK hot path against the < 1 ms p95 target (a proposal success measure).
- Review check: no code path in `server/` or `sdk/` returns an allow/deny decision to an agent or tool.

## Pros and cons of the options

### Inline gateway or proxy

- Good: can actually block wrongly allowed calls.
- Bad: contradicts scope; becomes a single point of failure and adds latency; sees only the hop it sits on; requires a policy model.

### Optional "warn" mode

- Good: gives developers an early signal at call time.
- Bad: still runs analysis on the hot path; false warnings erode trust; invites requests to turn warnings into blocks, which is out of scope.

### Out-of-band observe and verify

- Good: simple, safe, cheap on the hot path.
- Bad: reactive only.

## More information

- Proposal §6, "Initial scope" (first version will not include blocking or enforcing).
- [overview §6, failure handling](../architecture/overview.md#6-cross-cutting-concerns)
- [ADR-0014](0014-one-python-package-two-sdk-surfaces.md) for the shared exporter.
