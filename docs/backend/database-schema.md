# Database schema

> **Status:** Draft for Round 2 · **Owner:** WS2

PostgreSQL 16 schema for the ChainSight server. It is the physical form of the entities in [domain-model.md §2](../architecture/domain-model.md#2-entities); code that reads or writes it is described in [backend-design.md](backend-design.md). DDL here is the target for the first Alembic migrations (assumption: Alembic autogeneration is reviewed and adjusted by hand, see §10). Items marked **Proposed** are choices where the canonical docs are silent.

## 1. Conventions

| Topic | Rule |
|---|---|
| Names | `snake_case`, plural table names (except where noted), constraint names from the naming convention in §10 |
| Tenancy | Every table except `users` and `sessions` has `project_id uuid NOT NULL` and it is the **first column of every primary key and index** that serves project queries. `project_id` is a foreign key to `projects` with `ON DELETE CASCADE` |
| Enums | `text` plus `CHECK (… IN (…))` with the exact values of [domain-model §3](../architecture/domain-model.md#3-canonical-enums); no PostgreSQL `ENUM` types (changing a CHECK is a cheap migration; altering an enum is not) |
| Ids | `uuid` for server-created ids (`gen_random_uuid()`), `text` with a regex `CHECK` for SDK-created ids (`trace_id` 32 hex, span-shaped ids 16 hex) |
| Times | `timestamptz`, always UTC; millisecond precision is kept because events carry it |
| Scopes | `text[] NOT NULL DEFAULT '{}'`; treated as sets (the application sorts and de-duplicates before writing) |
| JSONB | Only for data that is read whole and never filtered or joined on: credentials (`CredentialView` plus `salt_epoch`), exchange, A2A ids that are display-only, attempt lists, claimed effects, and the stored event payload |
| Nullability | Columns that are filled by one of several events arriving in any order are nullable (a "stub row" is legal, [backend-design §4](backend-design.md#4-projector-rules)); constraints that need two events are enforced by the application, not by `NOT NULL` |
| No soft links via FK | Event ids in `findings.evidence_event_ids` are not foreign keys: `raw_events` may later be partitioned and is purged on its own schedule |

Regex shorthand used in the DDL: `trace_id` `~ '^[0-9a-f]{32}$'`; span ids `~ '^[0-9a-f]{16}$'`.

## 2. Identity and tenancy

```sql
CREATE TABLE users (
    user_id        uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email          text NOT NULL CHECK (email = lower(email) AND length(email) <= 254),
    display_name   text NOT NULL CHECK (length(display_name) BETWEEN 1 AND 80),
    password_hash  text NOT NULL,                       -- argon2id encoded string
    created_at     timestamptz NOT NULL DEFAULT now(),
    disabled_at    timestamptz
);
CREATE UNIQUE INDEX users_email_key ON users (email);

CREATE TABLE sessions (
    session_id     bytea PRIMARY KEY CHECK (octet_length(session_id) = 32),  -- SHA-256 of the cookie token
    user_id        uuid NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
    created_at     timestamptz NOT NULL DEFAULT now(),
    last_seen_at   timestamptz NOT NULL DEFAULT now(),
    expires_at     timestamptz NOT NULL                 -- absolute expiry; idle expiry is last_seen_at + TTL
);
CREATE INDEX sessions_user_idx    ON sessions (user_id);
CREATE INDEX sessions_expires_idx ON sessions (expires_at);

CREATE TABLE projects (
    project_id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    slug                     text NOT NULL CHECK (slug ~ '^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$'),
    name                     text NOT NULL CHECK (length(name) BETWEEN 1 AND 80),
    fingerprint_salt         bytea NOT NULL CHECK (octet_length(fingerprint_salt) = 32),  -- secret
    salt_epoch               integer NOT NULL DEFAULT 1 CHECK (salt_epoch >= 1),
    retention_days           integer NOT NULL DEFAULT 14 CHECK (retention_days BETWEEN 1 AND 365),
    settle_after_s           integer NOT NULL DEFAULT 10 CHECK (settle_after_s BETWEEN 2 AND 300),
    sensitive_scope_patterns text[] NOT NULL
        DEFAULT ARRAY['hr:*','customers:*','payments:*','*:admin','admin:*','*:delete'],
    identity_scopes          text[] NOT NULL
        DEFAULT ARRAY['openid','profile','email','offline_access'],
    created_at               timestamptz NOT NULL DEFAULT now(),
    created_by               uuid REFERENCES users (user_id) ON DELETE SET NULL
);
-- projects has project_id as its own key; it is the tenant root.
CREATE UNIQUE INDEX projects_slug_key ON projects (slug);

CREATE TABLE memberships (
    project_id   uuid NOT NULL REFERENCES projects (project_id) ON DELETE CASCADE,
    user_id      uuid NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
    role         text NOT NULL CHECK (role IN ('owner','member')),
    created_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (project_id, user_id)
);
CREATE INDEX memberships_user_idx ON memberships (user_id);

CREATE TABLE api_keys (
    key_id        uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id    uuid NOT NULL REFERENCES projects (project_id) ON DELETE CASCADE,
    role          text NOT NULL CHECK (role IN ('agent','tool')),
    bound_name    text CHECK (bound_name ~ '^[a-z0-9][a-z0-9._-]{0,62}$'),
    label         text NOT NULL CHECK (length(label) BETWEEN 1 AND 80),
    prefix        text NOT NULL CHECK (prefix ~ '^csk_(agent|tool)_[0-9A-Za-z]{8}$'),
    key_hash      bytea NOT NULL CHECK (octet_length(key_hash) = 32),   -- SHA-256 of the full key
    created_at    timestamptz NOT NULL DEFAULT now(),
    created_by    uuid REFERENCES users (user_id) ON DELETE SET NULL,
    last_used_at  timestamptz,
    revoked_at    timestamptz,
    CHECK ((role = 'tool') = (bound_name IS NOT NULL))                  -- tool keys are bound; agent keys are not
);
CREATE UNIQUE INDEX api_keys_hash_key    ON api_keys (key_hash);
CREATE INDEX        api_keys_prefix_idx  ON api_keys (prefix);
CREATE INDEX        api_keys_project_idx ON api_keys (project_id, created_at DESC);
```

`projects` is the tenant root and has no separate `project_id` foreign key. `fingerprint_salt` is stored in plaintext in v1 ([backend-design §15](backend-design.md#15-configuration)). `api_keys.prefix` is the display prefix from [domain-model §1](../architecture/domain-model.md#1-identifiers): the role prefix and the first 8 characters of the secret (`csk_agent_7Hq2b9Xa`), returned as `ApiKey.prefix`; the dashboard draws the masking dots after it.

## 3. Event store and catalog

```sql
CREATE TABLE raw_events (
    project_id        uuid NOT NULL REFERENCES projects (project_id) ON DELETE CASCADE,
    event_id          uuid NOT NULL,
    event_ts          timestamptz NOT NULL,        -- timestamp embedded in the UUIDv7 (pure function of event_id)
    received_at       timestamptz NOT NULL DEFAULT now(),
    key_id            uuid NOT NULL REFERENCES api_keys (key_id),
    type              text NOT NULL CHECK (type IN (
                        'run.started','hop.sent','hop.received','credential.exchanged',
                        'step.started','step.finished','claim.reported','tool.report')),
    schema_version    smallint NOT NULL CHECK (schema_version >= 1),
    trace_id          text CHECK (trace_id ~ '^[0-9a-f]{32}$'),
    span_id           text NOT NULL CHECK (span_id ~ '^[0-9a-f]{16}$'),
    parent_span_id    text CHECK (parent_span_id ~ '^[0-9a-f]{16}$'),
    emitter_kind      text NOT NULL CHECK (emitter_kind IN ('agent','tool')),
    emitter_name      text NOT NULL,
    emitter_instance  text NOT NULL,
    occurred_at       timestamptz NOT NULL,
    seq               bigint NOT NULL CHECK (seq >= 1),
    payload           jsonb NOT NULL,              -- the validated event as accepted; never the raw request body
    PRIMARY KEY (project_id, event_id)             -- ingest idempotency key
);
CREATE INDEX raw_events_trace_idx    ON raw_events (project_id, trace_id, occurred_at) WHERE trace_id IS NOT NULL;
CREATE INDEX raw_events_received_idx ON raw_events (project_id, received_at);   -- retention purge per project

CREATE TABLE agents (
    project_id      uuid NOT NULL REFERENCES projects (project_id) ON DELETE CASCADE,
    name            text NOT NULL CHECK (name ~ '^[a-z0-9][a-z0-9._-]{0,62}$'),
    first_seen      timestamptz NOT NULL,
    last_seen       timestamptz NOT NULL,
    declared_needs  text[] NOT NULL DEFAULT '{}',
    PRIMARY KEY (project_id, name)
);

CREATE TABLE tools (
    project_id            uuid NOT NULL REFERENCES projects (project_id) ON DELETE CASCADE,
    name                  text NOT NULL CHECK (name ~ '^[a-z0-9][a-z0-9._-]{0,62}$'),
    manifest_version      text,                    -- NULL until a manifest is published
    manifest_updated_at   timestamptz,
    first_seen            timestamptz NOT NULL,
    last_seen             timestamptz NOT NULL,
    PRIMARY KEY (project_id, name)
);

CREATE TABLE tool_operations (
    project_id         uuid NOT NULL,
    tool               text NOT NULL,
    name               text NOT NULL CHECK (name ~ '^[a-z0-9][a-z0-9._-]{0,95}$'),
    required_scopes    text[] NOT NULL DEFAULT '{}',
    effect             text NOT NULL CHECK (effect IN ('none','created','updated','deleted')),
    idempotent         boolean NOT NULL,
    resource_pattern   text CHECK (length(resource_pattern) <= 128),
    PRIMARY KEY (project_id, tool, name),
    FOREIGN KEY (project_id, tool) REFERENCES tools (project_id, name) ON DELETE CASCADE
);
```

`event_ts` is written by the application from the UUIDv7's 48-bit millisecond timestamp. Because it is a pure function of `event_id`, adding it to the primary key later (§9, partitioning) does not change the uniqueness semantics.

## 4. Runs and run graph

```sql
CREATE TABLE runs (
    project_id         uuid NOT NULL REFERENCES projects (project_id) ON DELETE CASCADE,
    trace_id           text NOT NULL CHECK (trace_id ~ '^[0-9a-f]{32}$'),
    -- from run.started (NULL on a stub run)
    has_run_started    boolean NOT NULL DEFAULT false,
    label              text CHECK (length(label) <= 80),
    entry_operation    text,
    principal_ref      text CHECK (principal_ref ~ '^u_[0-9a-f]{12}$'),
    principal_alias    text CHECK (length(principal_alias) <= 64),
    root_agent         text,
    root_span_id       text CHECK (root_span_id ~ '^[0-9a-f]{16}$'),
    root_credential    jsonb,
    -- lifecycle
    state              text NOT NULL DEFAULT 'open' CHECK (state IN ('open','settled')),
    status             text NOT NULL DEFAULT 'running'
                         CHECK (status IN ('running','failed','unverified','flagged','verified')),
    root_claim         text CHECK (root_claim IN ('running','completed','failed','indeterminate')),
    orphan             boolean NOT NULL DEFAULT false,
    started_at         timestamptz NOT NULL,
    ended_at           timestamptz,
    last_ingest_at     timestamptz NOT NULL DEFAULT now(),   -- server receive time; drives settlement
    settled_at         timestamptz,
    ruleset_version    text,
    summary            text,                                 -- one-sentence explanation (RunDetail.summary)
    -- denormalized summary for the runs list
    chain              text[] NOT NULL DEFAULT '{}',
    agents             text[] NOT NULL DEFAULT '{}',
    tools              text[] NOT NULL DEFAULT '{}',
    steps_total        integer NOT NULL DEFAULT 0,
    steps_verified     integer NOT NULL DEFAULT 0,
    steps_contradicted integer NOT NULL DEFAULT 0,
    steps_unverified   integer NOT NULL DEFAULT 0,
    steps_indeterminate integer NOT NULL DEFAULT 0,
    findings_high      integer NOT NULL DEFAULT 0,
    findings_medium    integer NOT NULL DEFAULT 0,
    findings_low       integer NOT NULL DEFAULT 0,
    top_severity       text CHECK (top_severity IN ('high','medium','low')),
    top_finding_code   text CHECK (top_finding_code IN (
                         'authority_lost','credential_forwarded','credential_shared','excess_privilege',
                         'claim_contradicted','claim_unverified','duplicate_effect','outcome_unknown')),
    top_finding_title  text,
    -- attention order (domain-model section 5)
    attention_rank     smallint GENERATED ALWAYS AS (CASE status
                         WHEN 'failed' THEN 0 WHEN 'unverified' THEN 1 WHEN 'flagged' THEN 2
                         WHEN 'running' THEN 3 WHEN 'verified' THEN 4 END) STORED,
    severity_rank      smallint GENERATED ALWAYS AS (CASE top_severity
                         WHEN 'high' THEN 0 WHEN 'medium' THEN 1 WHEN 'low' THEN 2 ELSE 3 END) STORED,
    PRIMARY KEY (project_id, trace_id),
    CHECK ((state = 'settled') = (settled_at IS NOT NULL))
);
-- runs list, default order: failed, unverified, flagged, running, verified; severity; newest
CREATE INDEX runs_attention_idx ON runs (project_id, attention_rank, severity_rank, started_at DESC, trace_id DESC);
CREATE INDEX runs_newest_idx    ON runs (project_id, started_at DESC, trace_id DESC);
CREATE INDEX runs_agents_idx    ON runs USING gin (agents);
CREATE INDEX runs_trace_prefix_idx ON runs (project_id, trace_id text_pattern_ops);   -- q = trace id prefix
-- retention purge and settlement scans
CREATE INDEX runs_purge_idx     ON runs (project_id, last_ingest_at) WHERE state = 'settled';
CREATE INDEX runs_open_idx      ON runs (project_id, last_ingest_at) WHERE state = 'open';

CREATE TABLE hops (
    project_id            uuid NOT NULL,
    trace_id              text NOT NULL,
    hop_id                text NOT NULL CHECK (hop_id ~ '^[0-9a-f]{16}$'),
    parent_span_id        text CHECK (parent_span_id ~ '^[0-9a-f]{16}$'),
    -- caller side (hop.sent); NULL until it arrives
    from_agent            text,                      -- 'unknown' for an orphan hop (context missing)
    to_agent              text,
    chain                 text[] NOT NULL DEFAULT '{}',
    protocol              text CHECK (protocol IN ('a2a','http')),
    sent_at               timestamptz,
    sent_seq              bigint,
    sent_instance         text,
    a2a_message_id        text,
    held_scopes           text[],
    requested_scopes      text[],
    delegated_scopes      text[],
    outbound_credential   jsonb,                     -- CredentialView + salt_epoch + reported_kind (the SDK's); kind is server-confirmed
    -- callee side (hop.received); NULL until it arrives
    received_at           timestamptz,
    context               text NOT NULL DEFAULT 'present' CHECK (context IN ('present','missing')),
    a2a_task_id           text,
    a2a_context_id        text,
    inbound_credential    jsonb,
    -- credential.exchanged
    exchange              jsonb,                     -- {method, audience, subject_fp, requested_scopes, granted_scopes, result_fp, at}
    -- derived
    removed_scopes        text[],
    added_scopes          text[],
    authority_changed     boolean NOT NULL DEFAULT false,
    claim                 text CHECK (claim IN ('running','completed','failed','indeterminate')),
    claim_verdict         text CHECK (claim_verdict IN ('verified','contradicted','unverified','indeterminate')),
    PRIMARY KEY (project_id, trace_id, hop_id),
    FOREIGN KEY (project_id, trace_id) REFERENCES runs (project_id, trace_id) ON DELETE CASCADE
);
CREATE INDEX hops_parent_idx ON hops (project_id, trace_id, parent_span_id);
CREATE INDEX hops_to_agent_idx ON hops (project_id, to_agent, sent_at DESC);
CREATE INDEX hops_missing_ctx_idx ON hops (project_id) WHERE context = 'missing';

CREATE TABLE steps (
    project_id            uuid NOT NULL,
    trace_id              text NOT NULL,
    step_id               text NOT NULL CHECK (step_id ~ '^[0-9a-f]{16}$'),
    hop_id                text CHECK (hop_id ~ '^[0-9a-f]{16}$'),   -- parent span: a hop, or the root span for root-agent calls; no FK; NULL until an agent event
    agent                 text,
    agent_seen            boolean NOT NULL DEFAULT false,           -- step.started received
    tool                  text,
    operation             text,
    resource_ref          text CHECK (length(resource_ref) <= 128),
    idempotency_key_hash  text CHECK (idempotency_key_hash ~ '^[0-9a-f]{64}$'),
    required_scopes       text[] NOT NULL DEFAULT '{}',
    attempts              integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    outbound_credential   jsonb,                                    -- attempt 1, CredentialView + salt_epoch + reported_kind
    agent_attempts        jsonb NOT NULL DEFAULT '[]'::jsonb,       -- [{attempt, started_at, credential, result, http_status, duration_ms}]
    claim                 text CHECK (claim IN ('running','completed','failed','indeterminate')),
    outcome               text NOT NULL DEFAULT 'unknown'
                            CHECK (outcome IN ('succeeded','denied','failed','unknown')),
    effect                text NOT NULL DEFAULT 'none' CHECK (effect IN ('none','created','updated','deleted')),
    verdict               text NOT NULL DEFAULT 'indeterminate'
                            CHECK (verdict IN ('verified','contradicted','unverified','indeterminate')),
    duplicate_effect      boolean NOT NULL DEFAULT false,
    started_at            timestamptz,
    started_seq           bigint,
    started_instance      text,
    PRIMARY KEY (project_id, trace_id, step_id),
    FOREIGN KEY (project_id, trace_id) REFERENCES runs (project_id, trace_id) ON DELETE CASCADE
);
CREATE INDEX steps_hop_idx ON steps (project_id, trace_id, hop_id);

CREATE TABLE claims (
    project_id         uuid NOT NULL,
    event_id           uuid NOT NULL,
    trace_id           text NOT NULL,
    subject_type       text NOT NULL CHECK (subject_type IN ('run','hop','step')),
    subject_id         text NOT NULL,                  -- trace_id for run, hop_id, step_id
    agent              text NOT NULL,
    status             text NOT NULL CHECK (status IN ('running','completed','failed','indeterminate')),
    reason_code        text CHECK (reason_code ~ '^[a-z0-9_]{1,64}$'),
    claimed_effects    jsonb NOT NULL DEFAULT '[]'::jsonb,   -- [{tool, operation, resource_ref}]
    reported_at        timestamptz NOT NULL,
    emitter_instance   text NOT NULL,
    seq                bigint NOT NULL,
    PRIMARY KEY (project_id, event_id),
    FOREIGN KEY (project_id, trace_id) REFERENCES runs (project_id, trace_id) ON DELETE CASCADE
);
CREATE INDEX claims_subject_idx ON claims (project_id, trace_id, subject_type, subject_id);
```

`steps` rows with `tool IS NULL` (a stub created by `step.finished` alone) are excluded by the query layer. Claims are insert-only and live in their own table, apart from the tool's records ([ADR-0003](../decisions/0003-separate-claim-evidence-verification.md)); `steps.claim` and `hops.claim` are caches of the latest claim.

## 5. Verification, evidence and findings

`invocations` is the **verification** record (the tool's own decision and outcome, one row per attempt the tool saw); `evidence` is the effect of that invocation. They are written only from `tool.report` events accepted with a tool key.

```sql
CREATE TABLE invocations (
    project_id            uuid NOT NULL,
    tool                  text NOT NULL,
    invocation_id         text NOT NULL CHECK (invocation_id ~ '^[0-9a-f]{16}$'),
    event_id              uuid NOT NULL,
    trace_id              text CHECK (trace_id ~ '^[0-9a-f]{32}$'),       -- NULL: unlinked (context missing)
    step_id               text CHECK (step_id ~ '^[0-9a-f]{16}$'),
    attempt               integer NOT NULL CHECK (attempt BETWEEN 1 AND 100),
    operation             text NOT NULL,
    caller_agent          text,
    caller_chain          text[] NOT NULL DEFAULT '{}',
    context               text NOT NULL CHECK (context IN ('present','missing')),
    credential            jsonb NOT NULL,                                  -- as the tool saw it
    received_at           timestamptz NOT NULL,
    reported_at           timestamptz NOT NULL,                            -- occurred_at of the event
    decision_result       text NOT NULL CHECK (decision_result IN ('allowed','denied')),
    decision_reason_code  text CHECK (decision_reason_code ~ '^[a-z0-9_]{1,64}$'),
    required_scopes       text[] NOT NULL DEFAULT '{}',
    missing_scopes        text[] NOT NULL DEFAULT '{}',
    outcome               text NOT NULL CHECK (outcome IN ('succeeded','denied','failed')),
    idempotency_key_hash  text CHECK (idempotency_key_hash ~ '^[0-9a-f]{64}$'),
    idempotency_replayed  boolean NOT NULL DEFAULT false,
    duration_ms           integer NOT NULL CHECK (duration_ms >= 0),
    ingested_at           timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (project_id, tool, invocation_id),
    FOREIGN KEY (project_id) REFERENCES projects (project_id) ON DELETE CASCADE,
    FOREIGN KEY (project_id, trace_id, step_id) REFERENCES steps (project_id, trace_id, step_id) ON DELETE CASCADE,
    CHECK (trace_id IS NOT NULL OR context = 'missing')
);
CREATE UNIQUE INDEX invocations_event_key ON invocations (project_id, event_id);
CREATE INDEX invocations_step_idx   ON invocations (project_id, trace_id, step_id, attempt);
CREATE INDEX invocations_unlinked_idx ON invocations (project_id, ingested_at) WHERE trace_id IS NULL;

CREATE TABLE evidence (
    project_id       uuid NOT NULL,
    tool             text NOT NULL,
    invocation_id    text NOT NULL,
    effect_kind      text NOT NULL CHECK (effect_kind IN ('none','created','updated','deleted')),
    resource_ref     text CHECK (length(resource_ref) <= 128),
    version_before   bigint CHECK (version_before >= 0),
    version_after    bigint CHECK (version_after >= 0),
    digest_after     text CHECK (digest_after ~ '^sha256:[0-9a-f]{64}$'),
    PRIMARY KEY (project_id, tool, invocation_id),
    FOREIGN KEY (project_id, tool, invocation_id)
        REFERENCES invocations (project_id, tool, invocation_id) ON DELETE CASCADE
);

CREATE TABLE findings (
    finding_row_id      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id          uuid NOT NULL REFERENCES projects (project_id) ON DELETE CASCADE,
    scope               text NOT NULL CHECK (scope IN ('run','project')),
    trace_id            text,                              -- NULL for project-level (window) findings
    finding_id          text NOT NULL CHECK (finding_id ~ '^fnd_[0-9a-f]{12}$'),
    rule                text NOT NULL CHECK (rule IN ('F1','F2','F3','F4','F5')),
    code                text NOT NULL CHECK (code IN (
                          'authority_lost','credential_forwarded','credential_shared','excess_privilege',
                          'claim_contradicted','claim_unverified','duplicate_effect','outcome_unknown')),
    severity            text NOT NULL CHECK (severity IN ('high','medium','low')),
    subject_type        text NOT NULL CHECK (subject_type IN ('hop','step','agent','run')),
    subject_id          text NOT NULL,
    title               text NOT NULL,
    explanation         text NOT NULL,
    suggested_fix       text NOT NULL,
    scopes              text[] NOT NULL DEFAULT '{}',          -- F1 the lost scope, F3 the unused scopes
    agents              text[] NOT NULL DEFAULT '{}',          -- agents involved (F2 names both)
    evidence_event_ids  uuid[] NOT NULL CHECK (cardinality(evidence_event_ids) >= 1),  -- invariant 5
    ruleset_version     text NOT NULL,
    created_at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (project_id, trace_id) REFERENCES runs (project_id, trace_id) ON DELETE CASCADE,
    CHECK ((scope = 'run') = (trace_id IS NOT NULL))
);
CREATE UNIQUE INDEX findings_identity_key ON findings (project_id, coalesce(trace_id, ''), finding_id);
CREATE INDEX findings_code_idx ON findings (project_id, code, trace_id);
CREATE INDEX findings_run_idx  ON findings (project_id, trace_id, severity);
```

The 1:1 relation `INVOCATION ||--|| VERIFICATION` in the domain model is the `invocations` row itself; `evidence` hangs off it (`INVOCATION ||--o| EVIDENCE`, a row exists for every report because `effect` is always present, with `effect_kind = 'none'` for "record unchanged"). Findings are replaced per run (delete and insert in one transaction) and keep their `finding_id`; the unique index prevents duplicates.

## 6. Jobs and statistics

```sql
CREATE TABLE jobs (
    job_id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id    uuid NOT NULL REFERENCES projects (project_id) ON DELETE CASCADE,
    type          text NOT NULL CHECK (type IN (
                    'settle_run','recompute_run','aggregate_permissions','purge_retention','recompute_ruleset')),
    dedupe_key    text NOT NULL,                      -- e.g. trace_id, or the UTC day
    payload       jsonb NOT NULL DEFAULT '{}'::jsonb,
    status        text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','succeeded','dead')),
    run_after     timestamptz NOT NULL DEFAULT now(),
    attempts      integer NOT NULL DEFAULT 0,
    max_attempts  integer NOT NULL DEFAULT 5,
    locked_by     text,
    locked_at     timestamptz,
    last_error    text CHECK (length(last_error) <= 1000),
    created_at    timestamptz NOT NULL DEFAULT now(),
    finished_at   timestamptz
);
-- at most one queued job per (project, type, key): ingest upserts it to push run_after forward
CREATE UNIQUE INDEX jobs_queued_key ON jobs (project_id, type, dedupe_key) WHERE status = 'queued';
-- claim query: FOR UPDATE SKIP LOCKED over this index
CREATE INDEX jobs_claim_idx   ON jobs (run_after, job_id) WHERE status = 'queued';
CREATE INDEX jobs_lease_idx   ON jobs (locked_at) WHERE status = 'running';
CREATE INDEX jobs_finished_idx ON jobs (finished_at) WHERE status IN ('succeeded','dead');

CREATE TABLE emitter_stats (
    project_id        uuid NOT NULL REFERENCES projects (project_id) ON DELETE CASCADE,
    emitter_kind      text NOT NULL CHECK (emitter_kind IN ('agent','tool')),
    emitter_name      text NOT NULL,
    instance_id       text NOT NULL,
    bucket            timestamptz NOT NULL,            -- start of the UTC minute
    events_accepted   bigint NOT NULL DEFAULT 0 CHECK (events_accepted >= 0),
    dropped           bigint NOT NULL DEFAULT 0 CHECK (dropped >= 0),   -- from X-ChainSight-Dropped
    max_seq           bigint,
    PRIMARY KEY (project_id, emitter_name, instance_id, bucket)
);
CREATE INDEX emitter_stats_bucket_idx ON emitter_stats (project_id, bucket);

CREATE TABLE permission_usage_daily (
    project_id      uuid NOT NULL REFERENCES projects (project_id) ON DELETE CASCADE,
    agent           text NOT NULL,
    scope           text NOT NULL,
    day             date NOT NULL,                     -- UTC day of the run's started_at
    held_runs       integer NOT NULL DEFAULT 0 CHECK (held_runs >= 0),
    used_runs       integer NOT NULL DEFAULT 0 CHECK (used_runs >= 0),
    requested_runs  integer NOT NULL DEFAULT 0 CHECK (requested_runs >= 0),   -- Proposed: needed for requested_only
    PRIMARY KEY (project_id, agent, scope, day)
);
CREATE INDEX permission_usage_day_idx ON permission_usage_daily (project_id, day);

-- Proposed: per-agent daily figures the permissions report needs besides per-scope counts
CREATE TABLE agent_usage_daily (
    project_id             uuid NOT NULL REFERENCES projects (project_id) ON DELETE CASCADE,
    agent                  text NOT NULL,
    day                    date NOT NULL,
    runs_observed          integer NOT NULL DEFAULT 0 CHECK (runs_observed >= 0),
    credential_kind_calls  jsonb NOT NULL DEFAULT '{}'::jsonb,   -- {"own": n, "exchanged": n, "forwarded": n, "shared": n, "unknown": n}
    PRIMARY KEY (project_id, agent, day)
);
```

`jobs` carries `project_id` like every other table; nightly jobs are enqueued once per project. `permission_usage_daily` is the table named in [domain-model §2](../architecture/domain-model.md#2-entities) (`PermissionUsage`) with one extra column; `agent_usage_daily` is an extra table not named there (**Proposed**).

## 7. Sample queries

### 7.1 Attention-sorted runs page (keyset)

Parameters: `:p` project, `:limit` plus one, and the cursor `(:ca, :cs, :ct, :ci)` (attention rank, severity rank, started_at, trace_id of the last row of the previous page; omit the cursor predicate for page one). Optional filters shown as comments.

```sql
SELECT r.trace_id, r.label, r.entry_operation, r.principal_ref, r.principal_alias, r.root_agent,
       r.chain, r.tools, r.status, r.root_claim,
       r.steps_total, r.steps_verified, r.steps_contradicted, r.steps_unverified, r.steps_indeterminate,
       r.findings_high, r.findings_medium, r.findings_low,
       r.top_finding_code, r.top_severity, r.top_finding_title,
       r.started_at, r.ended_at, (r.state = 'settled') AS settled, r.orphan,
       r.attention_rank, r.severity_rank
FROM runs r
WHERE r.project_id = :p
  -- AND r.status = :status
  -- AND :agent = ANY (r.agents)
  -- AND EXISTS (SELECT 1 FROM findings f WHERE f.project_id = r.project_id AND f.trace_id = r.trace_id AND f.code = :finding)
  -- AND (r.trace_id LIKE :prefix || '%' OR r.label ILIKE '%' || :q || '%')
  AND (
        r.attention_rank > :ca
     OR (r.attention_rank = :ca AND r.severity_rank > :cs)
     OR (r.attention_rank = :ca AND r.severity_rank = :cs AND r.started_at < :ct)
     OR (r.attention_rank = :ca AND r.severity_rank = :cs AND r.started_at = :ct AND r.trace_id < :ci)
  )
ORDER BY r.attention_rank, r.severity_rank, r.started_at DESC, r.trace_id DESC
LIMIT :limit + 1;
```

Served by `runs_attention_idx`; the extra row decides `next_cursor`. Status counts for the tabs (filters other than `status`):

```sql
SELECT status, count(*) FROM runs WHERE project_id = :p /* other filters */ GROUP BY status;
```

### 7.2 Hop path for F1

The hops from the root down to the agent that called the tool for step `:s`, in causal order, with the first hop where scope `:r` was held and not delegated (exact-match form; the engine in Python additionally handles `prefix:*` wildcards):

```sql
WITH RECURSIVE path AS (
    SELECT h.hop_id, h.parent_span_id, h.from_agent, h.to_agent,
           h.held_scopes, h.delegated_scopes, 1 AS depth
    FROM steps s
    JOIN hops h ON h.project_id = s.project_id AND h.trace_id = s.trace_id AND h.hop_id = s.hop_id
    WHERE s.project_id = :p AND s.trace_id = :t AND s.step_id = :s
  UNION ALL
    SELECT h.hop_id, h.parent_span_id, h.from_agent, h.to_agent,
           h.held_scopes, h.delegated_scopes, p.depth + 1
    FROM path p
    JOIN hops h ON h.project_id = :p AND h.trace_id = :t AND h.hop_id = p.parent_span_id
)
SELECT hop_id, from_agent, to_agent, held_scopes, delegated_scopes,
       (:r = ANY (held_scopes) AND NOT (:r = ANY (delegated_scopes))) AS removed_here
FROM path
ORDER BY depth DESC;          -- root first; the first row with removed_here = true is the F1 subject
```

For S1, step `c8e41f0b6a7d2395` yields hop `b7ad6b7169203331` (billing-agent to orders-agent) as the first row with `removed_here`, scope `orders:write`. The recursion ends at the hop whose `parent_span_id` is the run's root span (no matching hop). Depth is bounded by `chain_max` (16).

### 7.3 Scope usage per agent for the permissions report

```sql
SELECT agent, scope,
       sum(held_runs)      AS held_runs,
       sum(used_runs)      AS used_runs,
       sum(requested_runs) AS requested_runs
FROM permission_usage_daily
WHERE project_id = :p
  AND day >  (current_date - :days)            -- :days = 7 or 30; the day range is in UTC
GROUP BY agent, scope
ORDER BY agent, scope;
```

The query layer then derives, per agent: `granted` (`held_runs > 0`), `used` (`used_runs > 0`), `requested_only` (`requested_runs > 0` and `used_runs = 0`), `unused` (`granted` minus `used`, `requested_only` and the project's `identity_scopes`), `suggested` (`used`, `requested_only` and `agents.declared_needs`), `sensitive_unused` (the `unused` scopes matching `sensitive_scope_patterns`). `runs_observed` and credential kind counts come from `agent_usage_daily` with the same day filter; `last_seen` from `agents.last_seen`. Today's row is kept current by the `aggregate_permissions` job each settle queues ([backend-design §11](backend-design.md#11-query-layer)); there is no separate live merge. The application filters by a UTC date it computes, not `current_date`. `current_date` assumes the database session time zone is UTC (the application sets it on every connection).

## 8. Physical ER diagram

Key columns only; types abbreviated. Composite keys are marked `PK` on each member.

```mermaid
erDiagram
    users ||--o{ sessions : "has"
    users ||--o{ memberships : "belongs to"
    projects ||--o{ memberships : "has"
    projects ||--o{ api_keys : "issues"
    projects ||--o{ raw_events : "stores"
    projects ||--o{ agents : "observes"
    projects ||--o{ tools : "observes"
    tools ||--o{ tool_operations : "declares"
    projects ||--o{ runs : "contains"
    runs ||--o{ hops : "delegations"
    runs ||--o{ steps : "tool operations"
    runs ||--o{ claims : "agent statements"
    runs ||--o{ findings : "explains"
    steps ||--o{ invocations : "attempts seen by tool"
    invocations ||--o| evidence : "what changed"
    projects ||--o{ jobs : "queues"
    projects ||--o{ emitter_stats : "gaps"
    projects ||--o{ permission_usage_daily : "held vs used"
    projects ||--o{ agent_usage_daily : "per agent day"
    api_keys ||--o{ raw_events : "authenticated"

    users {
        uuid user_id PK
        text email
        text password_hash
    }
    sessions {
        bytea session_id PK
        uuid user_id FK
        timestamptz expires_at
    }
    projects {
        uuid project_id PK
        text slug
        bytea fingerprint_salt
        int retention_days
        int settle_after_s
    }
    memberships {
        uuid project_id PK
        uuid user_id PK
        text role
    }
    api_keys {
        uuid key_id PK
        uuid project_id FK
        text role
        text bound_name
        bytea key_hash
    }
    raw_events {
        uuid project_id PK
        uuid event_id PK
        text type
        text trace_id
        jsonb payload
    }
    agents {
        uuid project_id PK
        text name PK
    }
    tools {
        uuid project_id PK
        text name PK
    }
    tool_operations {
        uuid project_id PK
        text tool PK
        text name PK
        text_arr required_scopes
        text effect
    }
    runs {
        uuid project_id PK
        text trace_id PK
        text status
        text state
        smallint attention_rank
    }
    hops {
        uuid project_id PK
        text trace_id PK
        text hop_id PK
        text parent_span_id
        text_arr delegated_scopes
    }
    steps {
        uuid project_id PK
        text trace_id PK
        text step_id PK
        text hop_id
        text verdict
    }
    claims {
        uuid project_id PK
        uuid event_id PK
        text trace_id FK
        text subject_type
        text status
    }
    invocations {
        uuid project_id PK
        text tool PK
        text invocation_id PK
        text trace_id FK
        text step_id FK
        text decision_result
        text outcome
    }
    evidence {
        uuid project_id PK
        text tool PK
        text invocation_id PK
        text effect_kind
        bigint version_after
    }
    findings {
        bigint finding_row_id PK
        uuid project_id FK
        text finding_id
        text rule
        text code
    }
    jobs {
        bigint job_id PK
        uuid project_id FK
        text type
        text status
        timestamptz run_after
    }
    emitter_stats {
        uuid project_id PK
        text emitter_name PK
        text instance_id PK
        timestamptz bucket PK
        bigint dropped
    }
    permission_usage_daily {
        uuid project_id PK
        text agent PK
        text scope PK
        date day PK
    }
    agent_usage_daily {
        uuid project_id PK
        text agent PK
        date day PK
    }
```

## 9. Retention and purge

Retention is per project (`projects.retention_days`, default 14, 1 to 365; [ADR-0013](../decisions/0013-metadata-only-privacy-model.md)). The `purge_retention` job runs once a day per project (the worker's hourly housekeeping queues it when the project has no job for today's UTC date in any status) and works in small transactions so it never blocks ingest: each run of the job deletes at most one batch per table in one transaction and re-queues itself at once while any batch came back full (`jobs/retention.py`).

| Data | Rule | Mechanism |
|---|---|---|
| Runs and everything below them (`hops`, `steps`, `claims`, `invocations`, `evidence`, run-scoped `findings`) | `state = 'settled'` and `last_ingest_at < now() − retention_days` | `DELETE FROM runs WHERE (project_id, trace_id) IN (… LIMIT 500)`, repeated; `ON DELETE CASCADE` removes children. Uses `runs_purge_idx` |
| `raw_events` | `received_at < now() − retention_days`, and the event's run no longer exists (events of a kept run stay with it: re-settling and exports read them) | Batched delete (`LIMIT 10000` per statement, `raw_events_received_idx`); later `DROP PARTITION` |
| Unlinked tool reports (`invocations.trace_id IS NULL`) | `ingested_at < now() − retention_days` | Batched delete; the corresponding `raw_events` go with the previous row |
| `emitter_stats` | `bucket < now() − retention_days` | Batched delete |
| `permission_usage_daily`, `agent_usage_daily` | `day < today − max(retention_days, 35)` (**Proposed**) | Delete. They hold per-agent per-scope counts only, no trace ids, so they can outlive runs to keep the 30-day report valid when retention is shorter |
| `sessions` | `expires_at < now()` | Delete |
| `jobs` | `status IN ('succeeded','dead') AND finished_at < now() − 7 days` | Delete |
| Project-level `findings` | Replaced nightly; removed with the project | n/a |

Run and unlinked-report deletes take `FOR UPDATE SKIP LOCKED` and repeat their predicate on the outer `DELETE`, so a run that a late event re-opens mid-purge is kept. One purge per project runs at a time (advisory lock). Known gap: after `retention_days` is lowered and raised again, `aggregate_permissions` may rebuild a day the earlier, shorter retention already purged runs from (**Open**). Open runs are never purged directly; settlement (at most 15 minutes after start) makes them eligible. Purged runs are gone: there is no tombstone, and `GET …/runs/{trace_id}` returns `404`. Lowering `retention_days` takes effect at the next nightly purge. Deleting a project cascades through every table.

### Partitioning path for `raw_events`

`raw_events` is the only table expected to grow beyond what one index tree handles comfortably. v1 uses a plain table. When it needs partitioning (assumption: well beyond demo scale, tens of millions of rows):

1. Create `raw_events_p` `PARTITION BY RANGE (event_ts)` with primary key `(project_id, event_id, event_ts)`. Uniqueness semantics are unchanged because `event_ts` is a pure function of `event_id` (§3).
2. Create monthly partitions (the worker's nightly job creates the next two); copy data per month during a maintenance window; swap names in one transaction.
3. Retention then drops whole partitions older than the longest project retention and falls back to row deletes for the partially expired oldest ones.
4. Indexes are created per partition (`raw_events_trace_idx`, `raw_events_received_idx`).

No application change is needed: the code writes `event_ts` from day one.

## 10. Alembic conventions

| Topic | Convention |
|---|---|
| Layout | `server/migrations/versions/`; file name `YYYYMMDD_HHMM_<slug>.py` (set `file_template` in `alembic.ini`) |
| Schema source | Revisions are hand-written SQL. The first revision is this document's DDL (§2 to §6) verbatim, and a test fails if the two differ, so change both together. The code uses explicit SQL, not ORM models, so there is no `MetaData` to autogenerate from. Constraint names are PostgreSQL's defaults, which are deterministic (`<table>_<column>_check`, `<table>_pkey`), so later revisions can drop them by name |
| Async | `migrations/env.py` runs migrations through `connection.run_sync(…)` on the asyncpg engine; the URL is `sqlalchemy.url` when set (tests) or `CHAINSIGHT_DATABASE_URL`. Statements are sent with `exec_driver_sql`: asyncpg accepts one statement per call, and SQLAlchemy's `text()` would read `:admin` in `'*:admin'` as a bind parameter |
| Autogenerate | Not used: there are no models to compare against (see Schema source). Generated columns, partial indexes, `text_pattern_ops`, GIN and BRIN indexes and `CHECK` constraints are all written as SQL |
| Enums | `CHECK` constraints only; changing a set is `DROP CONSTRAINT` plus `ADD CONSTRAINT … NOT VALID`, then `VALIDATE CONSTRAINT` |
| Backward compatibility | Expand then contract: add nullable columns or new tables in release N, write both in N+1, remove the old in N+2. The API and worker from the previous release must run against the new schema |
| Large changes | Index creation on big tables uses `CREATE INDEX CONCURRENTLY` (migration set to run outside a transaction) |
| Data migrations | Separate revision from schema revisions; idempotent; batched |
| Revisions | One revision per pull request that changes the schema; a single linear history (no branches); CI fails on multiple heads |
| Testing | CI runs `upgrade head` on an empty PostgreSQL 16, `downgrade base`, `upgrade head` again (`server/tests/test_schema.py`), plus the document comparison above |
| Startup | The API does not migrate on startup; `alembic upgrade head` runs as a separate step (Compose init service). `/readyz` fails if the revision is behind head |
| Seed | No seed data in migrations; the demo fixtures are loaded by the demo scripts through the ingest API |
