"""Identifiers and timestamps (sdk-design §6.2, ingest-api §8)."""

import secrets
import time
import uuid
from datetime import UTC, datetime


def trace_id() -> str:
    """32 lowercase hex, never all zeros."""
    while True:
        value = secrets.token_hex(16)
        if value.strip("0"):
            return value


def span_id() -> str:
    """16 lowercase hex, never all zeros: hop, step, invocation and root-span ids."""
    while True:
        value = secrets.token_hex(8)
        if value.strip("0"):
            return value


def event_id() -> str:
    """UUIDv7 (RFC 9562): 48-bit Unix milliseconds, version 7, variant 10, 74 random bits."""
    ms = time.time_ns() // 1_000_000
    rand = secrets.randbits(74)
    value = (ms << 80) | (0x7 << 76) | ((rand >> 62) << 64) | (0b10 << 62) | (rand & ((1 << 62) - 1))
    return str(uuid.UUID(int=value))


def timestamp(when: datetime | None = None) -> str:
    """RFC 3339 UTC with a literal Z and millisecond precision."""
    when = datetime.now(UTC) if when is None else when.astimezone(UTC)
    return when.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def is_trace_id(value: object) -> bool:
    return isinstance(value, str) and len(value) == 32 and _hex(value)


def is_span_id(value: object) -> bool:
    return isinstance(value, str) and len(value) == 16 and _hex(value)


def _hex(value: str) -> bool:
    return all(c in "0123456789abcdef" for c in value) and bool(value.strip("0"))
