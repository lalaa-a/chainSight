# Testing strategy

> **Status:** Draft for Round 2 · **Owner:** WS4

What each test level proves, how the proposal's success measures are measured, and how CI gates merges. Oracle: [findings-rules §7](../architecture/findings-rules.md#7-scenario-catalogue-and-test-oracle). Task owners: [implementation-plan.md](implementation-plan.md). Items marked **Proposed** are design choices the team has not yet confirmed.

## 1. Test pyramid

| Level | Proves | Tooling | Runs | Gate |
|---|---|---|---|---|
| Unit | Pure logic is correct: verdict matrix, run status, rules, fingerprint, classification, envelope limits | pytest | every PR | required |
| Contract | The boundaries hold: ingest schema, key roles, query responses match types | pytest + HTTP client, OpenAPI diff | every PR | required |
| Scenario oracle | The whole pipeline yields exactly S1-S7 | pytest + compose (Postgres), real SDKs, ingest, worker | every PR (Proposed) | required |
| Privacy canary | No secret reached storage | Scan after the scenario suite | every PR | required |
| Fail-open chaos | A ChainSight outage never fails a run | Scenario runner with ingest down or slow | every PR or nightly (Proposed) | required before M6 |
| UI | Each journey step renders correctly, on fixtures then live | Playwright | every PR | required |
| Latency benchmark | Overhead on the hot path | Harness in `sdk/python/` | on demand, nightly (Proposed) | not a merge gate |
| Usability study | Diagnosis is faster and more accurate than baselines | Human sessions | Round 3 | n/a |

Most tests are at the bottom: the `findings` package is pure (no I/O), which keeps oracle logic cheap and exact ([overview §4](../architecture/overview.md#4-components-of-the-api-service-and-worker-c4-level-3)).

## 2. Unit tests

| Area | What is asserted | Source of truth |
|---|---|---|
| Verdict matrix | Every cell of claim x tool record (4 x 4) returns the stated verdict; plus the `claimed_effect` `resource_ref` mismatch rule | [domain-model §4](../architecture/domain-model.md#4-step-verdict) |
| `StepOutcome` aggregation | `succeeded` if any invocation succeeded, else last outcome, else `unknown` | domain-model §4 |
| Run status | Order of evaluation (`running`, `failed`, `unverified`, `flagged`, `verified`); settlement thresholds | [domain-model §5](../architecture/domain-model.md#5-run-status) |
| Rules F1-F5 | Each rule on small hand-built graphs including edge cases: `never_granted` variant, `context = missing` on the path, `replayed = true` not a finding, `:*` scope match, identity scopes ignored | [findings-rules §4-5](../architecture/findings-rules.md#5-the-rules) |
| `finding_id` | Deterministic and stable across recomputation | findings-rules §3 |
| Fingerprint | Keyed HMAC, stable per key, differs across keys, never reversible to the token | [ADR-0005](../decisions/0005-credential-fingerprints-keyed-hmac.md) |
| Classification | `own`, `exchanged`, `forwarded`, `shared`, `unknown` | [context-propagation §7](../architecture/context-propagation.md#7-classifying-the-credential-on-an-outbound-call) |
| Envelope | Agent name pattern, 16-name chain cap, 2 KB cap, unknown major `v` becomes missing context | [context-propagation §2](../architecture/context-propagation.md#2-the-envelope) |
| Exporter | Bounded queue, drop-oldest counter, batching thresholds, retry/backoff | WS1 design |

## 3. Contract tests

| Contract | Test | Expected |
|---|---|---|
| Ingest schema | Post an event with an extra field (`extra=forbid`); oversize payload; unsupported `schema_version` | Rejected with reason, counted |
| Ingest idempotency | Post the same `event_id` twice | One row; second counted as deduplicated |
| Key roles | Agent-role key posts `tool.report` | `403` |
| Key binding | Tool key bound to `orders-db` posts a report for another tool | Rejected |
| Event types | One valid sample for each of `run.started hop.sent hop.received credential.exchanged step.started step.finished claim.reported tool.report` | Accepted and projected |
| Query responses | Each endpoint response validated against `web/src/lib/api/types.ts` shape and the generated OpenAPI | No drift ([ADR-0011](../decisions/0011-contract-first-api-and-generated-types.md)) |
| OpenAPI drift check | Regenerate OpenAPI in CI and diff against the committed file; regenerate TS types and diff | Any diff fails the build |
| Tenancy | Project A key and session cannot read project B | `404` or `403` on every endpoint |
| Fixtures vs live | Live responses for S1-S7 equal the dashboard fixtures after ID normalisation (Proposed) | Equal |

## 4. Scenario oracle (S1-S7)

The scenario runner replays S1-S7 through the real SDKs, ingest and worker with scripted deterministic agents (no LLM; [R7](risk-register.md)). Built: `demo/tests/test_oracle.py` starts the API, the worker, the token service, the orders tool and the three A2A agents as separate processes, plays S1-S7 and compares what the server stored (about 15 s). Two faster layers stay for finding the faulty part: `server/tests/test_scenario_streams.py` (S2-S7 as hand-built event streams) and `server/tests/test_sdk_e2e.py` (S1 on the SDK in one process).

The first full replay found two SDK bugs that the hand-built streams could not show, because the streams had the right values written in. `cs.hop` reported a forwarded token's scopes as *requested*, so F3 missed billing-agent in S3; and the A2A adapter repeated the hop claim from the task state without the agent's `claimed_effects`, so F4 missed S6. Both are fixed ([sdk-design §3](../sdk/sdk-design.md#3-public-api-proposed-signatures)).

For each scenario the test asserts **equality**, not "contains":

| Asserted | Compared with |
|---|---|
| Set of findings: `code`, `rule`, `severity`, `subject.type`, subject target (hop or step), key | Expected findings column |
| Step verdicts | Step verdicts column |
| Run status | Run status column |
| No extra findings | S2 yields none; others yield exactly the listed |
| Evidence | Every finding cites at least one existing `evidence_event_id` |

| Scenario | Distinguishing check |
|---|---|
| S1 | F1 at hop B to C with key `orders:write`; exchange text shows requested vs granted; F4 high at refund; status `failed` |
| S2 | Zero findings; refund v3 to v4; status `verified` |
| S3 | F2 `credential_forwarded` at hop B to C; F3 at orders-agent and billing-agent with key `customers:read hr:read`; status `flagged` |
| S4 | F5 `duplicate_effect` with 2 effects; second attempt without idempotency key |
| S5 | F5 `outcome_unknown`; verdict `indeterminate`; status `unverified` |
| S6 | F4 `claim_unverified` at hop B to C; no steps; status `unverified` |
| S7 | F2 `credential_shared` and two F3 findings; status `flagged` |

Also asserted: recomputation after a late event replaces findings atomically with stable `finding_id`s; a re-run of the same scenario in a fresh project produces the same findings.

### Fail-open chaos test

Run S1, S2 and S4 with the SDK pointed at (a) an unreachable ingest, (b) an ingest that delays responses (value chosen in the pilot, Proposed), (c) an ingest returning 5xx. Assert: agent and tool results and their latency are unchanged from the baseline run; the SDK drops oldest events when the queue is full and reports the drop counter once ingest returns; the affected run shows a "possible telemetry gap" instead of false findings ([ADR-0002](../decisions/0002-observe-and-verify-only-fail-open.md), [findings-rules §1](../architecture/findings-rules.md#1-principles)).

Built: `demo/tests/test_fail_open.py` plays S1-S7 through the demo agents with the SDK off and with ingest unreachable; users get the same answers. `sdk/python/tests/test_chaos.py` runs S1, S2 and S4 (`tests/scenarios.py`, agent and FastAPI tool in one process) with the SDK disabled as the baseline, then against ingest that refuses connections, answers after 1 s with 503, answers 500, or returns a malformed config. It asserts equal statuses, bodies, record state and user exceptions; an instrumented run at most 0.25 s slower than the baseline (a coarse bound: the per-call cost is §6's job); shutdown within 6 s; no leaked threads. A second test overflows a 10-event queue during an outage and checks that the next batch after recovery carries `X-ChainSight-Dropped` with the count. `server/tests/test_sdk_e2e.py` sends S1 with orders-agent's three oldest events missing and that header: the run detail lists the telemetry gap and adds no finding the complete run lacks. The slow-ingest delay (1 s) is a test value, not the pilot's.

## 5. Privacy canary test

| Step | Detail |
|---|---|
| Seed | Demo agents and token service use unique fake secrets: canary strings in prompts, in bearer tokens, in payload bodies, in a principal alias, in error messages. All synthetic |
| Run | Full S1-S7 suite |
| Scan | Search all database tables (raw events JSONB included), logs and exports for every canary and for substrings of each token |
| Pass | Zero hits |
| Negative control | A deliberately leaky test adapter must be caught by the scan (proves the scan works; Proposed) |

Built in the same `demo/tests/test_oracle.py`: after S1-S7 it scans every row of every table and the API and worker logs for tokens, bearer headers, the user id, the service account's name, reply texts and idempotency keys, and runs the scan on a leaky string as the negative control. Zero hits. Not covered yet: exports, tool-side error messages and a leaky adapter as the control.

Also covers PII-shaped `principal_alias` handling ([R10](risk-register.md)). Reference: [ADR-0013](../decisions/0013-metadata-only-privacy-model.md), [security-privacy.md](../architecture/security-privacy.md).

## 6. Latency benchmark method

Measures the proposal's "added latency per call" and the architecture's target of **< 1 ms p95 on the hot path** ([overview §1](../architecture/overview.md#quality-goals-in-priority-order)).

| Item | Method |
|---|---|
| Subject | An instrumented call (context creation, credential fingerprint, event enqueue) vs the same call uninstrumented |
| Callee | Local no-op tool, so the measured delta is SDK overhead, not network |
| Conditions | Exporter running and flushing to a local ingest; also a variant with ingest unreachable |
| Iterations | N iterations after a warm-up; N and warm-up chosen up front and reported (Proposed: N at least 10,000, warm-up 1,000) |
| Order | Interleave instrumented and uninstrumented runs to limit drift (Proposed) |
| Statistics | p50, p95, p99 of per-call latency and the delta; also max and standard deviation |
| Reporting | CPU, memory, OS, Python version, SDK version, git commit, load on the machine; raw samples committed |
| Pass | p95 delta < 1 ms; otherwise report the actual value and cause. The target is a goal, not a result |
| Not claimed | End-to-end latency including network, other languages, other frameworks |

Built: `sdk/python/bench/overhead.py`. One call is `cs.step` + `cs.http_client` GET on the agent side and `cst.invocation` on the tool side, against a plain `httpx.Client` GET to a bare handler; both use an in-memory transport. The pairs alternate, and the delta is computed pair by pair. The delta is the work on the calling thread: context, fingerprint lookup, building the event, enqueueing it. The exporter thread's encoding and gzip compete for the GIL with both arms alike, so they show in the spread and the maxima, not in the delta. "Unreachable" is a transport that raises at once, so the config never loads and no event is encoded: that row measures the enqueue path only. Results with raw samples are in `sdk/python/bench/results/`. First run (2026-12-11, CPython 3.12.16, Linux x86_64, 8 CPUs, 11.4 GB, load about 1.4, SDK 0.1.0 at `798cf59` plus this change), N = 10,000 after 1,000 warm-up:

| Ingest | p50 delta | p95 delta | p99 delta | max | std | events dropped (agent, tool) |
|---|---|---|---|---|---|---|
| accepting | 0.127 ms | 0.227 ms | 0.378 ms | 44.2 ms | 0.84 ms | 2,947, 0 |
| unreachable | 0.129 ms | 0.206 ms | 0.314 ms | 56.1 ms | 0.80 ms | 12,002, 1,000 |

Both pass the < 1 ms p95 target. Open items:
- The rare maxima of tens of milliseconds are not explained yet. The likely causes are garbage collection and the exporter thread holding the GIL.
- With ingest accepting, the agent exporter dropped about 9% of its events. The cause is the loop, not the exporter's own cost (about 23 µs of CPU per event): the loop never waits, so the exporter thread is starved of the GIL. `sdk/python/bench/throughput.py` lets each call wait, as a network call does. On 2026-12-31, on the same laptop, 4 to 32 threads waiting 1 to 20 ms per call made 2,900 to 4,200 agent events a second; none were dropped and the queue never passed about 240 of its 10,000 places. With no wait (about 6,000 a second) the queue fills and some runs drop events. So a process that computes for seconds without waiting, at thousands of events a second, can still lose events, and reports them as a gap. The ingest here is in memory: a slow ingest is not covered.

These are figures from one developer laptop, not a controlled machine.

## 7. Usability study protocol

Covers the proposal's Round 2 exercise and the Round 3 comparison. **Proposed** unless stated in the proposal. The proposal states: participants inspect a broken three-agent run; we record time to identify the failing handoff, whether they found the correct cause and whether they could establish if the record changed; consent and anonymisation; baselines are raw logs and an observability trace.

| Item | Protocol |
|---|---|
| Participants | Developers who build or debug multi-agent or distributed services; recruited via the proposal's channels. Target count set before recruiting and reported with the result; no statistical claims on small samples |
| Conditions (within-subject) | C1 raw logs; C2 observability trace (a tracing UI over the same run); C3 ChainSight |
| Tasks | Broken runs equivalent to S1 (authority lost), S3 (token passthrough), S5 (timeout, record unknown). Equivalent cases use the same structure with different names and order IDs (Proposed) |
| Counterbalancing | Latin-square order of conditions and a fixed mapping of task variants to conditions per participant, so each participant sees each condition once, with a different task variant |
| Instruction | Same brief for all: "find where it went wrong, why, and whether the record changed". Time-box per task (value fixed in the pilot) |
| Metrics | (1) time to identify the failing handoff; (2) correct cause yes/no against the known oracle; (3) correct statement of whether the record changed yes/no. Optional: confidence rating, free comments |
| Procedure | Consent, 5-minute warm-up on a trivial run, three timed tasks, short debrief. Pilot with a teammate-adjacent volunteer first and adjust |
| Scoring | Rubric written in advance from the oracle; two scorers where possible |
| Data handling | Participant codes (P01...), no names in data files, notes anonymised, consent recorded separately; recordings only with explicit consent and deleted on request |
| Analysis | Per-condition median time and accuracy, paired comparison; report sample size, exclusions and threats (learning effect, task difficulty, our own tool familiarity) |
| Incident interviews (Round 2) | One recent incident per developer: how they traced it, how long it took; kept separate from the timed exercise |

No results are asserted in this repository until sessions are run.

## 8. CI pipeline

| Stage | Contents | Blocks merge |
|---|---|---|
| 1 Lint and types | `ruff`, `tsc`, `eslint` (`npm run lint` in `web/`) | yes |
| 2 Unit | pytest unit; `findings` coverage target stated by team (Proposed) | yes |
| 3 Contract | pytest contract; OpenAPI and TS type drift diff | yes |
| 4 Build | `npm run build` in `web/`; Docker image builds | yes |
| 5 Scenario | compose with Postgres; S1-S7 oracle; privacy canary scan; chaos test | yes |
| 6 UI | Playwright on fixtures; live-mode job once WS3-08 lands | yes |
| 7 Nightly | Latency benchmark (report only), permissions aggregation job, dependency check | no |

Built so far in `.github/workflows/ci.yml`: stage 1 (ruff, eslint, tsc), stage 2 (all server pytest on Python 3.12 with a Postgres 16 service), the server half of stage 5 (S1-S7 oracle: rules on fixtures, and S2-S7 as event streams through ingest and the worker), stage 4 `next build`, and stage 6 on fixtures (each §9 journey step in `web/e2e/journey.spec.ts` except the API error state, which fixtures cannot produce; sign-in; an axe WCAG 2.1 AA scan of each screen in both themes). Also built: half of stage 3, the OpenAPI and TS type drift check for response shapes ( `server/tests/test_contract.py`, `npm run gen:api` diff, `web/src/lib/api/contract.check.ts`) and Docker image builds. The SDK job runs ruff and pytest on Python 3.11 to 3.13, including the fail-open chaos test (§4) and SDK events validated against the ingest models. The `demo` job is the rest of stage 5: S1-S7 through real agents and SDKs, and the privacy canary (§5). Stage 6 in live mode is one journey (`web/e2e-live/live.spec.ts`, CI job `live` on the compose stack): create a project and keys in the dashboard, send S1 through ingest with them, read the settled run, its hop and step drawers and the evidence export. Merge requires all required checks green and one approval ([CONTRIBUTING.md](../../CONTRIBUTING.md)).

## 9. UI tests

Playwright on the dashboard, in two phases. Each step of the proposal's journey (section 7 of the proposal) has a test.

| Journey step | Fixture mode assertion | Live mode assertion |
|---|---|---|
| 1 Runs list | Order: `failed`, `unverified`, `flagged`, `running`, `verified`; live strip pins running runs | Same order for S1-S7 produced by the suite |
| 2 Run chain | S1 chain A to B to C with hop B to C highlighted; summary sentence from top two findings | Same, against API data |
| 3 Hop detail | S1 hop B to C: held vs requested scopes, exchange requested `orders:read orders:write`, granted `openid orders:read`; credential kind | Same |
| 4 Verification | S1 refund: claimed done, verified denied, record unchanged; S4 shows 2 effects; S5 shows indeterminate; verdict marked provisional on a running run | Same, and provisional to final after settlement |
| 5 Permissions report | S3 and S7 show granted vs used and suggested set; export produces evidence | Same |
| Setup | Create project, copy key | Key works against ingest |
| Edge | Empty state, API error state, telemetry-gap banner | Same |

Fixtures-versus-live equality is checked in the contract tests ([section 3](#3-contract-tests)).
