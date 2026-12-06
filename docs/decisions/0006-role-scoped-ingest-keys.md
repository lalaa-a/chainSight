# ADR-0006: Role-scoped ingest keys

- Status: Accepted
- Date: 2026-12-06
- Deciders: Team zeroShot
- Related: [domain-model §1-§2, §7](../architecture/domain-model.md#1-identifiers), [overview §6, §10](../architecture/overview.md#6-cross-cutting-concerns), [ADR-0003](0003-separate-claim-evidence-verification.md), [ADR-0014](0014-one-python-package-two-sdk-surfaces.md)

## Context and problem statement

The proposal's Tool SDK "reports independently what the tool received, decided and changed... The agent cannot supply the tool's independent report", and the ingest API uses per-project API keys. The proposal's setup flow says "create a project, copy the API key, add two lines of SDK code to each agent and to the tool", which reads as one key. If agents and tools share one key, an agent (or a manipulated LLM caller) could post a `tool.report` and fabricate the evidence that verifies its own claim. How do we keep setup simple and still enforce independence?

## Decision drivers

- Independence of evidence is quality goal 2 and domain invariant 3.
- Setup must remain "two lines of code per component".
- Keys may leak from agent processes more readily than from a tool's server.
- Team of four: avoid heavy cryptographic infrastructure in v1.

## Considered options

1. One project key used by agents and tools.
2. Role-scoped keys: `agent` keys and `tool` keys, each tool key bound to one tool name.
3. Per-tool signed receipts (mTLS or Ed25519) verified by ingest.

## Decision outcome

Chosen option: "role-scoped keys now, signed receipts later", because only a role split makes "the agent cannot supply the tool's independent report" true, at little setup cost.

- Key formats: `csk_agent_<32 base62>` and `csk_tool_<32 base62>`; stored as SHA-256 hash plus a display prefix (the role prefix and the first 8 secret characters, e.g. `csk_agent_7Hq2b9Xa`); shown once.
- Ingest authenticates the key, checks the role against the event type, and for tool keys checks that `tool` in the event equals the key's `bound_name`. An agent key posting `tool.report` gets `403`; a tool key posting for another tool gets `403`.
- This is a small deviation from the proposal's single key: the setup page creates the agent key and the tool key together, and each component still needs two lines of code (import and configure with its key).
- Signed receipts (Ed25519 per tool key) are the planned upgrade and fit the same event ([overview §10](../architecture/overview.md#10-known-limits-and-how-the-design-leaves-room)); mTLS is not planned for v1.

## Consequences

- Good: a compromised or manipulated agent cannot write verification or evidence.
- Good: a leaked tool key can only speak for one tool.
- Bad: two key types to create, store and rotate; setup docs must make clear which goes where.
- Bad: tool records are trusted because of the key, not signed; a stolen tool key can still forge that tool's reports until it is revoked.
- Neutral: both roles use the same `chainsight` package ([ADR-0014](0014-one-python-package-two-sdk-surfaces.md)); only the key differs.

## Confirmation

- Contract test: agent-role key posting `tool.report` returns `403` (named in the overview quality goals).
- Contract test: tool key bound to `orders-db` posting a report for another tool returns `403`.
- Review check: keys are never logged; only the prefix appears.
- Setup walkthrough test: following the setup page yields a working demo with two lines per component.

## Pros and cons of the options

### One project key

- Good: matches the proposal's wording; simplest setup.
- Bad: any agent can fabricate tool reports; defeats the verification model.

### Role-scoped keys

- Good: enforces independence cheaply; limits blast radius.
- Bad: one more concept for users; trust still rests on key secrecy.

### Signed receipts (mTLS or Ed25519)

- Good: tool records are provable even if the transport is compromised.
- Bad: key distribution and verification code; too heavy for v1. How much extra setup it adds is not yet assessed.

## More information

- Proposal §5 (Tool SDK) and §7 (setup flow).
- OWASP ASI03: https://genai.owasp.org/agentic-applications-2026/asi03-identity-and-privilege-abuse/
- [ADR-0003](0003-separate-claim-evidence-verification.md), [ADR-0013](0013-metadata-only-privacy-model.md)
