"""Ingest event schemas: the single source of the regexes and caps in ingest-api §3, §4 and §8.

Every model forbids unknown fields (ADR-0013): an unknown field rejects the event,
it is never silently dropped.
"""

import re
import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

SCHEMA_VERSION = 1
ACCEPTED_SCHEMA_VERSIONS = (1,)
MAX_EVENTS_PER_BATCH = 500
MAX_EVENT_BYTES = 16 * 1024
CHAIN_MAX = 16

AGENT_EVENT_TYPES = (
    "run.started",
    "hop.sent",
    "hop.received",
    "credential.exchanged",
    "step.started",
    "step.finished",
    "claim.reported",
)
TOOL_EVENT_TYPES = ("tool.report",)
EVENT_TYPES = AGENT_EVENT_TYPES + TOOL_EVENT_TYPES

# --- scalar types --------------------------------------------------------------------------

_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_RFC3339_UTC = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?Z$")


def _not_all_zeros(value: str) -> str:
    if set(value) == {"0"}:
        raise ValueError("must not be all zeros")
    return value


def _no_control(value: str) -> str:
    if _CONTROL.search(value):
        raise ValueError("must not contain control characters")
    return value


def _resource_ref(value: str) -> str:
    if _CONTROL.search(value) or re.search(r"\s{2,}", value) or not value.isprintable():
        raise ValueError("must be printable, without control characters or whitespace runs")
    return value


def _printable(value: str) -> str:
    if not value.isprintable():
        raise ValueError("must be printable")
    return value


def _utc_timestamp(value: object) -> object:
    # RFC 3339 in UTC with a literal Z; fractional seconds optional (ingest-api §8). Only
    # strings: a number is not a timestamp on this wire, even though pydantic could coerce it.
    if not isinstance(value, str) or not _RFC3339_UTC.match(value):
        raise ValueError("must be an RFC 3339 UTC timestamp ending in Z, e.g. 2026-12-06T09:14:03.218Z")
    # Parsed here so strict validation (which refuses strings for datetimes) sees a datetime.
    return datetime.fromisoformat(value[:-1] + "+00:00")


def _is_uuid7(value: uuid.UUID) -> uuid.UUID:
    if value.version != 7:
        raise ValueError("must be a UUIDv7")
    try:
        uuid7_time(value)  # its embedded time is stored as raw_events.event_ts
    except (ValueError, OverflowError, OSError):
        raise ValueError("UUIDv7 timestamp is out of range") from None
    return value


TraceId = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$"), AfterValidator(_not_all_zeros)]
SpanId = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{16}$"), AfterValidator(_not_all_zeros)]
Name = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9._-]{0,62}$")]
Chain = Annotated[list[Name], Field(max_length=CHAIN_MAX)]
Operation = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9._-]{0,95}$")]
Fingerprint = Annotated[str, StringConstraints(pattern=r"^fp_[0-9a-f]{20}$")]
Scope = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._:/*-]{1,128}$")]
Scopes = Annotated[list[Scope], Field(max_length=64)]
ReasonCode = Annotated[str, StringConstraints(pattern=r"^[a-z0-9_]{1,64}$")]
Sha256Hex = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
Digest = Annotated[str, StringConstraints(pattern=r"^sha256:[0-9a-f]{64}$")]
ResourceRef = Annotated[str, StringConstraints(min_length=1, max_length=128), AfterValidator(_resource_ref)]
A2aId = Annotated[str, StringConstraints(min_length=1, max_length=128), AfterValidator(_printable)]
Audience = Annotated[str, StringConstraints(min_length=1, max_length=128), AfterValidator(_printable)]
Timestamp = Annotated[datetime, BeforeValidator(_utc_timestamp)]
Attempt = Annotated[int, Field(ge=1, le=100)]
NonNegative = Annotated[int, Field(ge=0)]
EventId = Annotated[uuid.UUID, AfterValidator(_is_uuid7)]

ClaimStatus = Literal["running", "completed", "failed", "indeterminate"]
ContextPresence = Literal["present", "missing"]
CredentialKind = Literal["own", "exchanged", "forwarded", "shared", "unknown"]
EffectKind = Literal["none", "created", "updated", "deleted"]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# --- shared objects ------------------------------------------------------------------------


class Credential(Model):
    """CredentialView (context-propagation §6). Never the token itself."""

    fp: Fingerprint
    kind: CredentialKind
    scopes: Scopes
    scope_source: Literal["jwt", "declared", "unknown"]
    aud: Annotated[list[Audience], Field(max_length=16)]
    act_chain: Chain
    expires_at: Timestamp | None = None
    salt_epoch: Annotated[int, Field(ge=1)]


class Emitter(Model):
    kind: Literal["agent", "tool"]
    name: Name
    sdk: Annotated[str, StringConstraints(pattern=r"^[a-z0-9._-]{1,32}/[0-9A-Za-z.+-]{1,32}$")]
    instance_id: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._:-]{1,64}$")]


# --- data payloads -------------------------------------------------------------------------


class RunStartedData(Model):
    principal_ref: Annotated[str, StringConstraints(pattern=r"^u_[0-9a-f]{12}$")]
    principal_alias: (
        Annotated[str, StringConstraints(min_length=1, max_length=64), AfterValidator(_no_control)] | None
    ) = None
    entry_operation: Operation
    label: Annotated[str, StringConstraints(min_length=1, max_length=80), AfterValidator(_no_control)] | None = None
    inbound_credential: Credential


class HopSentA2a(Model):
    message_id: A2aId
    context_id: A2aId | None = None


class HopSentData(Model):
    to_agent: Name
    chain: Chain
    protocol: Literal["a2a", "http"]
    # Proposed: plain-HTTP hops have no A2A ids, so `a2a` may be null when protocol is "http".
    a2a: HopSentA2a | None = None
    held_scopes: Scopes
    requested_scopes: Scopes
    delegated_scopes: Scopes
    credential: Credential

    @model_validator(mode="after")
    def _a2a_ids(self) -> "HopSentData":
        if self.protocol == "a2a" and self.a2a is None:
            raise ValueError("a2a ids are required when protocol is a2a")
        return self


class HopReceivedA2a(Model):
    task_id: A2aId | None = None
    context_id: A2aId | None = None


class HopReceivedData(Model):
    from_agent: Name | None = None
    chain: Chain
    context: ContextPresence
    a2a: HopReceivedA2a | None = None
    inbound_credential: Credential

    @model_validator(mode="after")
    def _context(self) -> "HopReceivedData":
        if self.context == "present" and self.from_agent is None:
            raise ValueError("from_agent is required when context is present")
        if self.context == "missing" and self.from_agent is not None:
            raise ValueError("from_agent must be null when context is missing")
        return self


class CredentialExchangedData(Model):
    hop_id: SpanId | None = None
    method: Literal["rfc8693", "custom"]
    audience: Audience
    subject_fp: Fingerprint
    requested_scopes: Scopes
    granted_scopes: Scopes
    result_fp: Fingerprint


class StepStartedData(Model):
    tool: Name
    operation: Operation
    resource_ref: ResourceRef | None = None
    attempt: Attempt
    idempotency_key_hash: Sha256Hex | None = None
    credential: Credential


class StepFinishedData(Model):
    attempt: Attempt
    result: Literal["response", "timeout", "error"]
    http_status: Annotated[int, Field(ge=100, le=599)] | None = None
    duration_ms: NonNegative


class ClaimSubject(Model):
    type: Literal["run", "hop", "step"]
    id: str


class ClaimedEffect(Model):
    tool: Name
    operation: Operation
    resource_ref: ResourceRef | None = None


class ClaimReportedData(Model):
    subject: ClaimSubject
    status: ClaimStatus
    reason_code: ReasonCode | None = None
    claimed_effects: Annotated[list[ClaimedEffect], Field(max_length=64)]

    @model_validator(mode="after")
    def _subject_id(self) -> "ClaimReportedData":
        pattern = r"^[0-9a-f]{32}$" if self.subject.type == "run" else r"^[0-9a-f]{16}$"
        if not re.match(pattern, self.subject.id) or set(self.subject.id) == {"0"}:
            kind = "a trace_id" if self.subject.type == "run" else "a 16-hex span id"
            raise ValueError(f"subject.id must be {kind} for a {self.subject.type} claim")
        return self


class Caller(Model):
    agent: Name | None = None
    chain: Chain


class Decision(Model):
    result: Literal["allowed", "denied"]
    reason_code: ReasonCode | None = None
    required_scopes: Scopes
    missing_scopes: Scopes


class Effect(Model):
    kind: EffectKind
    resource_ref: ResourceRef | None = None
    version_before: NonNegative | None = None
    version_after: NonNegative | None = None
    digest_after: Digest | None = None


class Idempotency(Model):
    key_hash: Sha256Hex | None = None
    replayed: bool


class ToolReportData(Model):
    invocation_id: SpanId
    step_id: SpanId | None = None
    attempt: Attempt
    operation: Operation
    caller: Caller
    context: ContextPresence
    credential: Credential
    received_at: Timestamp
    decision: Decision
    outcome: Literal["succeeded", "denied", "failed"]
    effect: Effect
    idempotency: Idempotency
    duration_ms: NonNegative

    @model_validator(mode="after")
    def _context(self) -> "ToolReportData":
        if self.context == "missing" and (self.step_id is not None or self.caller.agent is not None):
            raise ValueError("step_id and caller.agent must be null when context is missing")
        if self.context == "present" and (self.step_id is None or self.caller.agent is None):
            raise ValueError("step_id and caller.agent are required when context is present")
        return self


# --- envelope ------------------------------------------------------------------------------


class _Envelope(Model):
    event_id: EventId
    schema_version: Literal[1]
    trace_id: TraceId | None
    span_id: SpanId
    parent_span_id: SpanId | None = None
    emitter: Emitter
    occurred_at: Timestamp
    seq: Annotated[int, Field(ge=1, le=2**53)]

    @model_validator(mode="after")
    def _trace_required(self) -> "_Envelope":
        # A null trace_id is legal only for a tool.report without context (ingest-api §3).
        if self.trace_id is None and not (isinstance(self, ToolReport) and self.data.context == "missing"):
            raise ValueError("trace_id is required")
        return self


class RunStarted(_Envelope):
    type: Literal["run.started"]
    data: RunStartedData


class HopSent(_Envelope):
    type: Literal["hop.sent"]
    data: HopSentData


class HopReceived(_Envelope):
    type: Literal["hop.received"]
    data: HopReceivedData


class CredentialExchanged(_Envelope):
    type: Literal["credential.exchanged"]
    data: CredentialExchangedData

    @model_validator(mode="after")
    def _span(self) -> "CredentialExchanged":
        if self.data.hop_id is not None and self.span_id != self.data.hop_id:
            raise ValueError("span_id must equal data.hop_id")
        return self


class StepStarted(_Envelope):
    type: Literal["step.started"]
    data: StepStartedData


class StepFinished(_Envelope):
    type: Literal["step.finished"]
    data: StepFinishedData


class ClaimReported(_Envelope):
    type: Literal["claim.reported"]
    data: ClaimReportedData

    @model_validator(mode="after")
    def _subject(self) -> "ClaimReported":
        subject = self.data.subject
        if subject.type == "run" and subject.id != self.trace_id:
            raise ValueError("a run claim's subject.id must equal trace_id")
        if subject.type != "run" and subject.id != self.span_id:
            raise ValueError("span_id must equal subject.id for hop and step claims")
        return self


class ToolReport(_Envelope):
    type: Literal["tool.report"]
    data: ToolReportData

    @model_validator(mode="after")
    def _ids(self) -> "ToolReport":
        if self.span_id != self.data.invocation_id:
            raise ValueError("span_id must equal data.invocation_id")
        if self.parent_span_id != self.data.step_id:
            raise ValueError("parent_span_id must equal data.step_id")
        if (self.trace_id is None) != (self.data.context == "missing"):
            raise ValueError("trace_id must be null exactly when context is missing")
        return self


Event = (
    RunStarted | HopSent | HopReceived | CredentialExchanged | StepStarted | StepFinished | ClaimReported | ToolReport
)

MODELS: dict[str, type[_Envelope]] = {
    "run.started": RunStarted,
    "hop.sent": HopSent,
    "hop.received": HopReceived,
    "credential.exchanged": CredentialExchanged,
    "step.started": StepStarted,
    "step.finished": StepFinished,
    "claim.reported": ClaimReported,
    "tool.report": ToolReport,
}


def uuid7_time(event_id: uuid.UUID) -> datetime:
    """The millisecond timestamp in a UUIDv7's first 48 bits (raw_events.event_ts)."""
    return datetime.fromtimestamp((event_id.int >> 80) / 1000, tz=UTC)
