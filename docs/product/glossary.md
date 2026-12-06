# Glossary

> **Status:** Draft for Round 2 · **Owner:** WS4 (demo, testing and documentation) · Canonical definitions live in the linked sections; this page only summarises them. Wire format: `snake_case` keys, lowercase enum strings.

Links: DM = [domain-model](../architecture/domain-model.md), CP = [context-propagation](../architecture/context-propagation.md), FR = [findings-rules](../architecture/findings-rules.md), OV = [overview](../architecture/overview.md).

| Term | Definition | Canonical |
|---|---|---|
| **A2A** | Agent2Agent protocol. Agents delegate tasks to one another; the A2A server, not the caller, creates the task ID. ChainSight rides on it as an extension. | [CP §3](../architecture/context-propagation.md#3-carrying-it-over-a2a) |
| **act claim** | The RFC 8693 actor (`act`) claim in a JWT, naming who is acting on behalf of the subject. Its presence marks a credential as `exchanged`; ChainSight keeps it as `act_chain`. | [DM §6](../architecture/domain-model.md#6-authority-model) |
| **added scopes** | `delegated − held` at a hop (derived). | [DM §6](../architecture/domain-model.md#6-authority-model) |
| **agent** | A named, developer-chosen agent seen in a project (for example `billing-agent`). Names match `^[a-z0-9][a-z0-9._-]{0,62}$`. | [DM §2](../architecture/domain-model.md#2-entities) |
| **agent key** | Ingest key with role `agent` (`csk_agent_…`). Cannot write tool records. | [DM §1](../architecture/domain-model.md#1-identifiers) |
| **alias** (`principal_alias`) | Optional, opt-in non-personal label (up to 64 characters) for the principal, such as `demo-operator`. | [CP §8](../architecture/context-propagation.md#8-principal) |
| **attempt** | One try of a step. Retries share one `step_id`; `cs.attempt` starts at 1. The tool records each attempt it sees as an invocation. | [CP §4](../architecture/context-propagation.md#4-carrying-it-over-plain-http-agent--tool-or-non-a2a-agents) |
| **authority changed** (`authority_changed`) | Derived hop flag: scopes were removed or added, or the credential kind changed. Narrowing alone is normal, not a finding. | [DM §6](../architecture/domain-model.md#6-authority-model) |
| **baggage** | W3C Baggage header carrying `cs.*` entries (`cs.chain`, `cs.principal`, `cs.attempt`) on agent-to-tool calls. | [CP §4](../architecture/context-propagation.md#4-carrying-it-over-plain-http-agent--tool-or-non-a2a-agents) |
| **chain** | Ordered agent names so far, caller last (for example `support-agent>billing-agent`); at most 16 names. | [CP §2](../architecture/context-propagation.md#2-the-envelope) |
| **chain broken** | Marker on a hop with `hop.sent` but no matching `hop.received` before settlement: context lost, or the call never arrived. | [CP §5](../architecture/context-propagation.md#5-when-context-is-missing) |
| **claim** | What an agent says about a run, hop or step: `ClaimStatus` `running`, `completed`, `failed`, `indeterminate`. The agent's word; never verification. | [DM §2–3](../architecture/domain-model.md#3-canonical-enums) |
| **claimed effect** (`claimed_effects[]`) | `{tool, operation, resource_ref}` a `completed` hop claim says happened; must match a tool record in the hop subtree or F4 `claim_unverified` is raised. | [DM §4](../architecture/domain-model.md#4-step-verdict) |
| **context envelope** | The small JSON object (`v`, `trace_id`, `hop_id`, `chain`, `principal_ref`, optional `principal_alias`) carried on every call. | [CP §2](../architecture/context-propagation.md#2-the-envelope) |
| **credential** | What an agent or tool attaches or receives (token, API key, service-account key). Described by fingerprint, kind and scopes; never sent. | [CP §6](../architecture/context-propagation.md#6-describing-a-credential) |
| **credential kind** (`CredentialKind`) | `own`, `exchanged`, `forwarded`, `shared`, `unknown`: how an outbound credential relates to the caller's inbound one. `own` is the agent's own; `exchanged` came from a recorded token exchange or has an `act` claim; `forwarded` has the same fingerprint as the inbound one; `shared` is server-derived when an `own` fingerprint is used by two or more agents; `unknown` is unobserved or unclassifiable. | [DM §6](../architecture/domain-model.md#6-authority-model) |
| **delegated scopes** | Scopes of the credential actually attached to the outbound call, that is, what the callee will hold. | [DM §6](../architecture/domain-model.md#6-authority-model) |
| **evidence** | What the tool changed, as checkable facts: effect kind, `resource_ref`, `version_before`, `version_after`, `digest_after`, `idempotency.replayed`. Written only by the tool. | [DM §2](../architecture/domain-model.md#2-entities) |
| **exchange** | A token exchange (RFC 8693) recorded as `credential.exchanged` with requested versus granted scopes. | [CP §7](../architecture/context-propagation.md#7-classifying-the-credential-on-an-outbound-call) |
| **finding** | A rule's explanation of something wrong or risky, with `rule` (F1–F5), `code`, `severity`, subject, title, explanation, suggested fix, evidence event IDs and `ruleset_version`. Codes: `authority_lost`, `credential_forwarded`, `credential_shared`, `excess_privilege`, `claim_contradicted`, `claim_unverified`, `duplicate_effect`, `outcome_unknown`. | [FR §3, §5](../architecture/findings-rules.md#5-the-rules) |
| **fingerprint** (`fp`) | `fp_` + 20 hex: truncated keyed HMAC-SHA256 of a credential under the project salt, computed in-process. | [CP §6](../architecture/context-propagation.md#6-describing-a-credential) |
| **held scopes** | Scopes of the credential the caller held when it made the call. | [DM §6](../architecture/domain-model.md#6-authority-model) |
| **hop** | One agent-to-agent delegation, identified by a caller-generated `hop_id`. | [DM §2](../architecture/domain-model.md#2-entities) |
| **identity scopes** | `openid`, `profile`, `email`, `offline_access`: ignored by F3 (project-configurable). | [FR §4](../architecture/findings-rules.md#4-shared-definitions) |
| **invocation** | One attempt the tool actually received (`invocation_id`). | [DM §1](../architecture/domain-model.md#1-identifiers) |
| **MCP** | Model Context Protocol. Its security guidance warns against token passthrough. | [vision §3.2](vision.md#32-published-sources) |
| **orphan run** | A run started by a callee that received no ChainSight context (`context: missing`). | [CP §5](../architecture/context-propagation.md#5-when-context-is-missing) |
| **principal** | The user on whose behalf the run executes; represented only by `principal_ref`. | [CP §8](../architecture/context-propagation.md#8-principal) |
| **principal_ref** | `u_` + 12 hex: keyed HMAC of the subject, set at the root agent. No names or emails. | [DM §1](../architecture/domain-model.md#1-identifiers) |
| **removed scopes** | `held − delegated` at a hop (derived). A removed scope becomes a finding only when a later step needs it (F1). | [DM §6](../architecture/domain-model.md#6-authority-model) |
| **requested scopes** | Scopes the caller asked for on the callee's behalf (token-exchange request or declared task needs). | [DM §6](../architecture/domain-model.md#6-authority-model) |
| **RFC 8693** | OAuth 2.0 Token Exchange. The recommended alternative to forwarding a token; ChainSight observes it and never performs it. | [FR F2](../architecture/findings-rules.md#5-the-rules) |
| **rule, ruleset version** | Deterministic checks F1–F5. `ruleset_version` (currently `1.0.0`) is stored on each finding; a version change re-evaluates retained runs. | [FR header, §2](../architecture/findings-rules.md#2-when-rules-run) |
| **run** | One end-to-end workflow started by a principal. A run is a trace (`trace_id`). | [DM §2](../architecture/domain-model.md#2-entities) |
| **run status** (`RunStatus`) | `running`, `failed`, `unverified`, `flagged`, `verified`, evaluated in that order, first match wins. | [DM §5](../architecture/domain-model.md#5-run-status) |
| **salt epoch** (`salt_epoch`) | Counter that increments when the project fingerprint salt is rotated; F2 compares fingerprints only within one epoch. | [CP §6](../architecture/context-propagation.md#6-describing-a-credential) |
| **sensitive scopes** | Project-configurable patterns (defaults `hr:*`, `customers:*`, `payments:*`, `*:admin`, `admin:*`, `*:delete`) that raise F3 severity. | [FR §4](../architecture/findings-rules.md#4-shared-definitions) |
| **settlement** | When a run is closed for analysis: root claim terminal and quiet for `settle_after_s` (default 10 s), or 120 s idle, or 15 min after start. A late event re-opens it. | [DM §5](../architecture/domain-model.md#5-run-status) |
| **step** | One logical tool operation requested by an agent (`step_id`), across all its attempts. | [DM §2](../architecture/domain-model.md#2-entities) |
| **telemetry gap** | Dropped SDK events reported to ingest; `unverified` verdicts are then labelled "possible telemetry gap" instead of blaming the agent. | [DM §7](../architecture/domain-model.md#7-invariants) |
| **token passthrough** | An agent forwarding the token it received to the next agent unchanged. Detected as F2 `credential_forwarded`. | [FR F2](../architecture/findings-rules.md#5-the-rules) |
| **tool** | A resource server (for example the orders database) that declares operations and reports its own records. | [DM §2](../architecture/domain-model.md#2-entities) |
| **tool key** | Ingest key with role `tool` (`csk_tool_…`), bound to one tool name. | [DM §1](../architecture/domain-model.md#1-identifiers) |
| **tool manifest** | The tool's declared operations with `required_scopes` and `effect`, published with `PUT /v1/tools/{tool}/manifest`. | [DM §2](../architecture/domain-model.md#2-entities) |
| **tool report** (`tool.report`) | The Tool SDK's independent event: what the tool received, decided and changed, with evidence. Only a tool-role key can write it. | [OV §5](../architecture/overview.md#5-runtime-view-in-one-paragraph) |
| **trace** (`trace_id`) | 32 lowercase hex W3C trace ID created at the root agent; one per run. | [DM §1](../architecture/domain-model.md#1-identifiers) |
| **traceparent** | W3C Trace Context header. Its parent-id is the `step_id` (tool calls) or `hop_id` (agent calls). | [CP §4](../architecture/context-propagation.md#4-carrying-it-over-plain-http-agent--tool-or-non-a2a-agents) |
| **verdict** (`Verdict`) | ChainSight's judgement of a step: `verified` (the tool established the outcome, which agrees with or resolves the claim; not the same as success), `contradicted`, `unverified` (claim without tool record), `indeterminate`. | [DM §4](../architecture/domain-model.md#4-step-verdict) |
| **verification** | The tool's own record of what it received and decided: `decision` (`allowed`/`denied`), `reason_code`, `missing_scopes`, `outcome`. Also the general act of comparing claim with tool record. | [DM §2](../architecture/domain-model.md#2-entities) |
