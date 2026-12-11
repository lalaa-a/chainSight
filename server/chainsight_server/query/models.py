"""Response models with the names and shapes of web/src/lib/api/types.ts (backend-design §11, ADR-0011)."""

from typing import Literal

from pydantic import BaseModel, Field

RunStatus = Literal["running", "failed", "unverified", "flagged", "verified"]
ClaimStatus = Literal["running", "completed", "failed", "indeterminate"]
Decision = Literal["allowed", "denied"]
ToolOutcome = Literal["succeeded", "denied", "failed"]
StepOutcome = Literal["succeeded", "denied", "failed", "unknown"]
EffectKind = Literal["none", "created", "updated", "deleted"]
Verdict = Literal["verified", "contradicted", "unverified", "indeterminate"]
CredentialKind = Literal["own", "exchanged", "forwarded", "shared", "unknown"]
ContextPresence = Literal["present", "missing"]
Severity = Literal["high", "medium", "low"]
RuleId = Literal["F1", "F2", "F3", "F4", "F5"]
FindingCode = Literal["authority_lost", "credential_forwarded", "credential_shared", "excess_privilege",
                      "claim_contradicted", "claim_unverified", "duplicate_effect", "outcome_unknown"]  # fmt: skip


class Principal(BaseModel):
    ref: str
    alias: str | None


class CredentialView(BaseModel):
    fp: str
    kind: CredentialKind
    scopes: list[str]
    scope_source: Literal["jwt", "declared", "unknown"]
    aud: list[str]
    act_chain: list[str]
    expires_at: str | None
    salt_epoch: int


class ClaimedEffect(BaseModel):
    tool: str
    operation: str
    resource_ref: str | None


class StepCounts(BaseModel):
    total: int
    verified: int
    contradicted: int
    unverified: int
    indeterminate: int


class FindingCounts(BaseModel):
    high: int
    medium: int
    low: int


class TopFinding(BaseModel):
    code: FindingCode
    severity: Severity
    title: str


class FlaggedHop(BaseModel):
    from_agent: str
    to_agent: str
    reason: Literal["authority_lost", "credential_forwarded", "chain_broken"]


class RunSummary(BaseModel):
    trace_id: str
    label: str | None
    entry_operation: str | None
    principal: Principal | None
    root_agent: str
    chain: list[str]
    tools: list[str]
    status: RunStatus
    root_claim: ClaimStatus | None
    steps: StepCounts
    findings: FindingCounts
    top_finding: TopFinding | None
    flagged_hop: FlaggedHop | None
    started_at: str
    ended_at: str | None
    duration_ms: int | None
    settled: bool
    orphan: bool


# Runs per status, every status present. A model rather than dict[RunStatus, int]: openapi-typescript drops the
# dict's key enum, so only fields keep the key set in the generated types (tests/test_contract.py ties them).
class StatusCounts(BaseModel):
    running: int
    failed: int
    unverified: int
    flagged: int
    verified: int

    @classmethod
    def zero(cls) -> "StatusCounts":
        return cls(running=0, failed=0, unverified=0, flagged=0, verified=0)


class RunListItem(RunSummary):
    finding_items: list[TopFinding]


class RunsPage(BaseModel):
    items: list[RunListItem]
    counts: StatusCounts
    next_cursor: str | None


class ChainNode(BaseModel):
    id: str
    kind: Literal["principal", "agent", "tool"]
    name: str
    claim: ClaimStatus | None
    claim_verdict: Verdict | None
    credential_kinds: list[CredentialKind]


class HopSummary(BaseModel):
    hop_id: str
    parent_span_id: str | None
    from_agent: str
    to_agent: str
    chain: list[str]
    sent_at: str
    received_at: str | None
    held_scopes: list[str]
    requested_scopes: list[str]
    delegated_scopes: list[str]
    removed_scopes: list[str]
    added_scopes: list[str]
    credential: CredentialView
    context: ContextPresence
    authority_changed: bool
    claim: ClaimStatus | None
    claim_verdict: Verdict | None
    finding_ids: list[str]


class StepSummary(BaseModel):
    step_id: str
    hop_id: str | None
    agent: str
    tool: str
    operation: str
    resource_ref: str | None
    required_scopes: list[str]
    attempts: int
    claim: ClaimStatus | None
    outcome: StepOutcome
    effect: EffectKind
    version_before: int | None
    version_after: int | None
    verdict: Verdict
    duplicate_effect: bool
    started_at: str
    finding_ids: list[str]


class Claim(BaseModel):
    subject: Literal["run", "hop", "step"]
    subject_id: str
    agent: str
    status: ClaimStatus
    reason_code: str | None
    claimed_effects: list[ClaimedEffect]
    reported_at: str
    event_id: str


class FindingSubject(BaseModel):
    type: Literal["hop", "step", "agent", "run"]
    id: str


class Finding(BaseModel):
    finding_id: str
    rule: RuleId
    code: FindingCode
    severity: Severity
    subject: FindingSubject
    scopes: list[str]
    agents: list[str]
    title: str
    explanation: str
    suggested_fix: str
    evidence_event_ids: list[str]
    ruleset_version: str


class TelemetryGap(BaseModel):
    emitter: str
    dropped: int


class RunDetailRun(RunSummary):
    ruleset_version: str
    telemetry_gaps: list[TelemetryGap]


class RunDetail(BaseModel):
    run: RunDetailRun
    summary: str
    nodes: list[ChainNode]
    hops: list[HopSummary]
    steps: list[StepSummary]
    findings: list[Finding]
    claims: list[Claim]


class Exchange(BaseModel):
    method: Literal["rfc8693", "custom"]
    requested_scopes: list[str]
    granted_scopes: list[str]
    subject_fp: str
    result_fp: str
    at: str


class A2a(BaseModel):
    task_id: str | None
    context_id: str | None
    message_id: str | None


class Downstream(BaseModel):
    step_id: str
    tool: str
    operation: str
    required_scopes: list[str]
    decision: Decision | None
    missing_scopes: list[str]


class HopDetail(HopSummary):
    inbound_credential: CredentialView | None
    exchange: Exchange | None
    a2a: A2a
    downstream: list[Downstream]
    claimed_effects: list[ClaimedEffect]


class InvocationDecision(BaseModel):
    result: Decision
    reason_code: str | None
    required_scopes: list[str]
    missing_scopes: list[str]


class InvocationEffect(BaseModel):
    kind: EffectKind
    resource_ref: str | None
    version_before: int | None
    version_after: int | None
    digest_after: str | None


class Idempotency(BaseModel):
    key_hash: str | None
    replayed: bool


class Invocation(BaseModel):
    invocation_id: str
    attempt: int
    received_at: str
    context: ContextPresence
    credential: CredentialView
    decision: InvocationDecision
    outcome: ToolOutcome
    effect: InvocationEffect
    idempotency: Idempotency
    event_id: str


class AgentAttempt(BaseModel):
    attempt: int
    started_at: str
    credential: CredentialView
    result: Literal["response", "timeout", "error"]


class StepDetail(StepSummary):
    claims: list[Claim]
    agent_attempts: list[AgentAttempt]
    invocations: list[Invocation]
    explanation: str


class ProjectSummary(BaseModel):
    slug: str
    name: str
    created_at: str
    runs_7d: int
    status_counts: StatusCounts


class AgentFinding(BaseModel):
    finding_id: str
    trace_id: str
    code: FindingCode
    severity: Severity
    title: str


class AgentPermissions(BaseModel):
    agent: str
    granted: list[str]
    used: list[str]
    requested_only: list[str]
    unused: list[str]
    suggested: list[str]
    sensitive_unused: list[str]
    credential_kinds: dict[CredentialKind, int]
    runs_observed: int
    confidence: Literal["low", "ok"]
    last_seen: str
    findings: list[AgentFinding]


class PermissionsWindow(BaseModel):
    label: Literal["7d", "30d"]
    to: str
    # `from` is a Python keyword: the field is named from_ and serialized as "from"
    from_: str = Field(serialization_alias="from")


class PermissionsReport(BaseModel):
    window: PermissionsWindow
    scopes: list[str]
    agents: list[AgentPermissions]
    generated_at: str
    ruleset_version: str


class ProjectSettings(BaseModel):
    ruleset_version: str
    retention_days: int
    settle_after_s: int
    sensitive_scope_patterns: list[str]
    identity_scopes: list[str]


class ApiKey(BaseModel):
    key_id: str
    role: Literal["agent", "tool"]
    bound_name: str | None
    label: str
    prefix: str
    created_at: str
    last_used_at: str | None
    revoked_at: str | None


class CreatedApiKey(ApiKey):
    secret: str


class AgentSeen(BaseModel):
    name: str
    last_seen: str
    events_24h: int


class ToolSeen(BaseModel):
    name: str
    last_seen: str
    operations: list[str]


class SetupStatus(BaseModel):
    project: ProjectSummary
    keys: list[ApiKey]
    ingest_url: str
    first_event_at: str | None
    agents_seen: list[AgentSeen]
    tools_seen: list[ToolSeen]
    context_missing_calls: int
    unlinked_tool_reports: int
