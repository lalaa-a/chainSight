# ADR-0005: Describe credentials with keyed HMAC fingerprints

- Status: Accepted
- Date: 2026-12-06
- Deciders: Team zeroShot
- Related: [context-propagation §6-§8](../architecture/context-propagation.md#6-describing-a-credential), [domain-model §1, §6](../architecture/domain-model.md#1-identifiers), [findings-rules F2](../architecture/findings-rules.md), [ADR-0004](0004-context-propagation-a2a-metadata-and-w3c-headers.md), [ADR-0013](0013-metadata-only-privacy-model.md)

## Context and problem statement

To detect forwarding or sharing of a credential (F2) and to compare held scopes with required scopes (F1, F3), ChainSight must recognise "the same credential at two agents" and know its scopes. The scope excludes storing raw tokens. How can the SDK describe a credential so that equality and scopes are observable, while the credential itself never leaves the process?

## Decision drivers

- Never store or transmit tokens, keys or passwords.
- Equality comparison across agents within a project.
- Resistance to guessing: low-entropy credentials exist (for example a default admin ID, kagent #3052).
- No cross-project correlation of fingerprints.
- Observe only: ChainSight must not validate or authorize credentials.

## Considered options

1. Store tokens (even briefly).
2. Plain SHA-256 of the credential.
3. HMAC-SHA256 with a per-project secret salt, truncated to 80 bits.
4. No credential information at all.

## Decision outcome

Chosen option: "keyed HMAC fingerprint", because it supports equality checks without storing the credential and cannot be confirmed by dictionary guessing without the salt.

- `fp = "fp_" + hex(HMAC-SHA256(project_fingerprint_salt, credential_bytes))[:20]`, computed in-process (20 hex characters is 80 bits).
- The salt is a per-project secret. The SDK fetches it once with its key via `GET /v1/sdk/config` and keeps it in memory. Rotating it starts a new `salt_epoch`; F2 compares fingerprints only within one epoch.
- For a JWT, the SDK decodes the payload without verifying the signature and keeps only `scope`/`scp`, `aud`, the `act` (RFC 8693 actor) chain and `exp`. `sub` is never stored; at the root it becomes `principal_ref`.
- For opaque credentials, the developer declares scopes (`cs.credential(value, scopes=[...], kind="own")`); otherwise `scope_source` is `unknown`.
- `kind` (`own`, `exchanged`, `forwarded`, `shared`, `unknown`) is classified by the SDK and re-checked server-side.

## Consequences

- Good: the database holds no credential; a leak yields fingerprints that cannot be reversed or matched without the salt.
- Good: same credential at two agents is detectable (S3, S7); requested versus granted scopes pinpoint the WSO2 #49 pattern.
- Bad: an SDK holding the salt can fingerprint guesses of its own project's credentials; the salt is secret per project and shown to no browser.
- Bad: salt rotation breaks cross-epoch comparisons; F2 results across a rotation are partial.
- Bad: unverified JWT decoding means a forged token would be described as claimed. This is acceptable because ChainSight observes and never authorizes.
- Neutral: an 80-bit truncation is enough for equality within one project; any collision probability beyond that is not measured here.

## Confirmation

- Canary-secret test: after the demo suite, scan the entire database for the canary token strings; none may appear ([overview quality goal 1](../architecture/overview.md#quality-goals-in-priority-order)).
- Unit tests: fingerprint is stable per salt, differs after rotation and never contains credential text; JWT parsing keeps only the allowed claims and drops `sub`.
- Scenario tests S3 and S7 produce the F2 findings in the oracle.
- Ingest schema rejects any field outside the credential object's allow-list.

## Pros and cons of the options

### Store tokens

- Good: maximum information.
- Bad: violates scope and the privacy goal; makes ChainSight a high-value target.

### Plain SHA-256

- Good: simple, no salt distribution.
- Bad: low-entropy credentials can be confirmed by guessing; fingerprints match across projects.

### HMAC-SHA256 with per-project salt, 80 bits

- Good: keyed, stable, project-scoped.
- Bad: salt distribution and rotation to manage.

### No credential information

- Good: nothing to leak.
- Bad: F1, F2 and F3 cannot work.

## More information

- RFC 8693 (OAuth 2.0 Token Exchange): https://www.rfc-editor.org/rfc/rfc8693
- MCP security best practices (token passthrough): https://modelcontextprotocol.io/specification/2025-11-25/basic/security_best_practices
- OWASP ASI03, identity and privilege abuse: https://genai.owasp.org/agentic-applications-2026/asi03-identity-and-privilege-abuse/
- [ADR-0013](0013-metadata-only-privacy-model.md)
