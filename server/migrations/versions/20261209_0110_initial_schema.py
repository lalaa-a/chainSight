"""Initial schema: every table in docs/backend/database-schema.md sections 2-6.

The DDL below is copied verbatim from the schema document's SQL blocks, which
stay the source of truth; change both together.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-09
"""

import re
from collections.abc import Sequence

from alembic import op

revision: str = "0001_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = r"""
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
"""

# Reverse creation order, so foreign keys never block a drop.
TABLES = (
    "agent_usage_daily",
    "permission_usage_daily",
    "emitter_stats",
    "jobs",
    "findings",
    "evidence",
    "invocations",
    "claims",
    "steps",
    "hops",
    "runs",
    "tool_operations",
    "tools",
    "agents",
    "raw_events",
    "api_keys",
    "memberships",
    "projects",
    "sessions",
    "users",
)


# asyncpg runs one statement per call: split on a semicolon that ends a line
# (optionally followed by a trailing comment). No statement contains one inside.
STATEMENTS = [s.strip() for s in re.split(r";[ \t]*(?:--[^\n]*)?\n", SCHEMA) if s.strip()]


def upgrade() -> None:
    # exec_driver_sql: no bind-parameter parsing, so ':admin' in a default stays literal.
    bind = op.get_bind()
    for statement in STATEMENTS:
        bind.exec_driver_sql(statement)


def downgrade() -> None:
    for table in TABLES:
        op.get_bind().exec_driver_sql(f"DROP TABLE {table}")
