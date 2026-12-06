# Risk register

> **Status:** Draft for Round 2 · **Owner:** WS4

Risks are rated Low / Medium / High for likelihood (L) and impact (I). Ratings are the team's planning judgement, not measured. Review at the weekly cadence ([implementation-plan §9](implementation-plan.md#9-weekly-cadence)). Owner is a workstream: WS1 SDKs and context passing, WS2 ingest and findings, WS3 dashboard, WS4 demo, testing and documentation.

## 1. Register

Rows R1-R4 are the proposal's four risks. R5-R16 are engineering, delivery and research risks grounded in the architecture docs.

| ID | Risk | L | I | Owner | Mitigation | Early warning signal | Status |
|---|---|---|---|---|---|---|---|
| R1 | Frameworks drop chain context (headers or metadata stripped; A2A #930, agentscope-java #3938) | M | H | WS1 | Test the demo first, then one framework. Context in A2A message metadata and W3C headers ([ADR-0004](../decisions/0004-context-propagation-a2a-metadata-and-w3c-headers.md)). Missing context is recorded as `missing`, never guessed ([context-propagation §5](../architecture/context-propagation.md#5-when-context-is-missing)); F1 reports "chain context was lost after {agent}" | Hops with `context = missing` in the demo suite; orphan tool calls | Open |
| R2 | False agent reports (agent claims `completed` without effect) | H | H | WS2 | Compare the claim with the independent tool record; claim, evidence and verification are separate records ([ADR-0003](../decisions/0003-separate-claim-evidence-verification.md)); tool keys only write tool records ([ADR-0006](../decisions/0006-role-scoped-ingest-keys.md)) | S1 or S6 oracle test failing; any path where an agent key can create evidence | Mitigated by design; verified at M6, M7 |
| R3 | Customer data exposure | M | H | WS2 | Metadata and hashes only; allow-listed schema with `extra=forbid`; keyed HMAC fingerprints ([ADR-0005](../decisions/0005-credential-fingerprints-keyed-hmac.md), [ADR-0013](../decisions/0013-metadata-only-privacy-model.md)); self-host option; retention controls. Canary-secret test after the suite ([testing-strategy §5](testing-strategy.md#5-privacy-canary-test)) | Canary hit; a new free-text field proposed in a schema change | Open |
| R4 | "Isn't this just tracing?" | M | M | WS4 | Both raw logs and an observability trace as baselines in the usability study; the pitch is authority + claim + tool evidence, which traces do not link | Study participants solve tasks equally fast with the trace baseline; buyers describe it as a trace viewer | Open |
| R5 | `a2a-sdk` interceptor or extension API changes between versions | M | M | WS1 | Pin the version; thin adapter over a framework-free core ([ADR-0014](../decisions/0014-one-python-package-two-sdk-surfaces.md)); adapter contract test; read the current docs before coding (Context7) | CI failure after a dependency bump; adapter needs private APIs | Open |
| R6 | IdPs encode scopes differently (`scope` vs `scp`, arrays, opaque tokens) | M | M | WS1 | Credential describer accepts the common claim shapes; opaque token -> `credential_kind` fingerprint only with scopes from the exchange response or declared by the developer; demo uses a mock token service so the oracle does not depend on a real IdP | `unknown` kinds or empty scope sets in real integrations; findings missing for opaque tokens | Open |
| R7 | LLM non-determinism makes demo runs irreproducible | H | H | WS4 | Scripted deterministic agents for S1-S7 with a fixed outcome per scenario; the LLM is not in the oracle path. Real-LLM demo, if any, is labelled and not used for tests | Scenario test flakes; same scenario gives different findings | Open |
| R8 | Free-tier limits or sleeping instances hurt the hosted demo (cold start, storage caps, connection limits) | M | M | WS4 | Self-host via compose as the primary path; keep a recorded walkthrough as fallback; warm-up check before demos; verify limits of the chosen provider at selection time (not assumed here) | Cold-start delays, failed health checks, provider notices | Open |
| R9 | False positives erode trust in findings | M | H | WS2 | Conservative wording ([findings-rules §1](../architecture/findings-rules.md#1-principles)); every finding cites events; S2 (authorized call) must yield zero findings; gaps reported as "possible telemetry gap"; low `confidence` under 5 runs in the permissions report | S2 produces a finding; usability participants disagree with a finding | Open |
| R10 | Principal alias misuse leaks personal data (developer puts an email in `principal_alias`) | M | M | WS2 | Alias is a bounded label, validated by pattern and length; docs say use a pseudonym; UI shows the alias as given with a warning in setup; canary test includes PII-shaped alias | Alias matching an email or phone pattern in test data | Open |
| R11 | Clock skew between emitters distorts displayed times | M | L | WS2 | Causal order from parent links and per-emitter `seq`; wall clock only for display ([ADR-0015](../decisions/0015-causal-ordering-and-run-settlement.md)); skew tolerated in settlement windows | Steps displayed before their hop; settlement firing early | Open |
| R12 | Team capacity: four workstreams, four people, competition deadlines | H | H | WS4 | Walking skeleton first; fixtures decouple UI from backend; contract freeze M4; scope cuts pre-agreed (see section 3); weekly demo | Slipping M5; tasks carried over two weeks running | Open |
| R13 | Scope creep into enforcement (blocking, policy, new token system) | M | M | WS4 | Observe and verify only ([ADR-0002](../decisions/0002-observe-and-verify-only-fail-open.md)); out-of-scope list in [scope.md](../product/scope.md); new items go to "Later" in the [roadmap](roadmap.md#6-later) | PRs adding allow/deny behaviour; requests to "just block" | Open |
| R14 | SDK overhead exceeds target or a ChainSight outage affects runs | L | H | WS1 | Bounded queue, async export, fail-open, drop-oldest with reported counter; benchmark and chaos tests ([testing-strategy §6](testing-strategy.md#6-latency-benchmark-method)) | p95 over 1 ms; any run failure when ingest is down | Open |
| R15 | Contract drift between ingest API, query API, `types.ts` and SDKs | M | M | WS2 | Contract-first ([ADR-0011](../decisions/0011-contract-first-api-and-generated-types.md)); OpenAPI drift check in CI; owner reviews changes | CI drift failure; UI fixtures not matching live responses | Open |
| R16 | Primary research is thin (few participants or hard recruitment) | M | M | WS4 | Start recruitment early via the proposal's channels; report only what was observed; state sample size and limits | Fewer than planned sessions booked a week before the exercise | Open |

## 2. Heat map

| L \ I | Low | Medium | High |
|---|---|---|---|
| **High** | | | R7, R12 |
| **Medium** | R11 | R4, R5, R6, R8, R10, R13, R15, R16 | R1, R3, R9 |
| **Low** | | | R14 |

R2 is rated H/H inherent but is the design's core control; it sits in the top-right until M6 and M7 confirm the mitigation. Priority attention: R2, R7, R12, then R1, R3, R9.

## 3. Pre-agreed cuts if capacity runs short (Proposed)

Cut in this order; the last row must not be cut:

| Order | Cut | Keeps |
|---|---|---|
| 1 | Hosted demo (fall back to compose + recorded walkthrough) | Local demo, S1-S7 oracle |
| 2 | Permissions report aggregation beyond per-run F3 | Run-level findings |
| 3 | Evidence export | On-screen evidence |
| 4 | S4-S7 live Playwright coverage (fixtures coverage stays) | S1-S3 live, S1-S7 oracle |
| Must stay | Walking skeleton, S1-S3 end to end, privacy canary, latency benchmark | |
