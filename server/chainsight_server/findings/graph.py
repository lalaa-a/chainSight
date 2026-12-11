"""The run graph the rules read (findings-rules §4). Plain frozen dataclasses: no I/O.

The settler builds it from stored rows; the oracle tests build it by hand.
"""

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class Credential:
    fp: str
    kind: str
    scopes: tuple[str, ...] = ()
    aud: tuple[str, ...] = ()
    scope_source: str = "jwt"  # "unknown": an opaque credential, its scopes are not known


@dataclass(frozen=True, slots=True)
class Exchange:
    requested_scopes: tuple[str, ...]
    granted_scopes: tuple[str, ...]
    audience: str


@dataclass(frozen=True, slots=True)
class Hop:
    hop_id: str
    parent_span_id: str | None
    from_agent: str
    to_agent: str | None
    held_scopes: tuple[str, ...] | None
    requested_scopes: tuple[str, ...] | None
    delegated_scopes: tuple[str, ...] | None
    outbound: Credential | None
    inbound: Credential | None
    context: str = "present"
    exchange: Exchange | None = None
    sent_at: str | None = None  # ISO 8601, for causal order ties
    event_ids: tuple[str, ...] = ()  # hop.sent, hop.received, credential.exchanged


@dataclass(frozen=True, slots=True)
class Invocation:
    tool: str
    invocation_id: str
    attempt: int
    operation: str
    outcome: str  # succeeded | denied | failed
    required_scopes: tuple[str, ...]
    missing_scopes: tuple[str, ...]
    effect_kind: str
    resource_ref: str | None
    version_before: int | None
    version_after: int | None
    replayed: bool
    reason_code: str | None
    event_id: str


@dataclass(frozen=True, slots=True)
class Claim:
    event_id: str
    subject_type: str  # run | hop | step
    subject_id: str
    agent: str
    status: str
    reason_code: str | None
    claimed_effects: tuple[tuple[str, str, str | None], ...]  # (tool, operation, resource_ref)
    reported_at: str


@dataclass(frozen=True, slots=True)
class Step:
    step_id: str
    hop_id: str | None  # parent span: a hop, or the root span
    agent: str
    tool: str
    operation: str
    resource_ref: str | None
    required_scopes: tuple[str, ...]  # R(s): the tool's report, else the manifest
    credential: Credential | None  # what the agent sent (attempt 1)
    outcome: str
    verdict: str
    attempts: int
    claim: Claim | None  # the latest claim about this step
    invocations: tuple[Invocation, ...] = ()
    timed_out: bool = False  # an agent attempt ended in `timeout`
    started_at: str | None = None  # ISO 8601, for causal order
    event_ids: tuple[str, ...] = ()  # step.started and step.finished


@dataclass(frozen=True, slots=True)
class ProjectRules:
    identity_scopes: tuple[str, ...] = ("openid", "profile", "email", "offline_access")
    sensitive_scopes: tuple[str, ...] = ("hr:*", "customers:*", "payments:*", "*:admin", "admin:*", "*:delete")
    declared_needs: dict[str, tuple[str, ...]] = field(default_factory=dict)  # agent -> scopes


@dataclass(frozen=True, slots=True)
class RunGraph:
    trace_id: str
    root_agent: str | None
    root_span_id: str | None
    root_credential: Credential | None
    hops: tuple[Hop, ...]
    steps: tuple[Step, ...]
    claims: tuple[Claim, ...]  # the latest claim per subject
    root_event_ids: tuple[str, ...] = ()  # run.started
    telemetry_gap: bool = False  # an emitter reported dropped events
