"""Per-event validation for POST /v1/events (ingest-api §5, §8).

Each event is checked on its own; a failure becomes a `rejected` entry with a
machine prefix and never fails the batch. Checks run in this order so the most
useful reason wins: shape, type, schema version, key role, schema, emitter,
trace id, time range.
"""

import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal

from pydantic import ValidationError

from .schemas import (
    ACCEPTED_SCHEMA_VERSIONS,
    AGENT_EVENT_TYPES,
    MAX_EVENT_BYTES,
    MODELS,
    TOOL_EVENT_TYPES,
    Event,
)

Role = Literal["agent", "tool"]
ROLE_REASONS = frozenset({"forbidden_event_type", "emitter_mismatch"})
FUTURE_TOLERANCE = timedelta(hours=24)


@dataclass(frozen=True, slots=True)
class Rejection:
    index: int
    event_id: str | None
    reason: str

    @property
    def prefix(self) -> str:
        return self.reason.split(":", 1)[0]


@dataclass(frozen=True, slots=True)
class KeyScope:
    """What the authenticated key may send."""

    role: Role
    bound_name: str | None
    retention_days: int


def _event_id(raw: Any) -> str | None:
    value = raw.get("event_id") if isinstance(raw, dict) else None
    return value if isinstance(value, str) and len(value) <= 64 else None


def _describe(error: ValidationError) -> str:
    e = error.errors(include_url=False, include_input=False)[0]
    loc = ".".join(str(p) for p in e["loc"])
    if e["type"] == "extra_forbidden":
        return f"unknown field: {loc}"
    msg = e["msg"].removeprefix("Value error, ")
    return f"{loc}: {msg}" if loc else msg


def validate_event(raw: Any, index: int, key: KeyScope, now: datetime) -> Event | Rejection:
    eid = _event_id(raw)

    def reject(reason: str) -> Rejection:
        return Rejection(index, eid, reason)

    if not isinstance(raw, dict):
        return reject("schema_invalid: event must be an object")
    try:
        serialized = json.dumps(raw, separators=(",", ":"), ensure_ascii=False)
        size = len(serialized.encode())  # a lone surrogate (from a \ud800 escape) fails here
    except UnicodeEncodeError:
        return reject("schema_invalid: strings must be valid Unicode")
    except (RecursionError, ValueError, TypeError):
        return reject("schema_invalid: event cannot be serialized")
    if size > MAX_EVENT_BYTES:
        return reject(f"schema_invalid: event larger than {MAX_EVENT_BYTES} bytes")

    event_type = raw.get("type")
    if not isinstance(event_type, str) or event_type not in MODELS:
        return reject(f"unknown_type: {str(event_type)[:64]}")
    version = raw.get("schema_version")
    if isinstance(version, bool) or version not in ACCEPTED_SCHEMA_VERSIONS:
        return reject(f"unsupported_schema_version: {str(version)[:16]}")

    allowed = AGENT_EVENT_TYPES if key.role == "agent" else TOOL_EVENT_TYPES
    if event_type not in allowed:
        return reject(f"forbidden_event_type: {key.role} keys cannot send {event_type}")

    data = raw.get("data")
    missing_context_report = event_type == "tool.report" and isinstance(data, dict) and data.get("context") == "missing"
    if raw.get("trace_id") is None and "trace_id" in raw and not missing_context_report:
        return reject("trace_id_required: trace_id is null outside a tool.report without context")

    try:
        # Strict JSON mode: a wrong-typed field ("7" for an integer, a number for a timestamp)
        # is rejected rather than coerced (ingest-api §5 schema_invalid).
        event: Event = MODELS[event_type].model_validate_json(serialized, strict=True)  # type: ignore[assignment]
    except ValidationError as error:
        return reject(f"schema_invalid: {_describe(error)}")

    if event.emitter.kind != key.role:
        return reject(f"emitter_mismatch: emitter.kind {event.emitter.kind} does not match a {key.role} key")
    if key.role == "tool" and event.emitter.name != key.bound_name:
        return reject(f"emitter_mismatch: this key is bound to {key.bound_name}")

    if event.occurred_at > now + FUTURE_TOLERANCE:
        return reject("occurred_at_out_of_range: more than 24 hours in the future")
    if event.occurred_at < now - timedelta(days=key.retention_days):
        return reject(f"occurred_at_out_of_range: older than the project's {key.retention_days}-day retention")
    return event
