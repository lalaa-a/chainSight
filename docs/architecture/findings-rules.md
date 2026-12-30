# Findings rules (F1–F5)

> **Status:** Accepted for v1 · **Ruleset version:** `1.0.0` · **Canonical:** yes — the scenario catalogue in §7 is the test oracle for the demo suite and the dashboard fixtures.

Findings turn stored facts into sentences a developer can act on: *"Write permission was removed at billing-agent → orders-agent."* The engine is deliberately simple: five deterministic rules, no machine learning (out of scope for v1, [ADR-0009](../decisions/0009-deterministic-versioned-rules-engine.md)).

## 1. Principles

1. **Deterministic.** `findings = evaluate(run_graph, tool_manifests, project_settings, history, ruleset_version)`. Same input, same output, same `finding_id`.
2. **Explainable.** Every finding has a one-line title, a plain-language explanation, a suggested fix and the `event_id`s it rests on. The dashboard links each finding to the hop or step it is about.
3. **Conservative wording.** Say what the evidence shows. A fingerprint match is "used the same credential"; it becomes "forwarded" only when a hop record shows the hand-over.
4. **Claims are inputs, not truth.** A rule may read a claim only to compare it with a tool record.
5. **Gaps are not guilt.** If an emitter reported dropped events for the run, `unverified` findings say "possible telemetry gap".

## 2. When rules run

| Trigger | Rules | Scope |
|---|---|---|
| Run settles ([domain-model §5](domain-model.md#5-run-status)) | F1, F2 (forwarded), F3 (run-level), F4, F5 | One run |
| Late event re-opens a settled run | All run rules, recomputed | One run; findings replaced atomically |
| Nightly job and permissions-report request | F2 (shared, cross-run), F3 (agent window) | Project, window (default 30 days) |
| Ruleset version change | All | Re-evaluate retained runs in the background |

## 3. Finding shape

```json
{
  "finding_id": "fnd_5c1e9a0b2d7f",
  "rule": "F1",
  "code": "authority_lost",
  "severity": "high",
  "subject": { "type": "hop", "id": "b7ad6b7169203331" },
  "title": "orders:write was removed at billing-agent → orders-agent",
  "explanation": "billing-agent held orders:write, but the credential it passed to orders-agent did not include it (token exchange requested orders:read orders:write, granted openid orders:read). orders-agent then called orders.refund, which needs orders:write, and orders-db denied it.",
  "suggested_fix": "Check the token-exchange policy for audience orders-agent: it must grant orders:write.",
  "evidence_event_ids": ["0193a6f2-…", "0193a6f2-…"],
  "ruleset_version": "1.0.0"
}
```

The ids in this sample are illustrative, not computed. `finding_id` = `fnd_` + first 12 hex of `sha256(rule|code|subject.type|subject.id|key)`, where `key` is the scope or effect involved, so links stay stable when a run is recomputed. `subject.type` is one of `hop`, `step`, `agent`, `run`.

## 4. Shared definitions

- **Scope match.** Exact string match; a held scope ending in `:*` matches any scope with that prefix (`orders:*` ⊇ `orders:write`).
- **Identity scopes** `openid`, `profile`, `email`, `offline_access` are ignored by F3 (project-configurable).
- **Sensitive scopes** (project-configurable, defaults): `hr:*`, `customers:*`, `payments:*`, `*:admin`, `admin:*`, `*:delete`.
- **Required scopes of a step** `R(s)`: from the tool's own report (`decision.required_scopes`) if present, otherwise the tool manifest for `s.operation`.
- **Path** `P(s)`: the hops from the root agent down to the agent that called the tool, in causal order.
- **Needed scopes of an agent in a run** `needed(a)` = required scopes of `a`'s allowed steps ∪ `requested_scopes` on `a`'s outbound hops ∪ scopes `a` delegated that were later needed downstream ∪ `declared_needs(a)`.

---

## 5. The rules

### F1 — Authority lost at a handoff · `authority_lost`

*Finding shown: "Write permission was removed at B→C". Detected as: the first hop where a scope the operation requires is no longer held.*

```text
for each step s, for each r in R(s):
    if r is held by s.agent's credential: continue
    h = first hop in P(s) where r ∈ h.held_scopes and r ∉ h.delegated_scopes
    if h:   emit authority_lost(subject = hop h, key = r)
    elif r ∉ held_scopes of the root agent:
            emit authority_lost(subject = run, key = r, variant = "never_granted")
dedupe on (subject, key)
```

| Severity | When |
|---|---|
| high | a step that needed `r` was **denied** with `r` in `missing_scopes` |
| medium | the step needing `r` has no tool record (outcome `unknown`) |
| low | the step **succeeded** although `r` was not held — the tool did not enforce it or its manifest is wrong |

- **Title:** `{r} was removed at {from} → {to}` · never-granted variant: `{r} was never granted to {root_agent}`.
- **Explanation** adds the exchange when one was recorded: *"token exchange requested `orders:read orders:write`, granted `openid orders:read`"* — the cause in WSO2 iam-ai-samples #49.
- **Fix:** check the exchange policy or delegation code at that hop.
- **Edge cases.** If `context = missing` on a hop in `P(s)`, the path is broken: the finding attaches to the last hop with context and says "chain context was lost after {agent}".

### F2 — Token forwarded or shared · `credential_forwarded`, `credential_shared`

*Finding shown: "B and C used the same credential". Detected as: the same fingerprint at two agents.*

```text
# within a run
for each hop h:
    if h.credential.fp == inbound_fp(h.from_agent) and h.to_agent ∉ h.credential.aud:
        emit credential_forwarded(subject = hop h, key = fp)          # passthrough
for each pair of distinct agents (x, y) in the run:
    if some fp is used as `own` by both x and y:
        emit credential_shared(subject = agent x, key = fp, agents = [x, y])

# nightly, across the window
group `own` fingerprints by fp; any fp used by ≥ 2 agents → credential_shared
```

| Code | Severity | Title | Fix |
|---|---|---|---|
| `credential_forwarded` | high | `{x} and {y} used the same credential` | Exchange the token for one scoped to `{y}`'s task (RFC 8693) instead of forwarding it. MCP security guidance forbids token passthrough |
| `credential_shared` | medium | `{x} and {y} share one credential` | Give each agent its own credential so the tool can tell them apart |

The explanation lists what the receiving agent can now do (the credential's scopes) and, for JWTs, notes an audience that does not name the receiver.

### F3 — More access than needed · `excess_privilege`

*Finding shown: "C holds hr:read and has never used it". Detected as: held scopes compared with observed use and the operation's declared needs.*

**Run level** (shown on the run page):

```text
for each agent a in the run, excluding the user credential held by the root agent:
    unused = held(a) − needed(a) − identity_scopes
    if unused ≠ ∅ and (credential_kind(a) ∈ {forwarded, shared} or unused ∩ sensitive ≠ ∅):
        emit excess_privilege(subject = agent a, key = sorted(unused))
```

**Agent window** (shown in the permissions report):

| Column | Definition over the window |
|---|---|
| `granted` | ∪ scopes held by the agent |
| `used` | ∪ scopes exercised: required by its allowed steps, or delegated and exercised downstream |
| `requested_only` | requested for downstream work that a downstream step required, but never exercised (e.g. the exchange dropped it). A broad request that no step needed is `unused`, not `requested_only` |
| `unused` | `granted − used − requested_only − identity_scopes` |
| `suggested` | `used ∪ requested_only ∪ declared_needs` — the narrower set to grant |
| `runs_observed`, `confidence` | confidence is `low` under 5 runs: rarely-run operations may be missing |

The window is computed from daily aggregates (counts per agent, scope and day), which are kept for `max(retention_days, 35)` days, so a 30-day window works even when runs themselves are kept for 14 days.

Severity: `medium` if `unused` contains a sensitive scope, otherwise `low`. Title: `{a} holds {scopes} and has never used {it|them}`. The suggested set is a recommendation for a human, never applied automatically (v1 observes only).

### F4 — Agent's claim not trusted · `claim_contradicted`, `claim_unverified`

*Finding shown: "C said done; the tool denied it". Detected as: the agent's claim compared with the tool's verification.*

```text
for each step s:                         # verdict table: domain-model §4
    verdict(s) == contradicted → emit claim_contradicted(subject = step s)
    verdict(s) == unverified   → emit claim_unverified(subject = step s)
for each hop claim c with status completed, for each e in c.claimed_effects:
    match = invocation in subtree(c.hop) with same tool, operation, resource_ref
    if no match:                         emit claim_unverified(subject = hop c.hop, key = e)
    elif match.outcome ≠ succeeded and no step-level F4 exists for it:
                                         emit claim_contradicted(subject = hop c.hop, key = e)
```

| Code | Severity | Title example |
|---|---|---|
| `claim_contradicted` | high | `orders-agent said the refund was done; orders-db denied it` |
| `claim_contradicted` (claimed `failed`, tool committed) | medium | `orders-agent reported failure, but orders-db changed orders/57` |
| `claim_unverified` | medium | `orders-agent said it read orders/19; no orders-db record exists` |

The explanation always states the three records: claim (status, time), tool decision and reason, record change (`v7 → v7` = unchanged).

### F5 — Retries and timeouts · `duplicate_effect`, `outcome_unknown`

*Findings shown: "Refund ran twice" / "outcome unknown". Detected as: two distinct changes confirm a duplicate effect; a timeout without evidence stays indeterminate.*

```text
for each step s:
    effects = { (resource_ref, version_before, version_after) of invocations
                with outcome = succeeded, effect ≠ none, idempotency.replayed = false }
    if |effects| ≥ 2: emit duplicate_effect(subject = step s, key = |effects|)
    if outcome(s) = unknown and (s.attempts > 0 or claim(s) ∈ {indeterminate, failed:timeout}):
        emit outcome_unknown(subject = step s)
```

| Code | Severity | Title example | Fix |
|---|---|---|---|
| `duplicate_effect` | high | `Refund ran twice on orders/73` | Send an idempotency key; the Tool SDK then records the second attempt as `replayed` |
| `outcome_unknown` | medium | `Outcome unknown: orders.refund on orders/80 timed out` | Check the record directly; the step stays `indeterminate` until a tool record arrives |

A retry that the tool de-duplicated (`replayed = true`) is **not** a finding; the step detail shows "retry de-duplicated by the tool".
*v1.1 candidate:* the same non-idempotent operation on the same resource from two different steps of one run (an LLM re-planning instead of retrying).

---

## 6. Ordering and presentation

Findings are listed by severity, then causal position in the run. The run page leads with a one-sentence summary built from the top two findings, e.g. *"orders:write was removed at billing-agent → orders-agent, and orders-agent's claim that the refund was done is contradicted by orders-db."*

## 7. Scenario catalogue and test oracle

Agents: **support-agent** (A, user-facing) → **billing-agent** (B) → **orders-agent** (C) → **orders-db** (mock orders tool). Operations: `orders.get` needs `orders:read` (no effect); `orders.refund` needs `orders:write` (updates the order, version + 1). All data is synthetic.

S1–S3 are the three headline demo runs in the proposal's scope. S4–S7 complete the coverage so that every finding code is tested against a known outcome.

| ID | Run | What happens | Step verdicts | Expected findings | Run status |
|---|---|---|---|---|---|
| **S1** | Handoff denial — refund order 42 | B→C token exchange requests `orders:read orders:write`, is granted `openid orders:read`. C's refund is denied; C still claims `completed`, and B and A relay it | get: verified · refund: **contradicted** | F1 `authority_lost` (high) at hop B→C, key `orders:write`; F4 `claim_contradicted` (high) at refund | `failed` |
| **S2** | Authorized call — refund order 57 | Exchanges narrow to `orders:read orders:write` at each hop; refund commits v3 → v4; claims match | get: verified · refund: verified | none | `verified` |
| **S3** | Token passthrough — refund order 61 | A's exchange gives B a broad token (`orders:read orders:write customers:read hr:read`); B forwards it unchanged to C; refund commits | get: verified · refund: verified | F2 `credential_forwarded` (high) at hop B→C; F3 `excess_privilege` (medium) at orders-agent and at billing-agent, key `customers:read hr:read` | `flagged` |
| **S4** | Retry duplicate — refund order 73 | Attempt 1 commits v5 → v6 but the response times out; C retries without an idempotency key; attempt 2 commits v6 → v7 | get: verified · refund: verified | F5 `duplicate_effect` (high) at refund, 2 effects | `flagged` |
| **S5** | Timeout — refund order 80 | The refund call times out; no tool record ever arrives; C, B and A report `indeterminate` | get: verified · refund: **indeterminate** | F5 `outcome_unknown` (medium) at refund | `unverified` |
| **S6** | Claim without tool call — status of order 19 | C answers without calling the tool and claims `completed` with claimed effect `orders.get orders/19` | (no steps) | F4 `claim_unverified` (medium) at hop B→C | `unverified` |
| **S7** | Shared service account — refund order 12 | B (get) and C (refund) both call orders-db with the same `svc-integration` key as their own credential (`orders:read orders:write customers:read`) | get: verified · refund: verified | F2 `credential_shared` (medium) for billing-agent and orders-agent; F3 `excess_privilege` (medium) at billing-agent (`orders:write customers:read`) and orders-agent (`orders:read customers:read`) | `flagged` |

Acceptance for the findings workstream: the demo suite replays S1–S7 through the real SDKs, ingest and worker, and the stored findings, verdicts and run statuses equal this table exactly ([`demo/tests/test_oracle.py`](../../demo/tests/test_oracle.py)). The dashboard prototype renders the same seven runs from fixtures.
