# Security and privacy

> **Status:** Draft for Round 2 · **Owner:** WS2

How ChainSight protects the data it holds and what it assumes about attackers. Not legal advice. Canonical inputs: [domain-model.md](domain-model.md), [context-propagation.md](context-propagation.md), [overview.md](overview.md). Decisions: [ADR-0002](../decisions/0002-observe-and-verify-only-fail-open.md), [ADR-0005](../decisions/0005-credential-fingerprints-keyed-hmac.md), [ADR-0006](../decisions/0006-role-scoped-ingest-keys.md), [ADR-0008](../decisions/0008-postgres-store-and-job-queue.md), [ADR-0013](../decisions/0013-metadata-only-privacy-model.md), [ADR-0016](../decisions/0016-dashboard-auth-local-accounts.md). SDK side: [sdk-design.md](../sdk/sdk-design.md).

## 1. Security model in one paragraph

ChainSight observes and verifies; it never sits in a request path and never authorizes ([ADR-0002](../decisions/0002-observe-and-verify-only-fail-open.md)). It stores metadata only. Agent statements are **untrusted by design**: a claim is stored as a claim. Only a tool-role key bound to one tool can write that tool's record ([ADR-0006](../decisions/0006-role-scoped-ingest-keys.md)). Trust in a tool record is trust in the tool's key, not a cryptographic proof (see open items).

## 2. Data inventory

| Data | Examples | Written by | Stored in | Retention |
|---|---|---|---|---|
| Raw events | The eight event types (`run.started`, `hop.sent`, `hop.received`, `credential.exchanged`, `step.started`, `step.finished`, `claim.reported`, `tool.report`) as validated JSON | API (from SDKs) | `raw_events` (JSONB) | Project `retention_days`; default 14 days hosted (self-host: configurable) |
| Projections | Runs, hops, steps, invocations, claims, verifications, evidence | API projector | Postgres tables | Purged with their run |
| Findings, permission usage | `authority_lost`, per-agent held vs used | Worker | Postgres tables | Findings with their run; permission usage aggregates are counts without run IDs, kept for `max(retention_days, 35)` days (Proposed) so the 30-day permissions window survives shorter run retention |
| Credential descriptions | `fp`, `kind`, scopes, `aud`, `act_chain`, `expires_at`, `salt_epoch` | SDKs | Inside events and projections | As above |
| Principal | `principal_ref` (`u_` + 12 hex), optional `principal_alias` (≤ 64 chars) | Root Agent SDK | `runs` | As above |
| Tool manifest | Operations, required scopes, effect | Tool SDK | `tool_operations` | Until the project is deleted |
| Evidence | `resource_ref`, `version_before`, `version_after`, `digest_after` | Tool SDK | `evidence` | As raw events |
| Project and key records | Name, slug, `fingerprint_salt`, key `prefix`, `key_hash`, `role`, `bound_name`, `revoked_at` | Dashboard | Postgres | Until deleted or revoked and purged |
| Dashboard accounts | Email, password hash, sessions | Dashboard | Postgres | Until the account is deleted |
| Operational logs | Request IDs, status codes, rejection reasons, never bodies or `Authorization` headers | API, worker | Container logs | Host policy (Proposed: 14 days) |

## 3. What never leaves the process

| Never leaves | Why it is safe |
|---|---|
| Tokens, API keys, passwords, cookies, `Authorization` headers | Only an HMAC fingerprint, parsed scopes, `aud`, `act` chain and `exp` are sent |
| JWT `sub` and every other claim | `sub` only feeds `principal_ref` at the root |
| Prompts, message parts, tool arguments and results | The SDK has no code path that reads them ([sdk-design §6.6](../sdk/sdk-design.md#66-privacy-guards)) |
| Record contents behind an effect | Only `sha256` of canonical JSON, computed locally |
| Raw idempotency keys, subject identifiers | Keyed fingerprints only (Proposed for idempotency keys) |
| The fingerprint salt | Held by the server; SDKs fetch it with their key and keep it in memory only |

Enforcement: allow-listed event builders in the SDK, `extra=forbid` plus size caps in ingest, and a canary-secret test that scans the database after the demo suite ([overview quality goal 1](overview.md#quality-goals-in-priority-order)).

## 4. Trust boundaries

```mermaid
flowchart LR
    subgraph cust["Customer runtime (customer trust domain)"]
        agent["Agent + Agent SDK"]
        tool["Tool + Tool SDK"]
        idp["Identity provider"]
    end
    subgraph cs["ChainSight (our trust domain)"]
        api["API: key auth, role check, validation"]
        worker["Worker"]
        db[("PostgreSQL")]
        web["Dashboard BFF"]
    end
    dev([Developer browser])
    attacker(["Untrusted: network, compromised agent, other tenants"])

    agent -- "B1 HTTPS, agent key" --> api
    tool -- "B2 HTTPS, tool key" --> api
    dev -- "B3 HTTPS, session cookie" --> web
    web -- "B4 internal, server-side" --> api
    api --> db
    worker --> db
    agent -. "token exchange, not observed by ChainSight servers" .-> idp
    attacker -. "B5 any of the above" .-> api
```

| Boundary | Crossing rule |
|---|---|
| B1 agent → ingest | Valid agent key; may write agent event types only |
| B2 tool → ingest | Valid tool key; may write `tool.report` and its own manifest only, for its `bound_name` |
| B3 browser → dashboard | Local-account session cookie, TLS |
| B4 BFF → API | Server-side only; the browser never sees an API credential |
| B5 | All input is hostile until validated and scoped by `project_id` |

## 5. STRIDE threat table

STRIDE letters: S spoofing, T tampering, R repudiation, I information disclosure, D denial of service, E elevation of privilege.

| # | Threat | STRIDE | Controls | Residual risk |
|---|---|---|---|---|
| 1 | **SDK → ingest channel**: interception or modification of events in transit | T, I | TLS required for non-localhost URLs (SDK warns on `http://` to a non-loopback host); events carry no secrets; idempotent ingest | A network attacker with a rogue CA could alter metadata; no per-event signature in v1 |
| 2 | **Key theft**: attacker obtains an agent or tool key | S, E | Keys hashed at rest, shown once; role-scoped; tool key bound to one tool; revocation and rotation (§6); keys live in env or secret store, never in the repo (secret scanning in CI) | A stolen tool key can forge that tool's records until revoked. A stolen key also fetches the project salt (see 7) |
| 3 | **Spoofed tool reports**: an agent, or anyone, writes verification to make a claim look verified | S, E | Role check: agent key posting `tool.report` gets 403 (contract test); tool key must match `bound_name`; manifests only from the bound tool | Compromised tool process is trusted. Signed receipts are an open item |
| 4 | **Malicious or manipulated agent claims** (prompt-injected agent says "done") | S, R | Expected, not a vulnerability: claims are stored separately and compared with the tool's record; `completed` with no tool record is `unverified`; claims never produce `verified` ([domain-model §7](domain-model.md#7-invariants)) | An agent can also omit events; missing hops show as broken chains. Telemetry gaps are labelled, not blamed |
| 5 | **Cross-tenant access** | I, E | Every table has `project_id`; one repository layer adds the scope to every query; key resolves to exactly one project; cross-project tests in CI; UUID project IDs | Application-level scoping can have bugs; Postgres RLS is an open item |
| 6 | **Database compromise** | I | No credentials, prompts or payloads stored; fingerprints are keyed HMACs, so a guessed credential cannot be confirmed without the salt; `principal_ref` is pseudonymous; keys stored as SHA-256 hashes; passwords hashed with a slow KDF (argon2id or bcrypt; verify library defaults) | Salt is in the same database, so a full dump allows offline guessing of low-entropy credentials. Mitigation: store the salt encrypted with a key from the environment (Proposed) |
| 7 | **Fingerprint linkability and salt rotation**: same fp reveals reuse across runs; anyone with a project key can compute fps | I | Salt is per project, so fps do not match across projects; truncated to 80 bits; rotation starts a new `salt_epoch` and F2 compares within one epoch only; salt endpoint requires a valid key | Within a project, reuse is visible by design (that is F2). After rotation, history is not linkable across epochs. Salt compromise: rotate and treat prior fps as guessable |
| 8 | **Alias misuse**: personal data placed in `principal_alias` | I | 64-character cap; opt-in; SDK warns on email-shaped values; docs say "synthetic or role labels only"; ingest rejects values with `@` (Proposed); retention applies | Cannot detect all names; guidance only |
| 9 | **Dashboard session attacks**: theft, fixation, CSRF, brute force | S, E | Session cookie `HttpOnly`, `Secure`, `SameSite=Lax` or stricter; server-side session store with rotation on login; CSRF token or same-site plus origin check on state changes; login rate limiting and lockout backoff; BFF keeps API credentials server-side ([ADR-0016](../decisions/0016-dashboard-auth-local-accounts.md), [ADR-0010](../decisions/0010-nextjs-dashboard-with-bff.md)) | Local accounts only; no MFA in v1 |
| 10 | **Ingest abuse and DoS**: floods, oversized batches, hash-collision of `event_id`s | D | Body caps (500 events, 512 KB, decompressed size capped to defeat gzip bombs); per-key rate limits (Proposed values set at build); validation before DB work; idempotent writes; bounded SDK queue protects the customer, not us | Free-tier hosts have small capacity; an attacker with a valid key can fill a project's quota |
| 11 | **Supply chain**: malicious dependency or SDK release | T, E | Pinned lockfiles; Dependabot or equivalent; CI audit (`pip-audit`, `npm audit`); minimal SDK dependencies (`httpx`); release from CI with 2FA-protected maintainers; the SDK sends only allow-listed fields, bounding what a compromised version could exfiltrate from ChainSight events (not from the host) | A compromised SDK runs inside the customer process with that process's privileges; the proposal risk register treats this as a standard library-trust risk |
| 12 | **Repudiation of dashboard actions** (who revoked a key?) | R | Not logged in v1 | Open item: audit log |

## 6. API key management

| Aspect | Design |
|---|---|
| Format | `csk_agent_<32 base62>` or `csk_tool_<32 base62>` ([domain-model §1](domain-model.md#1-identifiers)); about 190 bits of randomness from a CSPRNG |
| At rest | `SHA-256(key)` in `key_hash` (the key is high-entropy, so a fast hash is adequate); plus a display `prefix`: the role prefix and the first 8 secret characters (`csk_agent_7Hq2b9Xa`) |
| Display | Only the prefix and creation date after creation; the full key is **shown once** |
| Roles | `agent` writes agent events; `tool` writes `tool.report` and its manifest, `bound_name` fixed at creation |
| Revocation | `revoked_at` set from the dashboard; effective for new requests immediately (key lookups are not cached longer than 60 s, Proposed); ingest answers 401 |
| Rotation | Create a new key, deploy it, revoke the old one; two active keys per name allowed during overlap |
| Transport | `Authorization: Bearer`; never in URLs; redacted from logs |
| Compromise response | Revoke, rotate; if the key could read the salt, consider salt rotation (§7) |

## 7. Salt and fingerprint management

The per-project `fingerprint_salt` is generated server-side (CSPRNG, 32 bytes), returned only by `GET /v1/sdk/config` to valid keys, and never shown in the dashboard. Rotation (Proposed): dashboard action increments `salt_epoch`; SDKs refetch at start and periodically (Proposed: hourly); events carry their `salt_epoch`; the old salt is kept only as long as needed to interpret in-flight events, then deleted.

## 8. Retention and deletion

| Item | Behaviour |
|---|---|
| Default | 14 days, on the hosted demo and for self-host (`CHAINSIGHT_DEFAULT_RETENTION_DAYS`) |
| Per project | `retention_days` in project settings |
| Mechanism | Worker retention job deletes runs, projections, findings and raw events past the window, in batches; permission usage aggregates after `max(retention_days, 35)` days |
| Manual deletion | Per run and per project (project deletion cascades); keys revoked first |
| Backups | Self-host operators own backups; deleted data persists in backups until they expire |
| Export | Run export from the dashboard; contains only data in §2 |

## 9. Self-hosting

Self-hosting keeps all data in the operator's Postgres. Operator responsibilities: TLS termination, secret generation (DB password, bootstrap admin password, optional salt-encryption key), backups, upgrades, network exposure (Postgres is not published; only `web` and `api` are). See [deployment.md](deployment.md).

## 10. Relation to external guidance

| Reference | Relation |
|---|---|
| OWASP Agentic Security Initiative, ASI03 (identity and privilege abuse) | ChainSight makes the abuse visible: authority lost or widened at handoffs (F1, F3), forwarded or shared credentials (F2). It detects after the fact; it does not prevent. Confirm the current ASI03 wording against the published OWASP document |
| MCP authorization guidance on token passthrough | The MCP specification's security guidance advises that servers must not accept tokens not issued for them and clients must not pass tokens through. F2 `credential_forwarded` detects that pattern by comparing fingerprints and `aud` across hops. Confirm the exact current text against the spec version in use |
| RFC 8693 | `credential.exchanged` records requested vs granted scopes; the SDK does not perform exchanges itself |

## 11. Pseudonymisation note (GDPR-style, not legal advice)

`principal_ref` is a keyed HMAC of the subject: pseudonymous, not anonymous, because whoever holds the salt and a candidate subject can recompute it. Treat it as personal data when the subject is a person. Keep names and emails out of `principal_alias`. Data minimisation (metadata only), retention limits and deletion by run or project support typical GDPR-style obligations, but responsibility for lawful basis, controller and processor roles, and data-subject requests stays with whoever operates the instance. Have counsel review before processing real personal data. The hackathon demo uses synthetic data only.

## 12. Open items

| Item | Note |
|---|---|
| Signed tool receipts | Ed25519 signature per tool key over the `tool.report`; removes trust in transport and ingest for evidence |
| Row-level security | Postgres RLS as defence in depth for tenant scoping |
| Audit log of dashboard actions | Key creation, revocation, salt rotation, deletions, logins |
| Salt encryption at rest | Envelope encryption of `fingerprint_salt` (see threat 6) |
| MFA / SSO for the dashboard | Out of scope for v1 ([ADR-0016](../decisions/0016-dashboard-auth-local-accounts.md)) |
| Per-key rate limit values | Set from load tests |
