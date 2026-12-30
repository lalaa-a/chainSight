"""The ChainSight context and its wire forms (context-propagation §2 to §4).

``Context`` is immutable; entering a run, hop or step sets a new one in a ``ContextVar``, which follows
asyncio tasks. Plain threads need ``contextvars.copy_context().run(...)``. Reading context never raises:
anything malformed is treated as missing context (§5).
"""

import json
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from typing import Any
from urllib.parse import quote, unquote

from . import limits
from .credential import View
from .ids import is_span_id, is_trace_id

EXTENSION_URI = "https://github.com/lalaa-a/chainSight/ext/trace/v1"
ENVELOPE_VERSION = 1
ENVELOPE_MAX_BYTES = 2048


@dataclass(frozen=True)
class Context:
    trace_id: str
    span_id: str  # what the next event is a child of: the run's root span, a hop or a step
    chain: tuple[str, ...]  # agent names so far, this agent last
    principal_ref: str | None = None  # known only once the salt is; optional on the wire
    principal_alias: str | None = None
    hop_id: str | None = None  # the hop this agent is serving (None at the root)
    root_span_id: str | None = None
    step_id: str | None = None
    attempt: int = 1
    inbound: View | None = field(default=None, repr=False)  # the credential this agent received
    principal_digest: bytes | None = field(default=None, repr=False, compare=False)  # resolved once the salt is
    raw_inbound: str | None = field(default=None, repr=False, compare=False)  # in memory for the hop only

    def child(self, **changes: Any) -> "Context":
        return replace(self, **changes)


_current: ContextVar[Context | None] = ContextVar("chainsight_context", default=None)


def current() -> Context | None:
    return _current.get()


def set_current(ctx: Context | None):
    return _current.set(ctx)


def reset(token) -> None:
    _current.reset(token)


# --- A2A message metadata (§2, §3) ---------------------------------------------------------


def envelope(trace_id: str, hop_id: str, chain: list[str], principal_ref: str | None, alias: str | None) -> dict:
    env: dict[str, Any] = {"v": ENVELOPE_VERSION, "trace_id": trace_id, "hop_id": hop_id, "chain": chain}
    if principal_ref:
        env["principal_ref"] = principal_ref
    if alias:
        env["principal_alias"] = alias
    return env


@dataclass(frozen=True)
class Received:
    """Context read from an inbound call."""

    trace_id: str
    parent_span_id: str  # hop_id (A2A) or the caller's span (HTTP)
    chain: tuple[str, ...]
    principal_ref: str | None
    principal_alias: str | None
    attempt: int = 1


def parse_envelope(value: object) -> Received | None:
    if not isinstance(value, dict):
        return None
    try:
        if len(json.dumps(value, separators=(",", ":"))) > ENVELOPE_MAX_BYTES:
            return None
    except Exception:  # unserialisable or hostile (deep nesting): missing context
        return None
    version = value.get("v")
    # A protobuf Struct (A2A message metadata) turns 1 into 1.0; a bool or any other value is not version 1.
    if isinstance(version, bool) or not isinstance(version, int | float) or version != ENVELOPE_VERSION:
        return None
    trace, hop = value.get("trace_id"), value.get("hop_id")
    names = limits.chain(value.get("chain"))
    if not is_trace_id(trace) or not is_span_id(hop) or names is None:
        return None
    return Received(trace, hop, tuple(names), _principal(value.get("principal_ref")),
                    limits.text(value.get("principal_alias"), limits.ALIAS_MAX))  # fmt: skip


# --- W3C traceparent and baggage (§4) ------------------------------------------------------


def http_headers(trace_id: str, parent_span_id: str, chain: list[str], principal_ref: str | None,
                 alias: str | None, attempt: int | None = None) -> dict[str, str]:  # fmt: skip
    members = [f"cs.v={ENVELOPE_VERSION}", "cs.chain=" + ">".join(chain)]
    if principal_ref:
        members.append(f"cs.principal={principal_ref}")
    if alias:
        members.append("cs.alias=" + quote(alias, safe=""))
    if attempt is not None:
        members.append(f"cs.attempt={attempt}")
    return {"traceparent": f"00-{trace_id}-{parent_span_id}-01", "baggage": ",".join(members)}


def parse_http(headers: Any) -> Received | None:
    """Context from ``traceparent`` and ``baggage``; None unless both carry ChainSight context."""
    try:
        parent = _get(headers, "traceparent")
        baggage = _get(headers, "baggage")
        if not parent or not baggage:
            return None
        parts = parent.strip().split("-")
        # W3C: version 00 has exactly four fields; later versions may append more
        if (
            len(parts) < 4
            or (parts[0] == "00" and len(parts) != 4)
            or parts[0] == "ff"
            or not is_trace_id(parts[1])
            or not is_span_id(parts[2])
        ):
            return None
        members: dict[str, str] = {}
        for item in baggage.split(","):
            key, sep, val = item.partition("=")
            if sep and key.strip().startswith("cs."):
                members[key.strip()] = unquote(val.split(";")[0].strip())
        if members.get("cs.v") != str(ENVELOPE_VERSION):
            return None
        names = limits.chain(members.get("cs.chain", "").split(">"))
        if names is None:
            return None
        attempt = members.get("cs.attempt", "1")
        attempt_n = int(attempt) if attempt.isdigit() and 1 <= int(attempt) <= 100 else 1
        return Received(parts[1], parts[2], tuple(names), _principal(members.get("cs.principal")),
                        limits.text(members.get("cs.alias"), limits.ALIAS_MAX), attempt_n)  # fmt: skip
    except Exception:  # malformed headers are missing context, never an error
        return None


def _get(headers: Any, name: str) -> str | None:
    if headers is None:
        return None
    if hasattr(headers, "get_list"):  # httpx and Starlette headers keep repeated values apart
        values = headers.get_list(name)
        return ",".join(values) if values else None
    if hasattr(headers, "get"):
        value = headers.get(name) or headers.get(name.title())
        if isinstance(value, bytes):
            value = value.decode("latin-1")
        return value if isinstance(value, str) else None
    found = []
    for key, value in headers:  # ASGI: list of (bytes, bytes); repeated headers are joined
        k = key.decode("latin-1") if isinstance(key, bytes) else key
        if k.lower() == name:
            found.append(value.decode("latin-1") if isinstance(value, bytes) else value)
    return ",".join(found) if found else None


def _principal(value: object) -> str | None:
    if isinstance(value, str) and len(value) == 14 and value.startswith("u_"):
        tail = value[2:]
        if all(c in "0123456789abcdef" for c in tail):
            return value
    return None
