# Backend design

> **Status:** Draft for Round 2 · **Owner:** WS2

How the ChainSight server (`server/`) is built: one FastAPI codebase run as an API process and a worker process ([ADR-0007](../decisions/0007-modular-monolith-fastapi.md)), with PostgreSQL as event store, read model and job queue ([ADR-0008](../decisions/0008-postgres-store-and-job-queue.md)). Implementation is under way in `server/`; [server/README.md](../../server/README.md) lists what is built.

Contracts: [ingest-api.md](../api/ingest-api.md), [query-api.md](../api/query-api.md). Tables: [database-schema.md](database-schema.md). Canonical vocabulary: [domain-model.md](../architecture/domain-model.md), [findings-rules.md](../architecture/findings-rules.md).

Stack: Python 3.12 or newer, FastAPI, Pydantic v2, SQLAlchemy 2 (async, asyncpg), Alembic, PostgreSQL 16, uvicorn. No other versions are pinned here. Items marked **Proposed** are choices where the canonical docs are silent.

## 1. Codebase layout

```
server/
├── pyproject.toml
├── alembic.ini
├── migrations/                      # Alembic revisions
├── tests/                           # unit, contract, scenario (S1–S7), property
└── chainsight_server/
    ├── main.py                      # FastAPI app factory, routers, middleware
    ├── worker.py                    # entry: python -m chainsight_server.worker
    ├── settings.py                  # pydantic-settings, env vars (§15)
    ├── api/
    │   ├── ingest/                  # POST /v1/events, PUT manifest, GET sdk/config
    │   ├── query/                   # /api/v1 read endpoints
    │   └── admin/                   # /api/v1 auth, projects, keys, settings
    ├── auth/                        # key auth, session auth, passwords, CSRF
    ├── ingest/                      # event schemas, validation, dedupe, batch service
    ├── projections/                 # event → rows (runs, hops, steps, claims, invocations, evidence)
    ├── verdicts/                    # step verdict, run status, explanations (pure)
    ├── findings/                    # graph model, rules F1–F5, summary (pure)
    ├── query/                       # read models → types.ts shapes, attention sort, export
    ├── jobs/                        # queue, runner, handlers
    └── db/                          # engine, session, tables, repositories
```

### Import rules

| Package | May import | Must not import |
|---|---|---|
| `findings` | standard library only (dataclasses, `fnmatch`, `hashlib`) | anything else; no I/O, no clock, no randomness, no SQLAlchemy, no FastAPI |
| `verdicts` | `findings.graph` (types), standard library | `db`, `projections`, `api` |
| `db` | `settings` | every other package |
| `auth` | `db`, `settings` | `api`, `ingest`, `projections` |
| `projections` | `db`, `verdicts` (provisional verdicts), `ingest.schemas` (event types only) | `api`, `jobs`, `query` |
| `ingest` | `db`, `projections`, `jobs.queue` (enqueue only), `settings` | `api`, `query` |
| `query` | `db`, `verdicts`, `findings.graph` (types) | `api`, `ingest`, `projections` |
| `jobs` | `db`, `projections`, `verdicts`, `findings`, `query` (permissions aggregation helpers only) | `api` |
| `api/*` | the package of the same name, `auth`, `db` (session dependency), `settings` | other `api/*`, `jobs` internals |

The contracts are enforced in CI by an import-linter configuration (**Proposed**; assumption: the `import-linter` tool, one contract per row above). `findings` being pure is what makes the S1–S7 oracle tests exact and cheap: they construct a `RunGraph` and compare the returned list, with no database.

Repository layer: every SQL statement that touches a project-scoped table takes `project_id` as a required argument; there is no function that reads a project table without it. Cross-project access tests run in CI ([overview §6](../architecture/overview.md#6-cross-cutting-concerns)).

## 2. Processes

| Process | Command | Does | Scales by |
|---|---|---|---|
| API | `uvicorn chainsight_server.main:app` | Ingest, query, admin, `/healthz`, `/readyz`, `/metrics` | Replicas; stateless apart from small in-process caches (§14, rate limiter) |
| Worker | `python -m chainsight_server.worker` | Claims jobs, runs handlers, schedules nightly jobs | Replicas share the `jobs` table safely |
| Migrations | `alembic upgrade head` | Run once before API and worker start (init container in Compose) | n/a |

The worker holds no state. Nightly jobs are enqueued by a scheduler loop in each worker that inserts the next run with a deduplication key (`type`, `dedupe_key = date`), so only one copy exists however many workers run (**Proposed**).

```mermaid
flowchart LR
    sdk[SDKs] -->|POST /v1/events| api[API process]
    web[Dashboard BFF] -->|/api/v1| api
    api -->|append + project + enqueue| pg[(PostgreSQL 16)]
    worker[Worker process] -->|claim jobs SKIP LOCKED| pg
    worker -->|verdicts, findings, aggregates, purge| pg
```

## 3. Ingest request lifecycle

```mermaid
sequenceDiagram
    autonumber
    participant S as SDK
    participant A as API
    participant K as Key cache
    participant D as PostgreSQL
    S->>A: POST /v1/events (gzip, Bearer csk_...)
    A->>A: size and content-type checks (413, 415)
    A->>K: resolve key (prefix, hash compare)
    K-->>A: project, role, bound_name (or 401)
    A->>A: rate limit (429)
    A->>A: parse events individually (Pydantic extra=forbid)
    A->>A: role and emitter checks per event
    A->>D: BEGIN; advisory locks per trace_id (sorted)
    A->>D: INSERT raw_events ON CONFLICT DO NOTHING
    A->>D: project newly inserted events only
    A->>D: refresh run summaries; upsert settle_run jobs
    A->>D: record emitter_stats (dropped, accepted)
    A->>D: COMMIT
    A-->>S: 202 accepted, duplicates, rejected
```

| Step | Detail |
|---|---|
| 1. Transport checks | Body size over 512 KB (compressed) or 4 MB (decompressed) is `413`; wrong `Content-Type` or `Content-Encoding` is `415`. Decompression is streamed with a hard cap |
| 2. Key resolution | See §14. Unknown or revoked key: `401`. `last_used_at` is updated at most once a minute per key |
| 3. Parse | The body must be `{"events": [1..500]}` (`422` otherwise). Each element is validated on its own so one bad event does not fail the batch |
| 4. Role checks | Event type versus key role, `emitter.kind`, tool-key `emitter.name == bound_name`. Failures become `rejected` entries; if every event fails the response is `403` |
| 5. Transaction | One transaction per batch. For each distinct `trace_id` in the batch the API takes `pg_advisory_xact_lock(hashtextextended(project_id::text \|\| trace_id, 0))` in sorted order, so concurrent batches for the same run serialize and derived fields stay consistent without deadlock |
| 6. Append | `INSERT … ON CONFLICT (project_id, event_id) DO NOTHING RETURNING event_id`. Only returned ids are projected; the rest count as `duplicates`. The stored `payload` is the validated event, never the raw body |
| 7. Project | §4 |
| 8. Enqueue | `settle_run` job per touched run, upserted (§6). A run that is `settled` flips to `open` (late event) |
| 9. Stats | `emitter_stats`: events accepted; `X-ChainSight-Dropped` added to `dropped` for the batch's emitter and the current minute bucket |
| 10. Respond | `202` after `COMMIT`. A database error aborts everything and returns `503` with `Retry-After` |

The event is acknowledged only after the commit, so an acknowledged event is durable. Blocking the request on the transaction is acceptable at demo scale (budget in §17).

## 4. Projector rules

The projector turns each newly inserted event into row changes. Its rules:

- **Commutative and idempotent.** The final row state depends only on the *set* of events, not their order or the batch they arrived in. Each rule is an upsert that fills fields and never overwrites a field with a value from a less authoritative source.
- **No dependency on arrival order.** A row can be created by whichever related event arrives first (a "stub" with unknown fields as `NULL`). Later events fill in the rest.
- **Derived fields are recomputed from stored columns** after any change to the inputs, never incrementally from event deltas.
- Wall-clock `occurred_at` is for display and tie-breaks. Order within a run is causal: parent links, then per-emitter `seq` ([ADR-0015](../decisions/0015-causal-ordering-and-run-settlement.md)).

### Per-event rules

| Event | Rows created or updated |
|---|---|
| any event with a `trace_id` | Upsert `runs` stub `(project_id, trace_id)` with `state = 'open'`, `status = 'running'` if new; set `last_ingest_at = now()`; `started_at = least(started_at, occurred_at)`; upsert `agents` (`first_seen`, `last_seen`, at server receive time) for agent emitters and `tools` for tool emitters; `ended_at = greatest(ended_at, occurred_at)` (shown by the query layer only once settled); a settled run is re-opened (`state = 'open'`, `status = 'running'`, `settled_at = NULL`) |
| `run.started` | `runs`: `principal_ref`, `principal_alias`, `entry_operation`, `label` (else `entry_operation`), `root_agent = emitter.name`, `root_span_id = span_id`, `root_credential = inbound_credential`, `has_run_started = true` |
| `hop.sent` | Upsert `hops` by `hop_id = span_id`: `parent_span_id`, `from_agent = emitter.name`, `to_agent`, `chain`, `protocol`, `sent_at`, `a2a_message_id`, `a2a_context_id`, `held_scopes`, `requested_scopes`, `delegated_scopes`, `outbound_credential`, `sent_seq`, `sent_instance`; then refresh derived fields (below) |
| `hop.received` | Upsert `hops` by `hop_id = span_id`: `received_at`, `to_agent = emitter.name`, `from_agent`, `chain`, `context`, `a2a_task_id`, `a2a_context_id`, `inbound_credential`. If a stub existed, only the callee-side columns are written. `context = missing`: the run is an orphan (`runs.orphan = true`; without `run.started`, `root_agent` is the callee of the earliest such hop by `received_at`, ties by `hop_id`), the hop row is created with `from_agent = 'unknown'` (**Proposed**, keeps `HopSummary.from_agent` a string and lets `context_missing_calls` be a count of hop rows) |
| `credential.exchanged` | With `hop_id`: set `hops.exchange` JSONB `{method, audience, subject_fp, requested_scopes, granted_scopes, result_fp, at}`. Without `hop_id`: stored only in `raw_events`; the settle job links it to the hop whose outbound `credential.fp` equals `result_fp` and whose `from_agent` equals the emitter, an exact match, not a heuristic (**Proposed**) |
| `step.started` | Upsert `steps` by `step_id = span_id`: `hop_id = parent_span_id`, `agent = emitter.name`, `tool`, `operation`, `resource_ref`, `started_at` (min), `started_seq`, `started_instance`, `outbound_credential` (attempt 1), `agent_seen = true`; merge attempt into `agent_attempts` (`attempt`, `started_at`, `credential`); `attempts = max(attempts, attempt)`; `required_scopes` from the tool's manifest if known |
| `step.finished` | Merge `{result, http_status, duration_ms}` into `agent_attempts[attempt]`; set `hop_id = parent_span_id` if unset and `agent = emitter.name` unless `step.started` was seen; create a stub step if absent (without `tool`/`operation` the stub stays hidden from queries until `step.started` or `tool.report` fills them; **Proposed**) |
| `claim.reported` | Insert `claims` (one row per event; claims are never updated). Then update the subject's latest claim: `run` → `runs.root_claim`; `hop` → `hops.claim` (stub if needed); `step` → `steps.claim`. "Latest" is the highest `seq` among claims from the same `emitter.instance_id`, else the latest `occurred_at`, ties by `event_id` |
| `tool.report` | Insert `invocations` (decision, outcome, credential, context, caller, timing, idempotency) and `evidence` (effect). If `trace_id` is null: stop here (unlinked; no run, no step). Otherwise upsert `steps` by `step_id`: `tool`, `operation`, `agent = caller.agent` if not already set by an agent event, `required_scopes = decision.required_scopes` (the tool's own report wins over the manifest), `attempts = max(attempts, attempt)`; recompute `outcome` and `effect` |

`steps.hop_id` is always the step event's `parent_span_id`: a hop id, or the run's root span for a call the root agent makes itself. The query layer treats a `hop_id` with no hop row as root level.

Where two events can set one field, the more authoritative one wins whatever the order:

| Field | Wins |
|---|---|
| hop `from_agent`, `chain`, `parent_span_id` | `hop.sent` |
| hop `to_agent` | `hop.received` |
| hop `a2a_context_id` | `hop.received` (the callee's server-assigned id), else `hop.sent` |
| step `agent` | `step.started`, then `step.finished`, then `tool.report` `caller.agent` |
| step `tool`, `operation` | `step.started`, else `tool.report` |
| step `started_at`, `outbound_credential`, `resource_ref`, `idempotency_key_hash` | the lowest attempt |
| one `(tool, invocation_id)` reported under two event ids | the first stored (a tool reports each invocation once); a step known only from a skipped copy keeps `tool = NULL` (hidden) |

Single-writer fields (`hops.exchange`, the caller and callee sides of a hop, the `run.started` columns) assume an SDK re-sends an event with its original `event_id`; an event re-emitted under a new id overwrites them in arrival order (**Open**). Each batch loads and rewrites its whole run under the run lock, so very long runs cost more per batch (**Open**, measure against §16).

### Out-of-order cases

| Arrival order | How it is handled |
|---|---|
| `hop.received` before `hop.sent` | Stub hop with callee-side columns; `sent_at` is `NULL`, `held/requested/delegated_scopes` are `NULL`. `hop.sent` fills the rest. A hop that never gets a `hop.sent` is shown with `sent_at = received_at` and a "possible telemetry gap" note at settlement |
| `hop.sent` without a `hop.received` | `received_at` stays `NULL`: the UI shows **chain broken** at this hop ([context-propagation §5](../architecture/context-propagation.md#5-when-context-is-missing)) |
| `tool.report` before `step.started` | Step row created by the tool report (`agent_seen = false`, `hop_id = NULL`); `step.started` later sets `hop_id`, credential and `started_at` |
| `step.started` without any `tool.report` | Step with `outcome = unknown`, verdict per the "no tool record" column of the verdict table |
| `claim.reported` before the subject exists | The claim row is inserted; the subject stub is created and updated |
| Anything before `run.started` | `runs` stub with `has_run_started = false`; summary columns are filled when `run.started` arrives. Until then the query layer shows `principal` as `{ref: "unknown", alias: null}`, `root_agent` as the `from_agent` of the earliest hop, and `label` as the entry operation or `"(unknown)"` (**Proposed**) |
| Duplicate `event_id` | Ignored before projection |

### Derived fields

Recomputed by `refresh_hop(hop)` after any change to a hop's inputs, and for the hop's children when a hop's inbound credential or kind changes:

| Field | Rule |
|---|---|
| `removed_scopes` | `held_scopes − delegated_scopes` (set difference, sorted); `NULL` while either side is unknown |
| `added_scopes` | `delegated_scopes − held_scopes` |
| `authority_changed` | `removed_scopes ≠ ∅` or `added_scopes ≠ ∅` or the outbound credential `kind` differs from the caller's inbound credential `kind` (the caller's inbound credential is the parent hop's `inbound_credential`, or `runs.root_credential` for a root hop). Unknown inbound kind does not by itself count as a change |
| Credential `kind` check | If `outbound_credential.fp` equals the caller's inbound `fp` **and** `to_agent` is not in that inbound token's `aud`, the stored kind is set to `forwarded` (server confirms or corrects the SDK; [domain-model §6](../architecture/domain-model.md)). The SDK-reported value is kept as `outbound_credential.reported_kind` so the check can be re-run when the caller's inbound credential arrives later |
| `steps.outcome` | `succeeded` if any invocation succeeded, else the outcome of the invocation with the highest `(attempt, received_at)`, else `unknown` ([domain-model §4](../architecture/domain-model.md#4-step-verdict)) |
| `steps.effect` | `effect.kind` of the latest succeeded invocation whose kind is not `none`; otherwise `none` |
| `steps.verdict` (provisional) | `verdicts.step_verdict(claim, outcome, claimed_effects, effect)`; shown as provisional until the run settles |
| Run summary | `refresh_run_summary(run)` once per touched run per batch: `chain` (agents of the longest hop `chain`, ties by earliest `sent_at`), `tools`, `agents`, step counts, `last_ingest_at`, `ended_at` |

Kind `shared` is not set per event: it needs a cross-agent view and is applied at settlement (run level) and by the nightly job (window level).

## 5. Settlement

Definition ([domain-model §5](../architecture/domain-model.md#5-run-status), [ADR-0015](../decisions/0015-causal-ordering-and-run-settlement.md)): a run settles when its root claim is terminal and no event has arrived for `settle_after_s` (default 10 s), or when no event has arrived for 120 s, or 15 minutes after it started. A late event re-opens the run and findings are recomputed. "No event has arrived" is measured on the server's receive time (`last_ingest_at`), so SDK clock skew cannot affect settlement (**Proposed**). "Terminal" root claim means `completed`, `failed` or `indeterminate`, i.e. anything but `running` (**Proposed**: the canonical text does not define it; S5 needs `indeterminate` to count).

```mermaid
stateDiagram-v2
    [*] --> open: first event for trace_id
    open --> open: more events, settle job pushed back
    open --> settled: settle job runs and a settle condition holds
    settled --> open: late event, new settle job
    settled --> [*]: purged by retention
```

Debounced settle job:

1. Every ingest batch upserts one queued `settle_run` job per touched run with `run_after = least(now() + settle_after_s, started_at + SETTLE_MAX_AGE_S)` (`ON CONFLICT … DO UPDATE SET run_after = EXCLUDED.run_after` on the partial unique index of queued jobs). The cap matters: without it a run that never goes quiet would push its job back forever and miss the 15-minute condition.
2. The worker claims the job and locks the run row (`SELECT … FOR UPDATE`).
3. It evaluates the conditions against `now()` and `last_ingest_at`:

| Condition | Eligible at |
|---|---|
| Root claim terminal and quiet | `last_ingest_at + settle_after_s` |
| Quiet for 120 s (`SETTLE_QUIET_S`) | `last_ingest_at + 120 s` |
| 15 min since `started_at` (`SETTLE_MAX_AGE_S`) | `started_at + 15 min` |

4. If none holds yet, the job re-queues itself at the earliest eligible time (at least 1 s ahead) and exits. Re-queueing this way does not count as an attempt.
5. Otherwise it settles in one transaction: link unmatched exchanges; classify credential kinds (`forwarded`, `shared`); build the `RunGraph`; compute verdicts; `findings.evaluate`; compute status; replace findings; write summary columns; set `state = 'settled'`, `settled_at`. Then it upserts a project-level `aggregate_permissions` job for the UTC day the run started, due 2 min later (deduplicated per day, so a busy period's settles share one recompute).

Run-level `shared`: an outbound credential of kind `own` (on a hop or a step) whose fingerprint two or more different agents of the run use as their own. Its kind becomes `shared` on every such hop and step.

Findings are replaced atomically (delete run-scoped rows and insert the new set in one transaction) and keep their `finding_id`s because those are a pure function of the finding's subject and key.

## 6. Jobs

All background work uses the `jobs` table ([database-schema §6](database-schema.md#6-jobs-and-statistics)).

| Type | Trigger | Payload | Work |
|---|---|---|---|
| `settle_run` | Every ingest batch, per run (debounced) | `{trace_id}` | §5 |
| `recompute_run` | Queued by `recompute_ruleset` (deduplicated per trace) | `{trace_id}` | Rebuild graph, verdicts, findings and status for an already settled run with the current rules and settings; `state` and `settled_at` stay, telemetry gaps are judged from `emitter_stats` buckets up to `settled_at` (a drop reported late for an earlier minute, or buckets already purged, can change that judgement). Also queues `aggregate_permissions` for the run's day, since derived kinds and scopes feed the aggregates. An open run is skipped (its settle uses the current rules) |
| `aggregate_permissions` | After each settle, for the run's day (deduplicated per day, due 2 min later); and from the projector for a run's old day when a late event moves its `started_at` to an earlier UTC day | `{day}` | Replace the `permission_usage_daily` and `agent_usage_daily` rows for `day` (UTC) from that day's settled runs, under a per-day advisory lock. Window-level F2 (`credential_shared`) and F3 (`excess_privilege`) findings are not computed yet: no API reads project-level findings, and the report's columns already show the window's unused scopes (**Open**). Because every settle re-queues its day, no nightly run is needed for freshness. A day that starts before `now − retention_days` is skipped, so a day whose runs were purged is never rebuilt from the survivors. Each job rereads every settled run of its day; for very busy projects a per-run usage table that settles upsert into would replace this (**Open**) |
| `purge_retention` | Daily per project, queued by the worker's hourly housekeeping (dedupe key: the UTC date) | `{}` | [database-schema §9](database-schema.md#9-retention-and-purge) |
| `recompute_ruleset` | A settings `PATCH` that changes the set of `sensitive_scope_patterns` or `identity_scopes` (`{stale_only: false}`, every settled run); at worker start, for each project with settled runs whose `ruleset_version` is numerically older than the deployed one (`{stale_only: true}`, those runs only; a rollback recomputes nothing) | `{stale_only}` | Enqueue `recompute_run` for each matching settled run in one statement, due from 30 s later at 20 a second, so settles (due within seconds) are not starved. Settles read the project's rules `FOR SHARE`, so a settings `PATCH` waits for settles that read the old rules and none is missed |

### Queue mechanics

```sql
-- claim
UPDATE jobs SET status = 'running', locked_by = :worker, locked_at = now(), attempts = attempts + 1
WHERE job_id IN (
  SELECT job_id FROM jobs
  WHERE status = 'queued' AND run_after <= now()
  ORDER BY run_after, job_id
  LIMIT :batch
  FOR UPDATE SKIP LOCKED)
RETURNING *;
```

| Aspect | Rule |
|---|---|
| Polling | Every `WORKER_POLL_INTERVAL_MS` (default 1000); `LISTEN/NOTIFY` is a later optimization, not needed at this scale |
| Success | `status = 'succeeded'`, `finished_at` set; succeeded rows are purged after 7 days |
| Failure | Handler exception: `last_error` stored (message only), `status = 'queued'`, `run_after = now() + backoff` where backoff is `min(30 s × 2^(attempts − 1), 15 min)` with ±20 % jitter (**Proposed**); at `max_attempts` (default 5) `status = 'dead'` and a metric/log alert |
| Crash | A job `running` longer than `JOB_LEASE_S` (default 120) is re-queued by the claim loop (`status = 'running' AND locked_at < now() − lease`) |
| Idempotency | Handlers are safe to run twice: they rebuild derived state from stored rows |
| Lease ownership | `succeed`, `fail` and re-queue act only while the claim still holds the row (`status = 'running'`, same `locked_by` and `attempts`); a worker whose lease expired drops its result. A worker claims no more jobs than it can start at once, so a lease never runs out while a job waits for a slot |
| Debounce vs backoff | An ingest batch moves a queued settle job later, never earlier than a failed job's backoff |
| Re-queue with a queued twin | Only one queued job may exist per key, so a running job that must go back in the queue (failure, lease expiry, "run later") merges into a queued twin if one exists: the twin keeps the earlier `run_after` and the higher `attempts`, and the running row is deleted |
| Dedupe | Partial unique index on `(project_id, type, dedupe_key) WHERE status = 'queued'` |
| Concurrency | `WORKER_CONCURRENCY` asyncio tasks per worker (default 4); the run row lock serializes work on one run |

## 7. Verdict and run status computation

Both live in `verdicts` and are pure functions. They run in the projector (provisional) and the worker (final).

```python
def step_verdict(claim: ClaimStatus | None, outcome: StepOutcome,
                 claimed_effects: Sequence[ClaimedEffect], effect: Effect | None) -> Verdict: ...

def run_status(settled: bool, steps: Sequence[StepView], root_claim: ClaimStatus | None,
               findings: Sequence[Finding], has_tool_record: bool) -> RunStatus: ...
```

`step_verdict` implements the table in [domain-model §4](../architecture/domain-model.md#4-step-verdict), including the rule that a `completed` claim naming a `resource_ref` different from the tool's effect is `contradicted`. `run_status` evaluates in order, first match wins ([domain-model §5](../architecture/domain-model.md#5-run-status)):

| Order | Status | Condition |
|---|---|---|
| 1 | `running` | not settled |
| 2 | `failed` | any step verdict `contradicted`; or any step `outcome` `denied`/`failed` with no later success (already encoded in the aggregate `outcome`); or root claim `failed` |
| 3 | `unverified` | any step verdict `unverified` or `indeterminate`; or any `claim_unverified` finding; or root claim `completed` and no tool record at all |
| 4 | `flagged` | any finding |
| 5 | `verified` | otherwise |

Because rule 3 reads findings, the worker's order is: verdicts → findings → status. Roll-ups for `ChainNode.claim_verdict` and `HopSummary.claim_verdict` use the worst verdict in the subtree (`contradicted` > `unverified` > `indeterminate` > `verified`; **Proposed** ranking) and are computed in the query layer from stored step verdicts.

Telemetry gaps (invariant 9): at settlement, if `emitter_stats` shows dropped events for an emitter that appears in the run during the run's time span, `unverified`/`indeterminate` findings and explanations get the suffix "possible telemetry gap". `RunDetail.run.telemetry_gaps` is the per-emitter sum of those drops.

## 8. Concurrency and consistency

| Concern | Design |
|---|---|
| Isolation | `READ COMMITTED` everywhere; correctness comes from locks and commutative upserts, not from serializable transactions |
| Two batches touching one run | Serialized by the per-trace advisory lock (§3 step 5); upserts are also individually safe |
| Late event during settlement | The settle job holds `SELECT … FOR UPDATE` on the run row; the projector's update of `last_ingest_at` waits for it, then sees `state = 'settled'` and re-opens the run and enqueues a new settle job. No event is lost and no stale `settled` state survives |
| Two workers, one job | `FOR UPDATE SKIP LOCKED` (§6) |
| Settings change during settlement | The worker reads settings at the start of the job; a change enqueues `recompute_ruleset`, which converges |
| Findings replacement | Delete and insert of one run's findings in one transaction; readers never see a half-replaced set |

## 9. Privacy guardrails

| Guardrail | Where |
|---|---|
| Allow-listed schema, `extra=forbid`, string caps | `ingest/schemas.py` ([ingest-api §8](../api/ingest-api.md#8-validation-rules)); unknown fields reject the event ([ADR-0013](../decisions/0013-metadata-only-privacy-model.md)) |
| Only validated events are stored | `raw_events.payload` holds the parsed event, never the raw request body |
| No sensitive values in logs | §13 |
| Fingerprint salt | Returned only to authenticated SDK keys with `Cache-Control: no-store`; never logged |
| Retention | Per-project `retention_days`; nightly purge ([database-schema §9](database-schema.md#9-retention-and-purge)) |
| Verification | Canary-secret test over every table (§17) |

## 10. Findings engine

Interface ([findings-rules §1](../architecture/findings-rules.md#1-principles)):

```python
RULESET_VERSION = "1.0.0"

def evaluate(
    run_graph: RunGraph,
    rules: ProjectRules | None = None,   # identity_scopes, sensitive_scopes, declared_needs per agent
) -> list[Finding]: ...

def evaluate_window(
    agent_windows: Sequence[AgentWindow],
    settings: FindingSettings,
    fingerprint_usage: Mapping[str, frozenset[str]],   # own fp -> agents using it
) -> list[Finding]: ...                                  # F3 window and F2 shared
```

| Input | Content |
|---|---|
| `RunGraph` | Frozen dataclasses: run, hops (with held/requested/delegated scopes, credentials, exchange, claims), steps (with verdict, outcome, claims), invocations, claims, `telemetry_gaps`. Built by the worker from rows (`jobs/graph_loader.py`); defined in `findings/graph.py`. `telemetry_gap` is true when an emitter of the run reported dropped events (`emitter_stats.dropped > 0`) between the run's start and settlement |
| Manifests | Applied before the graph is built: each step's `required_scopes` is the tool's own report, else the manifest (`Step.required_scopes` is `R(s)`) |
| `rules` | `sensitive_scope_patterns` and `identity_scopes` from `projects`, `declared_needs` from `agents` |
| History | Not used by the run-level rules yet: cross-run `credential_shared` comes with the window job (WS2-13, `evaluate_window`) |

Output rules: deterministic and sorted by severity (`high` first), then causal position, then `finding_id`. No clocks, randomness or I/O.

Stable `finding_id`: `"fnd_" + sha256("|".join([rule, code, subject.type, subject.id, key]).encode("utf-8")).hexdigest()[:12]`, with `key` per finding:

| Code | `key` (**Proposed** where the canonical text says only "the scope or effect involved") |
|---|---|
| `authority_lost` | the scope `r` |
| `credential_forwarded`, `credential_shared` | the fingerprint `fp`. `credential_shared` is emitted once per agent using the fingerprint (subject = that agent), so each agent's page shows it and ids stay unique |
| `excess_privilege` | the unused scopes sorted and joined by a single space |
| `claim_contradicted`, `claim_unverified` | step subject: the step's `operation`; hop subject: `tool + " " + operation + " " + (resource_ref or "")` of the claimed effect |
| `duplicate_effect`, `outcome_unknown` | step subject: `operation` |

For S1 this yields `fnd_d345d22f0208` (F1, hop `b7ad6b7169203331`, key `orders:write`) and `fnd_d71b434ab650` (F4, step `c8e41f0b6a7d2395`, key `orders.refund`). The sample id in findings-rules §3 is illustrative.

`findings.summary(findings, status, steps_total) -> str` builds the one-sentence `RunDetail.summary` ([findings-rules §6](../architecture/findings-rules.md#6-ordering-and-presentation)) by joining the titles of the top two findings; the worker stores it on `runs.summary`. Per-code clause templates are a later polish (**Open**). `verdicts/explain.py` builds `StepDetail.explanation`.

Rule details settled in code (**Proposed**): F1's broken-path case drops the hops after a `context = missing` hop from `P(s)`, but the "chain context was lost after {agent}" wording is not built yet (**Open**); F3 counts a step as allowed unless its outcome is `denied`, and `held(a)` is the credentials an agent received on hops plus the `own`/`shared` credentials it used; F4 matches a claimed effect without `resource_ref` on tool and operation alone. A credential with `scope_source = unknown` (opaque, scopes not known) is skipped by F1 and F3; the root agent's own use of the user credential is excluded from F3. `evaluate` keeps one finding per `finding_id` (the most severe), so a claim listing one effect twice cannot break the findings insert.

Test strategy for this package: [testing-strategy](../plan/testing-strategy.md); the oracle is the S1–S7 table in findings-rules §7.

## 11. Query layer

`query` turns rows into the exact shapes of [`types.ts`](../../web/src/lib/api/types.ts). Pydantic response models carry the TypeScript names (`RunSummary`, `RunsPage`, `RunDetail`, `HopSummary`, `HopDetail`, `StepSummary`, `StepDetail`, `PermissionsReport`, …) so the OpenAPI document produces the same type names ([ADR-0011](../decisions/0011-contract-first-api-and-generated-types.md)). A contract test compares the generated OpenAPI schema against a JSON schema derived from `types.ts` (**Proposed**).

| Read model | Built from |
|---|---|
| `RunSummary` | One `runs` row; `principal` from `principal_ref`/`principal_alias`; `settled = (state = 'settled')`; `top_finding` from `top_finding_*` columns |
| `RunDetail` | `runs` + `hops` + `steps` + `claims` (hop and run subjects) + `findings`. Hops and steps in causal order: depth-first from the run's root span over `parent_span_id`, siblings by `(sent_instance, sent_seq)` when they share an emitter instance, else `sent_at`, then `hop_id`. Nodes: `principal`, agents in order of first appearance, tools; `claim_verdict` is the subtree roll-up |
| `HopSummary`/`HopDetail` | `hops` row plus `steps` whose `hop_id` matches (`downstream`; `decision` from the step's latest invocation) |
| `StepSummary`/`StepDetail` | `steps` row plus `claims` (step subject), `invocations` joined with `evidence` (`Invocation.effect`), `agent_attempts` |
| `PermissionsReport` | §12 |
| `SetupStatus` | `projects`, `api_keys`, `agents`, `tools` + `tool_operations`, `emitter_stats` (24 h events), counts of `hops.context = 'missing'` and `invocations.trace_id IS NULL` |

Queries are explicit (no ORM lazy loading): `RunDetail` is five indexed reads by `(project_id, trace_id)`. Public responses never include `raw_events` payloads.

### Attention sort

Stored generated columns on `runs` ([database-schema §4](database-schema.md#4-runs-and-run-graph)):

```sql
attention_rank smallint GENERATED ALWAYS AS (CASE status
  WHEN 'failed' THEN 0 WHEN 'unverified' THEN 1 WHEN 'flagged' THEN 2
  WHEN 'running' THEN 3 WHEN 'verified' THEN 4 END) STORED,
severity_rank smallint GENERATED ALWAYS AS (CASE top_severity
  WHEN 'high' THEN 0 WHEN 'medium' THEN 1 WHEN 'low' THEN 2 ELSE 3 END) STORED
```

Order: `(attention_rank, severity_rank, started_at DESC, trace_id DESC)`, served by one composite index. The keyset predicate is the expanded OR form (row comparison does not work with mixed directions); the full query is in [database-schema §7](database-schema.md#7-sample-queries). `status` filters use the same index because each status maps to one `attention_rank`.

### Permissions report aggregation

Per [findings-rules §5 F3](../architecture/findings-rules.md#f3--more-access-than-needed--excess_privilege), per agent over the window:

1. `aggregate_permissions` writes one `permission_usage_daily` row per `(agent, scope, day)` with `held_runs`, `used_runs`, `requested_runs`, from settled runs started that UTC day:
   - held by agent `a` in a run: scopes of the credential `a` received (inbound credential of the hop whose `to_agent = a`);
   - used: `required_scopes` of `a`'s steps the tool did not deny, plus scopes required by such steps below `a`'s outbound hops that `a` delegated. A step without a tool record counts, as in run-level F3, so an uninstrumented tool does not make scopes look unused;
   - requested: `requested_scopes` on `a`'s outbound hops that a step below the hop required, whatever its outcome (a broad request no step needed is `unused`, per findings-rules F3);
   - opaque credentials (`scope_source` unknown) add no held scopes. Held also includes credentials `a` used as its own (`own`, `shared`) on hops and steps. As in run-level F3, the user's credential the root agent holds is not counted: its scopes are the user's, not something the agent's owner can narrow (decided 2026-12-09).
2. It writes `agent_usage_daily` with `runs_observed` and per-kind call counts (outbound credentials of hops from and steps by the agent).
3. At request time the query layer sums the rows in the window, then computes per agent: `granted` = scopes with `held_runs > 0`; `used` = `used_runs > 0`; `requested_only` = `requested_runs > 0` and not used; `unused` = `granted − used − requested_only − identity_scopes`; `suggested` = `used ∪ requested_only ∪ declared_needs`; `sensitive_unused` = `unused` matching `sensitive_scope_patterns`; `confidence = "low"` when `runs_observed < 5`.
4. The report reads only the daily tables, in one `REPEATABLE READ` snapshot. Today's row is current because each settle re-aggregates its run's day about 2 min later. The window is whole UTC days (today and the 6 or 29 before it); findings use the same start. `unused` treats a held `prefix:*` as used when a used or requested-only scope falls under it. Implementation: `findings/usage.py` (pure), `jobs/permissions.py`, `query/permissions.py`.

Scope matching uses the findings rules (exact, or `prefix:*` wildcards, [findings-rules §4](../architecture/findings-rules.md#4-shared-definitions)); `fnmatch` is not used for scopes. Aggregates are kept for `max(retention_days, 35)` days so a 30-day window works when retention is shorter (**Proposed**; they contain no trace ids, see [database-schema §9](database-schema.md#9-retention-and-purge)).

### Export bundle hashing

`GET …/export` builds `{bundle_version: 1, generated_at, project, run, hops, steps}` from the same read models as the detail endpoints, serializes it as canonical JSON (`json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)` as UTF-8; the schema contains no floats, so this is stable), takes the lowercase hex SHA-256, adds it as `sha256`, and returns the object. The bundle is built in memory (a run has at most tens of hops and steps; at most about 1 MB). The server does not store bundles.

## 12. Error handling

| Layer | Behaviour |
|---|---|
| All APIs | Exceptions map to RFC 9457 problem details (`type`, `title`, `status`, `detail`, `instance` = request id). `RequestValidationError` becomes `422` with `errors: [{loc, msg}]`. Unhandled exceptions become `500` with a generic body and are logged with the request id and stack trace; stack traces and SQL never reach the client |
| Ingest | Per-event errors are `rejected` entries; whole-request errors per [ingest-api §11](../api/ingest-api.md#11-errors-rfc-9457). Transient database errors: `503` + `Retry-After: 2` |
| Query | Cross-project and unknown ids both return `404`. Concurrency conflicts on settings use last-write-wins (**Proposed**) |
| Worker | Handler exceptions follow §6; messages stored in `jobs.last_error` are truncated to 1,000 characters and never include event payloads |
| Request id | `X-Request-ID` is accepted if it matches `^[A-Za-z0-9_-]{8,64}$`, else generated; echoed on every response and in every log line |

## 13. Logging, metrics, health

| Aspect | Design |
|---|---|
| Logs | Structured JSON to stdout: `ts`, `level`, `event`, `request_id`, `project_id`, `key_id`, `route`, `status`, `duration_ms`. Never log request bodies, credentials, fingerprints, scopes or salts |
| `GET /healthz` | Liveness: returns `200` if the process is up; no database call |
| `GET /readyz` | Readiness: `200` if a `SELECT 1` succeeds and the Alembic revision equals head; otherwise `503` |
| `GET /metrics` | Prometheus text exposition (**Proposed**; assumption: the `prometheus-client` package). Not exposed through the public ingress by default |

Metric names (**Proposed**):

| Metric | Type | Labels |
|---|---|---|
| `chainsight_ingest_events_total` | counter | `outcome` (`accepted`, `duplicate`, `rejected`), `reason` |
| `chainsight_ingest_batches_total` | counter | `status` |
| `chainsight_ingest_batch_seconds` | histogram | none |
| `chainsight_sdk_dropped_events_total` | counter | none |
| `chainsight_jobs_total` | counter | `type`, `result` (`succeeded`, `retried`, `dead`) |
| `chainsight_job_lag_seconds` | gauge | `type` (oldest eligible queued job age) |
| `chainsight_open_runs` | gauge | none |
| `chainsight_http_request_seconds` | histogram | `route`, `method`, `status` |

## 14. Authentication

### API keys (ingest)

| Item | Design |
|---|---|
| Format | `csk_agent_<32 base62>` or `csk_tool_<32 base62>`, generated with `secrets` (192 bits of entropy or more) |
| Storage | `key_hash = SHA-256(full key)` (32 bytes) and `prefix` = the role prefix plus the first 8 characters of the secret (`csk_agent_7Hq2b9Xa`). A fast hash is appropriate because the secret is high-entropy random, not a password |
| Lookup | Parse the prefix, select candidate rows `WHERE prefix = :p` (indexed), compare `key_hash` with `hmac.compare_digest`. Wrong prefix shape returns `401` without a query |
| Cache | In-process cache of `(prefix, hash) → (key_id, project_id, role, bound_name, revoked)` with TTL `KEY_CACHE_TTL_S` (default 10 s; **Proposed**). Revocation is therefore effective within the TTL on every replica; negative results are cached for 2 s. The cache holds at most 10,000 entries (least recently used dropped first), and lookups that miss it are limited to 50 a second per process (`429` beyond that) |
| Revocation | `POST …/keys/{key_id}/revoke` sets `revoked_at`; revoked keys return `401`. Keys are never deleted while events reference them |
| Roles | `agent` and `tool`; a tool key carries `bound_name` ([ADR-0006](../decisions/0006-role-scoped-ingest-keys.md)) |

### Dashboard sessions ([ADR-0016](../decisions/0016-dashboard-auth-local-accounts.md))

| Item | Design (**Proposed** unless the ADR states otherwise) |
|---|---|
| Passwords | argon2id with the library's default cost parameters (`argon2-cffi`; parameters to be reviewed against OWASP guidance before launch); minimum length 12, maximum 1024 (bounds hashing work); hashing runs in a worker thread; a dummy hash is verified for unknown emails to equalize timing |
| Session token | 32 random bytes (`secrets.token_urlsafe(32)`) in cookie `cs_session`; the database stores only its SHA-256 (`sessions.session_id`) |
| Cookie attributes | `HttpOnly; Secure` (`Secure` off only when `COOKIE_SECURE=false` for local development); `SameSite=Lax`; `Path=/` |
| Lifetime | 12 h idle timeout, 7 days absolute (`SESSION_IDLE_TTL_S`, `SESSION_ABSOLUTE_TTL_S`); `last_seen_at` updated at most once a minute |
| CSRF | `SameSite=Lax` plus an `Origin` check on every `POST`, `PATCH`, `PUT`, `DELETE`: `Origin` (or, if absent, the `Referer` origin) must be in `ALLOWED_ORIGINS`, else `403 csrf`. Bodies must be `application/json`, which a cross-site HTML form cannot send. The BFF forwards the browser's `Origin`. A double-submit token is not used because the BFF would have to proxy it for no extra protection against the same-site threat model |
| Login throttling | 5 failures per 15 minutes per email and per client IP, in an in-memory limiter (per replica, so a restart resets it). Each attempt is counted before the password check (so a parallel burst gets no more than five guesses), and a success clears the email's count and gives back its IP attempt. At most four password verifications run at once per replica. Accepted risk: five wrong passwords for a known email lock that user out for 15 minutes, and an attacker can repeat it; v1 accepts this for a small, internal user base. The client IP is the direct peer, or the last `X-Forwarded-For` entry when the peer is in `CHAINSIGHT_TRUSTED_PROXY_IPS` |
| First user | `python -m chainsight_server.admin create-user --email … --name …` (password read from a prompt, or one line on stdin), or `BOOTSTRAP_ADMIN_EMAIL`/`BOOTSTRAP_ADMIN_PASSWORD` on an empty database (checked under a table lock at API start). `create-project --slug … --name … --owner <email>` and `create-key --project … --role agent\|tool --name … [--tool …]` cover the rest of setup until the admin API (WS2-14) lands. There is no public signup in v1 |
| Authorization | `memberships.role` `owner` or `member`; project routes resolve the project by slug and require a membership row; non-members get `404` |

## 15. Configuration

12-factor environment variables, parsed once by `settings.py` (pydantic-settings). Prefix `CHAINSIGHT_`.

| Variable | Default | Meaning |
|---|---|---|
| `CHAINSIGHT_DATABASE_URL` | required | `postgresql+asyncpg://user:pass@host:5432/chainsight` |
| `CHAINSIGHT_DB_POOL_SIZE` | `10` | SQLAlchemy pool size per process |
| `CHAINSIGHT_DB_MAX_OVERFLOW` | `10` | Extra connections |
| `CHAINSIGHT_ENV` | `production` | `development` enables pretty logs |
| `CHAINSIGHT_LOG_LEVEL` | `INFO` | |
| `CHAINSIGHT_PUBLIC_INGEST_URL` | required | Returned as `SetupStatus.ingest_url` |
| `CHAINSIGHT_ALLOWED_ORIGINS` | required | Comma-separated origins for the CSRF check |
| `CHAINSIGHT_COOKIE_SECURE` | `true` | |
| `CHAINSIGHT_TRUSTED_PROXY_IPS` | empty | Comma-separated peer IPs or CIDR ranges (the BFF; a range covers a container network whose addresses change between starts; a bad entry stops startup) whose `X-Forwarded-For` gives the client IP for login throttling (**Proposed**). Without it every login seen through the BFF shares one IP, so five failures anywhere would block all sign-ins for 15 minutes |
| `CHAINSIGHT_SESSION_IDLE_TTL_S` | `43200` | |
| `CHAINSIGHT_SESSION_ABSOLUTE_TTL_S` | `604800` | |
| `CHAINSIGHT_KEY_CACHE_TTL_S` | `10` | |
| `CHAINSIGHT_INGEST_RPS_PER_KEY` | `20` | Burst is twice this ([ingest-api §10](../api/ingest-api.md#10-rate-limits-proposed)) |
| `CHAINSIGHT_INGEST_EVENTS_PER_S_PER_KEY` | `2000` | |
| `CHAINSIGHT_INGEST_EVENTS_PER_S_PER_PROJECT` | `5000` | |
| `CHAINSIGHT_MAX_BATCH_BYTES_GZIP` | `524288` | |
| `CHAINSIGHT_MAX_BATCH_BYTES_RAW` | `4194304` | |
| `CHAINSIGHT_WORKER_POLL_INTERVAL_MS` | `1000` | |
| `CHAINSIGHT_WORKER_BATCH_SIZE` | `10` | Jobs claimed per poll |
| `CHAINSIGHT_WORKER_CONCURRENCY` | `4` | |
| `CHAINSIGHT_JOB_LEASE_S` | `120` | |
| `CHAINSIGHT_JOB_MAX_ATTEMPTS` | `5` | |
| `CHAINSIGHT_SETTLE_QUIET_S` | `120` | Quiet-time settle condition |
| `CHAINSIGHT_SETTLE_MAX_AGE_S` | `900` | Age settle condition |
| `CHAINSIGHT_DEFAULT_RETENTION_DAYS` | `14` | Default for new projects |
| `CHAINSIGHT_DEFAULT_SETTLE_AFTER_S` | `10` | Default for new projects |
| `CHAINSIGHT_BOOTSTRAP_ADMIN_EMAIL` | unset | Create a first user on an empty database |
| `CHAINSIGHT_BOOTSTRAP_ADMIN_PASSWORD` | unset | |
| `CHAINSIGHT_METRICS_ENABLED` | `true` | |

Per-project values (retention, settle window, sensitive and identity scopes) live in the database ([query-api §12](../api/query-api.md#12-settings)), not in the environment. The per-project fingerprint salt is stored in `projects.fingerprint_salt`, in plaintext in v1; encrypting it with a key from the environment is a later hardening step (**Proposed**; it is a secret, so database backups must be protected).

## 16. Performance budgets (Proposed)

Targets to design and test against, not measurements; none has been benchmarked. Reference environment (assumption): one API replica and one worker, 2 vCPU, PostgreSQL 16 on the same host, 10,000 runs retained.

| Operation | Budget |
|---|---|
| `POST /v1/events`, 100 events, server time | p95 under 150 ms |
| Sustained ingest | At least 500 events/s across the project |
| `settle_run` for a run with 10 hops and 20 steps | p95 under 250 ms |
| Settlement latency after the last event | `settle_after_s` + under 2 s (poll interval + job) |
| `GET …/runs` (50 items) | p95 under 200 ms |
| `GET …/runs/{trace_id}` | p95 under 300 ms |
| `GET …/permissions` (30d, 20 agents) | p95 under 500 ms |
| Nightly jobs | Complete within 10 minutes for a project of this size |

The SDK-side overhead goal (under 1 ms p95 per instrumented call) is the SDK workstream's, not the server's.

## 17. How WS2 tests this

Strategy and CI wiring: [testing-strategy](../plan/testing-strategy.md). Server-specific coverage:

| Layer | What is tested |
|---|---|
| Unit | `verdicts` tables and `run_status`; `findings` rules F1–F5 on hand-built graphs; `finding_id` stability; validators and regexes |
| Scenario oracle | S1–S7 event fixtures posted through the real API, settled by the real worker against PostgreSQL 16; stored verdicts, findings and statuses must equal the [oracle](../architecture/findings-rules.md#7-scenario-catalogue-and-test-oracle). Built: S1 in `test_settlement`, S2–S7 as hand-written SDK-shaped streams in `tests/scenarios.py` checked by `test_scenario_streams` (until the WS4 demo suite replays them through the real SDKs) |
| Property | Shuffle and duplicate each scenario's events and split them into random batches: the projected rows, verdicts and findings must be identical (out-of-order and idempotency) |
| Contract | Role matrix (agent key posting `tool.report` gets `403`; tool key for another tool gets `403`); `extra=forbid`; response shapes against `types.ts`; problem+json bodies |
| Privacy | Canary secret placed in every field the SDKs touch; after the demo suite, a scan of every table must not find it ([overview §1](../architecture/overview.md#architectural-drivers)) |
| Tenancy | Two projects with the same `trace_id` and `event_id`: no cross-reads or cross-writes |
| Jobs | Two workers against one queue: no double processing; retry and dead-letter behaviour; crash lease recovery |
| Migrations | Upgrade from empty to head, downgrade one step, upgrade again ([database-schema §10](database-schema.md#10-alembic-conventions)) |
| Performance | The budgets in §16 as a non-blocking CI job |

## 18. Open points

| Topic | Choice made here (Proposed) |
|---|---|
| Terminal root claim | Anything but `running` |
| Orphan hop row | Created with `from_agent = 'unknown'` |
| Aggregate retention | `max(retention_days, 35)` days |
| Manifest changes and settled runs | Not re-evaluated until a `recompute_run` |
| Step-credential `kind` | Hops are classified `forwarded` by fingerprint equality; a step's outbound credential reuses the agent's working token, so F2 considers hop credentials only ([findings-rules §5 F2](../architecture/findings-rules.md#f2--token-forwarded-or-shared--credential_forwarded-credential_shared)) |
| Hop that delegates nothing (S7) | `hop.sent` and `hop.received` require a credential, but in S7 each agent calls with its own service key and hands the next agent nothing. The S7 stream sends an opaque per-hop session credential (`kind: unknown`, no scopes, `scope_source: unknown`) and the stored results equal the oracle. Carrying the service key on the hop instead adds `credential_forwarded` at billing → orders and `credential_shared` at support-agent, which the oracle does not list. To confirm with WS1: what the SDK sends when an A2A call carries no credential (this convention, or make the hop credential optional in the event schema) |
