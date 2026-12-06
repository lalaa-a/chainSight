# ADR-0013: Metadata-only privacy model

- Status: Accepted
- Date: 2026-12-06
- Deciders: Team zeroShot
- Related: [overview §1, §6](../architecture/overview.md#1-what-the-architecture-must-do), [domain-model §7](../architecture/domain-model.md#7-invariants), [context-propagation §1, §8](../architecture/context-propagation.md#1-what-travels-and-what-never-does), [ADR-0005](0005-credential-fingerprints-keyed-hmac.md), [ADR-0008](0008-postgres-store-and-job-queue.md), [ADR-0016](0016-dashboard-auth-local-accounts.md)

## Context and problem statement

To explain a run, ChainSight needs facts about authority, claims and effects. Agent workflows touch customer data and prompts. The proposal's scope excludes "storing prompts, payloads, raw tokens or real customer data", and its risk register says to "send metadata and hashes only" and offer self-hosting and retention controls. What exactly may be stored, and how is that enforced?

## Decision drivers

- Customer data exposure is a named risk; privacy is quality goal 1.
- ChainSight must still explain runs (names, scopes, outcomes, effects).
- Enforcement must be technical, not only a promise in documentation.
- Free-tier hosted use and a self-host option must both be viable.

## Considered options

1. Store payloads and apply redaction.
2. Store nothing about content or identities (counts only).
3. Metadata-only, with an allow-list enforced in the SDK and on the server (`extra=forbid`).

## Decision outcome

Chosen option: "metadata-only allow-list", because redaction leaks by omission and storing nothing cannot explain a run.

- Allowed: agent, tool and operation names; scopes; credential fingerprints; resource references; record versions and digests; enums; bounded labels (length-capped, documented as non-personal).
- Forbidden: tokens, API keys, passwords, cookies, prompts, message parts, tool arguments or results, and personal data (names, emails).
- Enforcement: the SDK builds events only from allow-listed fields, and ingest validates with Pydantic `extra=forbid`: unknown fields are rejected, not dropped (domain invariant 4).
- Principals are pseudonymous: `principal_ref` is a keyed hash ([ADR-0005](0005-credential-fingerprints-keyed-hmac.md)). A `principal_alias` is opt-in and the SDK and docs warn against names or emails.
- Retention is per project: 14 days is the hosted default and it is configurable. A worker job purges expired data.
- Self-hosting is supported with the same Compose file, so teams can keep all data inside their own network.

## Consequences

- Good: a database leak exposes no tokens, prompts or customer payloads.
- Good: the privacy claim is testable rather than asserted.
- Bad: some questions cannot be answered (what the prompt said, what the payload contained); evidence is limited to versions and digests.
- Bad: resource references and bounded labels could still carry personal data if a developer puts it there; the docs and SDK warn, but this cannot be fully prevented.
- Bad: short retention limits the history available for the permissions report; its window default is 30 days, so the hosted retention default of 14 days would restrict it. Mitigation: the per-agent daily aggregates behind the report hold counts only (no trace ids) and are kept for `max(retention_days, 35)` days ([database-schema §9](../backend/database-schema.md#9-retention-and-purge)), so the 30-day window survives the 14-day default; the report's links to runs cover only runs still retained.
- Neutral: all demo data is synthetic.

## Confirmation

- Canary-secret test: after the demo suite, scan the whole database for canary tokens, prompts and payload strings; none may appear.
- Contract test: an event with an unknown or forbidden field is rejected with a problem-details error.
- Retention test: data older than the project's retention is removed by the purge job.
- Review check: adding a field to the event schema requires justification against the allow-list.

## Pros and cons of the options

### Store payloads with redaction

- Good: rich context for debugging.
- Bad: redaction is leaky; holds sensitive data; contradicts scope.

### Store nothing

- Good: no privacy risk.
- Bad: cannot explain who, what or whether; no product.

### Metadata-only allow-list

- Good: sufficient to explain authority, claims and effects; enforceable.
- Bad: limits debugging detail.

## More information

- Proposal §6 (scope) and §6 risk table.
- OWASP ASI03: https://genai.owasp.org/agentic-applications-2026/asi03-identity-and-privilege-abuse/
- [domain-model §7, invariant 4](../architecture/domain-model.md#7-invariants)
- [ADR-0005](0005-credential-fingerprints-keyed-hmac.md), [ADR-0008](0008-postgres-store-and-job-queue.md)
