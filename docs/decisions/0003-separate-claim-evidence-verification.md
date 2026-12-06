# ADR-0003: Separate claim, evidence and verification records

- Status: Accepted
- Date: 2026-12-06
- Deciders: Team zeroShot
- Related: [domain-model §2-§4, §7](../architecture/domain-model.md#4-step-verdict), [findings-rules F4](../architecture/findings-rules.md), [ADR-0006](0006-role-scoped-ingest-keys.md), [ADR-0009](0009-deterministic-versioned-rules-engine.md)

## Context and problem statement

When an agent reports "done", it may be wrong: the tool may have denied the call, never been called, or changed a record twice. The caller is an LLM that takes a different path each run and can be manipulated, so its statement cannot be trusted by itself (proposal §1). How should ChainSight model "what happened" so that an agent's word never counts as proof?

The idea originates in A2A Discussion #2472, "Proposal: operation-level execution evidence and usage acceptance records", by team member Chamudu Hansana, which suggests separate records for an operation, its evidence and its acceptance. The proposal's core rule: an agent saying "completed" never counts as verified on its own.

## Decision drivers

- Independence: the party that acts must not be the only source of the record that it acted.
- Explainability: the dashboard must show "claimed done, verified denied, record unchanged" side by side.
- Honesty about gaps: absence of a tool record must not look like success.
- Detecting duplicates and contradicted claims (findings F4 and F5).

## Considered options

1. A single status per step, as in typical tracing tools.
2. Trust the agent's status unless something contradicts it.
3. Three separate records (claim, evidence, verification) from separate writers, with a verdict derived by ChainSight.

## Decision outcome

Chosen option: "three records plus a derived verdict", because it is the only option in which an agent's word cannot make a step look successful.

- Claim: written by the Agent SDK. `ClaimStatus` is `running`, `completed`, `failed` or `indeterminate`.
- Verification: written by the Tool SDK with a tool-role key ([ADR-0006](0006-role-scoped-ingest-keys.md)): `Decision`, `ToolOutcome`, missing scopes, the credential as the tool saw it.
- Evidence: also from the tool: `EffectKind`, `resource_ref`, `version_before`, `version_after`, `digest_after`, `idempotency.replayed`.
- Verdict (`verified`, `contradicted`, `unverified`, `indeterminate`): computed by the worker from the table in [domain-model §4](../architecture/domain-model.md#4-step-verdict).
- No tool record means `unverified` (or `indeterminate` when the claim itself is indeterminate or absent), never success. `verified` means the tool established the outcome, not that the step succeeded: "verified denied" is a normal result.
- Claims, verifications and evidence live in separate tables; none merges into or overwrites another.

## Consequences

- Good: contradicted claims (S1) and answers without a tool call (S6) are detectable by construction.
- Good: the UI can show three facts side by side instead of one status.
- Good: duplicate effects (S4) fall out of the evidence records, not the claims.
- Bad: more tables and more event types than a single status needs, and the Tool SDK must be installed for steps to be verified.
- Bad: trust moves to the tool: a wrong tool report yields a wrong verdict. Signed receipts are a later mitigation ([ADR-0006](0006-role-scoped-ingest-keys.md)).
- Neutral: late tool records change verdicts, so verdicts are provisional until the run settles ([ADR-0015](0015-causal-ordering-and-run-settlement.md)).

## Confirmation

- Scenario tests S1-S7 must produce exactly the verdicts in [findings-rules §7](../architecture/findings-rules.md#7-scenario-catalogue-and-test-oracle) (S1 contradicted, S5 indeterminate, S6 unverified).
- Unit test: every cell of the verdict table in domain-model §4 has a test.
- Invariant tests: a step with no tool record is never `verified`; an agent-role key posting `tool.report` gets `403`.
- Schema review: no migration may add a claim field to a verification table or the reverse.

## Pros and cons of the options

### Single status per step

- Good: simple; familiar from tracing tools.
- Bad: records the agent's word, which is what we do not trust; cannot show a contradiction.

### Trust the agent unless contradicted

- Good: fewer "unverified" labels.
- Bad: silence looks like success, which is exactly the failure in CrewAI #3154; an LLM caller can be manipulated.

### Three records plus derived verdict

- Good: independent evidence; explicit gaps.
- Bad: more schema, requires a Tool SDK deployment.

## More information

- A2A Discussion #2472: https://github.com/a2aproject/A2A/discussions/2472
- Proposal §5, "Core rule".
- [domain-model §4](../architecture/domain-model.md#4-step-verdict) and [§7](../architecture/domain-model.md#7-invariants)
- [ADR-0006](0006-role-scoped-ingest-keys.md), [ADR-0008](0008-postgres-store-and-job-queue.md)
