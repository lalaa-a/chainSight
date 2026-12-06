# Personas and user journeys

> **Status:** Draft for Round 2 · **Owner:** WS3 (dashboard) · Source: proposal sections 2, 3.1 and 7. Screens: [ui-spec](../ui/ui-spec.md). Requirements: [scope.md](scope.md). Personas below are derived from the proposal, not from completed research.

## 1. Personas

| | Agent developer (primary) | Security engineer (secondary) | Compliance reviewer (secondary) | Engineering manager / head of platform (buyer) |
|---|---|---|---|---|
| Who | Builds and debugs multi-agent workflows at a company, startup or university research team | Must find over-permissioned agents | Asks "who allowed this?" | Owns the team plan |
| Goals | Answer "why did this run fail?" and "did the agent actually do it?" quickly | Narrow what each agent can do | Evidence of who authorised an action | Less developer time lost to unexplained failures; to be validated in Round 3 |
| Context | Frameworks such as LangGraph, CrewAI, A2A SDK; each agent has its own keys, scopes or service account | Reads the same traces later | Needs an exportable record | Pays for team plan (security teams may pay for the permissions and audit view) |
| Pains | Joins logs of every agent and service by hand; sees denial at the tool while the cause is at an earlier exchange; cannot tell if a timed-out step changed the record | Token passthrough and shared service accounts | Logs say "service-account-7", not the user | Unexplained failures cost time |
| Tools today | Raw service logs, LLM observability (LangSmith, Langfuse, OpenTelemetry traces) | Gateways (Gravitee, Kong), OAuth token exchange | Not stated in the proposal | Not stated in the proposal |
| Served by | Screens 1–4, setup | Permissions report (screen 5), F2, F3 | Export | Outcome of the hypothesis |

The security and compliance personas are served later from the same traces; v1 design targets the developer.

## 2. Journey at a glance

Setup, then five steps ([proposal section 7](../architecture/diagrams.md#12-setup-flow)).

| Step | Screen | Question | Finding codes seen |
|---|---|---|---|
| Setup | Setup flow | Is ChainSight receiving events? | none (context-health counts) |
| 1 | Runs list | Which runs need attention? | Top finding per row |
| 2 | Run chain | Where along A→B→C did authority change? | `authority_lost`, `credential_forwarded`, `credential_shared`, `outcome_unknown` |
| 3 | Hop detail | What was held, requested and passed on, and was the credential the agent's own or forwarded? | `authority_lost`, `credential_forwarded`, `credential_shared` |
| 4 | Verification | What did the agent claim and what does the tool confirm? | `claim_contradicted`, `claim_unverified`, `duplicate_effect`, `outcome_unknown` |
| 5 | Permissions report | Which scopes does each agent hold and not use? | `excess_privilege` |

Finding codes: [findings-rules](../architecture/findings-rules.md).

## 3. Setup flow

| | |
|---|---|
| User question | How do I get my agents and tool reporting? |
| What they see | Create project, copy two keys (agent key, tool key), two lines of SDK code per component, then a page listing agents, tool and context health |
| Data shown | Agent names, tool name, events received, "calls arriving without context" per agent, unlinked tool records; troubleshooting (key role, ingest URL, missing context) after 60 s without events |
| Decision | Is setup healthy enough to run the workflow and open the runs list? |
| Success | First events received; every agent and the tool appear; zero unexplained missing-context counts |
| Findings | None |

## 4. Main journey

### 4.1 Step 1: runs list

| | |
|---|---|
| User question | Which recent runs failed, are unverified or flagged? |
| What they see | Recent runs, failed, unverified and flagged first; live (`running`) runs pinned above |
| Data shown | `status` (`running`, `failed`, `unverified`, `flagged`, `verified`), `root_agent`, `principal_alias`, `entry_operation`, `label`, `started_at`, top finding title and severity |
| Decision | Which run to open first |
| Success | Developer picks the failing run within seconds without opening logs |
| Findings | Top finding of each run (any code) |

### 4.2 Step 2: run chain

| | |
|---|---|
| User question | Where did authority change, and did the call chain break? |
| What they see | A→B→C as a chain with the handoff where `authority_changed` highlighted; one-sentence summary of the top two findings; narrowing not painted red |
| Data shown | `chain[]`, per-hop `from_agent`, `to_agent`, credential `kind`, `context` (`present`/`missing`), claim roll-up (worst verdict in subtree), orphan and chain-broken markers |
| Decision | Which hop to inspect |
| Success | Failing handoff identified (the Round 2 exercise measures the time) |
| Findings | `authority_lost`, `credential_forwarded`, `credential_shared`, `outcome_unknown` |

### 4.3 Step 3: hop detail

| | |
|---|---|
| User question | What did this agent hold, what was asked for, and what was passed on? |
| What they see | Scopes held versus requested versus delegated, with removed and added; the decision and its reason; whether the credential was the agent's own or forwarded; the token exchange, if recorded |
| Data shown | `held_scopes`, `requested_scopes`, `delegated_scopes`, `removed_scopes`, `added_scopes`, `authority_changed`, outbound credential (`fp`, `kind`, `scopes`, `aud`, `act_chain`), `credential.exchanged` request versus grant, A2A ids |
| Decision | Is the cause the exchange policy, the delegation code, or a forwarded token? |
| Success | Cause named at the hop (for example "granted `openid orders:read`, requested `orders:read orders:write`") |
| Findings | `authority_lost`, `credential_forwarded`, `credential_shared` |

### 4.4 Step 4: verification

| | |
|---|---|
| User question | Did it really happen? |
| What they see | Agent claim next to the tool's confirmation, for example "Claimed done · Verified denied · Record unchanged"; provisional marker before settlement |
| Data shown | `Claim.status`, `claimed_effects[]`, `Verification.decision`, `reason_code`, `missing_scopes`, `outcome`, `Evidence.effect`, `version_before` → `version_after`, `Verdict`, attempts, "retry de-duplicated by the tool" |
| Decision | Trust the claim, or fix the tool call, retry safely, or check the record directly |
| Success | Developer can state whether the record changed (a Round 2 measure) |
| Findings | `claim_contradicted`, `claim_unverified`, `duplicate_effect`, `outcome_unknown` |

### 4.5 Step 5: permissions report and export

| | |
|---|---|
| User question | Which agents hold more than they need, and what is a narrower set? |
| What they see | Per agent: granted versus used scopes and a suggested narrower set; export of the run as evidence for a reviewer |
| Data shown | `PermissionUsage` columns `granted`, `used`, `requested_only`, `unused`, `suggested`, `runs_observed`, `confidence`; findings; `ruleset_version` |
| Decision | Which scopes to remove (a human applies them; ChainSight never enforces) and whether to hand the export to a reviewer |
| Success | Reviewer can answer "who allowed this?" from the export |
| Findings | `excess_privilege` (and `credential_shared`) |

## 5. Journey map

| Stage | Doing | Thinking | Pain today | ChainSight moment |
|---|---|---|---|---|
| Setup | Adds SDK lines to agents and tool | Will this touch my runtime? | Each framework logs differently | Two lines; events appear on the setup page |
| 1 Runs list | Looks for the failed run | Which run is it? | Searches several log sources | Attention ordering puts it first |
| 2 Run chain | Follows the chain | Where did it break? | Joins agent logs by hand; failure appears three agents later | The chain with the changed handoff highlighted |
| 3 Hop detail | Inspects credentials and scopes | Was it forwarded or narrowed? | Bearer token carries no chain record | Held, requested, delegated side by side; the exchange outcome |
| 4 Verification | Checks whether the tool acted | Can I believe "done"? | The agent's "done" is taken at face value; timeouts leave the record state unknown | Claim, tool decision and record change side by side |
| 5 Permissions report | Reviews access; shares evidence | Who allowed this; what can be removed? | No view of granted versus used | Suggested narrower set and export |

## 6. Planned Round 2 research

Planned, not done. The proposal reports no team-run interviews or timed observations. Design follows the proposal section 3.1.

| Part | Plan |
|---|---|
| Incident interviews | Ask each developer for one recent incident, how they traced it and how long it took |
| Broken-run exercise | Participants inspect a broken three-agent run (synthetic data) |
| Measures | Time to identify the failing handoff; whether they found the correct cause; whether they could establish whether the record changed |
| Baselines | Raw logs and an observability trace (from the proposal risk table: "Isn't this just tracing?"), compared with ChainSight on equivalent cases |
| Participants | Recruitment planned via UCSC final-year project teams and alumni, and Sri Lankan engineers working on agent integrations, including developers at WSO2 |
| Ethics | Consent obtained; participant accounts anonymised |

**Proposed:** the exercise uses scenarios S1, S5 and S6 (a denial, an unknown outcome and a claim without a tool call) so each measure has a known answer from the [oracle](../architecture/findings-rules.md#7-scenario-catalogue-and-test-oracle). Detailed protocol: [testing-strategy](../plan/testing-strategy.md).

## 7. Worked walkthrough: S1, handoff denial

Run: "Refund order 42" on behalf of `demo-operator`, support-agent → billing-agent → orders-agent → orders-db. Data is synthetic; full record in [domain-model §8](../architecture/domain-model.md#8-worked-example--the-handoff-denial-run-s1) and the [S1 sequence](../architecture/diagrams.md#6-s1--handoff-denial).

1. **Runs list.** The S1 row has status `failed` and sits at the top with its top finding, F1 `authority_lost` (high). The developer opens it.
2. **Run chain.** The page summary reads along the lines of "orders:write was removed at billing-agent → orders-agent, and orders-agent's claim that the refund was done is contradicted by orders-db." Hop support-agent → billing-agent is narrowed (normal, not red). Hop billing-agent → orders-agent is highlighted. The roll-up shows orders-agent "done" (contradicted), relayed by billing-agent and support-agent.
3. **Hop detail** (billing-agent → orders-agent). `held_scopes` `orders:read orders:write`; `requested_scopes` `orders:read orders:write`; `delegated_scopes` `openid orders:read`; `removed_scopes` `orders:write`; credential `exchanged`. The exchange shows requested `orders:read orders:write`, granted `openid orders:read`. Cause: the exchange granted less than requested. Suggested fix: check the token-exchange policy for audience orders-agent.
4. **Verification.** `orders.get orders/42`: claimed completed, tool allowed, unchanged read, verified. `orders.refund orders/42`: claimed completed, tool denied (`missing_scope: orders:write`), record `v7 → v7` unchanged, verdict contradicted (F4 `claim_contradicted`, high). Reads "Claimed done · Verified denied · Record unchanged".
5. **Permissions report.** For billing-agent and orders-agent: granted versus used scopes. S1 raises no F3 finding; the report is where the developer confirms what each agent held and exports the run (hops, steps, claims, verifications, findings, `ruleset_version`) as evidence for a reviewer.

Outcome: in five screens the developer has the failing handoff, the cause, and proof that the order was not refunded, without joining any logs.
