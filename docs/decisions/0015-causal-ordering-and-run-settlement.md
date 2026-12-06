# ADR-0015: Causal ordering and run settlement

- Status: Accepted
- Date: 2026-12-06
- Deciders: Team zeroShot
- Related: [domain-model §5, §7](../architecture/domain-model.md#5-run-status), [findings-rules §2](../architecture/findings-rules.md), [ADR-0003](0003-separate-claim-evidence-verification.md), [ADR-0004](0004-context-propagation-a2a-metadata-and-w3c-headers.md), [ADR-0008](0008-postgres-store-and-job-queue.md), [ADR-0009](0009-deterministic-versioned-rules-engine.md)

## Context and problem statement

Events for one run come from several processes on different hosts: agent SDKs on both sides of each hop and the tool. They arrive in batches, possibly out of order, possibly late. Two questions follow. In what order do we interpret them? And when is a run "finished" so that verdicts and findings can be computed, given that there is no guarantee anyone tells us it ended?

## Decision drivers

- Clock skew between hosts must not reorder a chain (domain invariant 8).
- Missing tool records must not be mistaken for failure too early, and late events must be able to fix a verdict.
- The runs list needs a stable status, quickly, for demo-sized runs.
- Findings must keep stable identities when recomputed.

## Considered options

Ordering:

1. Order by wall-clock timestamps.
2. Causal order: parent span links, then per-emitter `seq`.

Settlement:

1. Settle on the root claim alone.
2. Require an explicit "end" event.
3. A quiet-window debounce.

## Decision outcome

Chosen options: "causal ordering" and "quiet-window settlement with a re-open rule".

- Order within a run follows parent links (`hop_id`, `step_id`, `parent_span_id`), then each emitter's monotonically increasing `seq`. Wall-clock time is for display only.
- A run settles when the root claim is terminal and no event has arrived for `settle_after_s` (default 10 s); or when no event has arrived for 120 s; or 15 min after it started, whichever is first. The thresholds are per-project settings.
- Before settlement, verdicts and statuses are provisional and the UI says so (`running`).
- A late event re-opens a settled run (`state` returns to `open`); on the next settlement the rules are recomputed and findings are replaced atomically. Stable `finding_id`s mean links and deep links keep working ([ADR-0009](0009-deterministic-versioned-rules-engine.md)).
- Dropped events reported by an SDK label affected `unverified` verdicts "possible telemetry gap".

## Consequences

- Good: skewed clocks cannot make a callee appear before its caller.
- Good: no extra "end" call is needed from developers, and agents that crash still lead to a settled run.
- Good: late tool records correct verdicts instead of being lost.
- Bad: a run can show a provisional or `unverified` status for up to the settle window; the 10 s default is a guess to be tuned with demo runs.
- Bad: a very slow tool record arriving after the 15 min limit re-opens a run and changes findings that someone may already have read.
- Neutral: per-emitter `seq` means each SDK instance needs a counter, kept in the shared core ([ADR-0014](0014-one-python-package-two-sdk-surfaces.md)).

## Confirmation

- Test: events with deliberately skewed timestamps still produce the correct chain order.
- Test: shuffled arrival order of a run's events yields identical projections and findings.
- Test: a `tool.report` arriving after settlement re-opens the run, and S5 moves from `unverified` to the recomputed result with the same `finding_id`s where applicable.
- Test: each of the three settlement triggers (10 s, 120 s, 15 min) fires using a fake clock.

## Pros and cons of the options

### Wall-clock order

- Good: trivial.
- Bad: wrong under clock skew; breaks the chain view.

### Causal order

- Good: correct regardless of clocks.
- Bad: needs `seq` and parent IDs to be present; gaps need handling.

### Settle on root claim only

- Good: fast.
- Bad: tool records may still be in flight; the agent's claim is the thing we distrust.

### Explicit end event

- Good: precise.
- Bad: lost if the root agent crashes; one more call to integrate.

### Quiet-window debounce

- Good: tolerant of crashes and delays.
- Bad: adds latency; thresholds need tuning.

## More information

- [domain-model §5, settlement](../architecture/domain-model.md#5-run-status)
- [overview §6](../architecture/overview.md#6-cross-cutting-concerns)
- [ADR-0003](0003-separate-claim-evidence-verification.md), [ADR-0008](0008-postgres-store-and-job-queue.md)
