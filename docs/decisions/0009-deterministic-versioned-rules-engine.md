# ADR-0009: Deterministic, versioned rules engine

- Status: Accepted
- Date: 2026-12-06
- Deciders: Team zeroShot
- Related: [findings-rules](../architecture/findings-rules.md), [domain-model §4-§5, §7](../architecture/domain-model.md#4-step-verdict), [ADR-0003](0003-separate-claim-evidence-verification.md), [ADR-0007](0007-modular-monolith-fastapi.md), [ADR-0015](0015-causal-ordering-and-run-settlement.md)

## Context and problem statement

ChainSight turns stored facts into sentences a developer can act on, for five failure causes in the proposal: authority lost at a handoff, token forwarded or shared, more access than needed, an agent's claim not trusted, and retries or timeouts. The proposal's scope has "five rule-based findings" and excludes machine-learning detection. How should findings be produced and explained?

## Decision drivers

- Testability: the demo suite must match known outcomes exactly (proposal success measure; scenarios S1-S7).
- Trust: the tool exists because agent output cannot be trusted; its own explanations must not rest on a model's output.
- Privacy: no prompts or payloads are stored, so there is nothing to feed a model, and sending metadata to a third-party model adds exposure.
- Stable links: a finding must keep the same identity when a run is recomputed.

## Considered options

1. ML anomaly detection (out of scope for v1).
2. LLM-written explanations of runs.
3. Deterministic rules with explanation templates, versioned.

## Decision outcome

Chosen option: "deterministic, versioned rules", because it is exact, testable and consistent with the scope.

- Rules F1-F5 emit the codes `authority_lost`, `credential_forwarded`, `credential_shared`, `excess_privilege`, `claim_contradicted`, `claim_unverified`, `duplicate_effect`, `outcome_unknown`.
- `findings = evaluate(run_graph, tool_manifests, project_settings, history, ruleset_version)` is a pure function in the `findings` package ([ADR-0007](0007-modular-monolith-fastapi.md)). The current `ruleset_version` is `1.0.0`; changing a rule bumps it and retained runs are re-evaluated in the background.
- `finding_id` is `fnd_` plus the first 12 hex of `sha256(rule|code|subject.type|subject.id|key)`, so links stay stable across recomputation.
- Titles and explanations come from templates filled with facts. Every finding cites at least one source `event_id`.
- A late event re-opens a settled run and all run rules are recomputed; findings are replaced atomically ([ADR-0015](0015-causal-ordering-and-run-settlement.md)).
- Wording stays conservative: a fingerprint match says "used the same credential", and becomes "forwarded" only when a hop record shows the hand-over.

## Consequences

- Good: S1-S7 can be asserted exactly; the same input always gives the same findings.
- Good: explanations are auditable and cannot be steered by manipulated agent output.
- Good: no data leaves the system for explanation.
- Bad: only the five known patterns are found; novel failures show up as verdicts and raw hops but not as findings.
- Bad: templated wording is less fluent than a model's.
- Neutral: thresholds such as sensitive scopes and identity scopes are project-configurable settings, which are inputs to the function.

## Confirmation

- Scenario tests replay S1-S7 through the real SDKs, ingest and worker; stored findings, verdicts and run statuses must equal the table in [findings-rules §7](../architecture/findings-rules.md#7-scenario-catalogue-and-test-oracle).
- Property test: evaluating the same input twice, and after a shuffled event arrival order, yields identical `finding_id`s.
- Review check: every rule change bumps `ruleset_version` and updates the oracle; `findings` has no network or database imports.

## Pros and cons of the options

### ML anomaly detection

- Good: might surface unknown patterns.
- Bad: out of scope; needs training data we do not have; hard to explain.

### LLM-written explanations

- Good: fluent text.
- Bad: non-deterministic; manipulable by crafted agent output; privacy risk from sending run metadata to a model; cannot serve as a test oracle.

### Deterministic rules with templates

- Good: exact, explainable, cheap.
- Bad: limited coverage.

## More information

- [findings-rules.md](../architecture/findings-rules.md) (rules, shapes, oracle)
- Proposal §5 ("How ChainSight explains a run") and §6.
- [ADR-0003](0003-separate-claim-evidence-verification.md), [ADR-0015](0015-causal-ordering-and-run-settlement.md)
