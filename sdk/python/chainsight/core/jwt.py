"""Unverified JWT payload decoding (context-propagation §6).

ChainSight observes, it does not authorize, so the signature is not checked. Only ``scope``/``scp``, ``aud``,
``act`` and ``exp`` are kept; ``sub`` is returned separately for ``principal_ref`` at the root and is never
stored in an event.
"""

import base64
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any


@dataclass(frozen=True)
class Claims:
    scopes: tuple[str, ...] | None = None  # None: the token names no scopes
    aud: tuple[str, ...] = ()
    act_chain: tuple[str, ...] = ()  # earliest actor first
    expires_at: datetime | None = None
    sub: str | None = field(default=None, repr=False)


def decode(token: str) -> Claims | None:
    """The claims of a JWT, or None when the value is not a JWT (an opaque credential)."""
    if token.lower().startswith("bearer "):
        token = token[7:]
    if len(token) > 16 * 1024:  # far beyond any real token; not worth decoding
        return None
    parts = token.split(".")
    if len(parts) != 3 or not parts[1]:
        return None
    try:
        padded = parts[1] + "=" * (-len(parts[1]) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded))
    except Exception:  # malformed or hostile (deep nesting): treat as opaque
        return None
    if not isinstance(payload, dict):
        return None
    return Claims(
        scopes=_scopes(payload),
        aud=_strings(payload.get("aud")),
        act_chain=_act_chain(payload.get("act")),
        expires_at=_expiry(payload.get("exp")),
        sub=payload["sub"] if isinstance(payload.get("sub"), str) else None,
    )


def _scopes(payload: dict[str, Any]) -> tuple[str, ...] | None:
    for claim in ("scope", "scp"):  # OAuth uses a space-separated `scope`; Entra ID and others an `scp` list
        value = payload.get(claim)
        if isinstance(value, str):
            return tuple(s for s in value.split() if s)
        if isinstance(value, list):
            return tuple(s for s in value if isinstance(s, str) and s)
    return None


def _strings(value: Any) -> tuple[str, ...]:
    if isinstance(value, str):
        return (value,)
    if isinstance(value, list):
        return tuple(v for v in value if isinstance(v, str))
    return ()


def _act_chain(act: Any) -> tuple[str, ...]:
    """RFC 8693 §4.1: the outer `act` is the current actor, nested ones are earlier actors."""
    actors: list[str] = []
    while isinstance(act, dict) and len(actors) < 32:
        if isinstance(act.get("sub"), str):
            actors.append(act["sub"])
        act = act.get("act")
    return tuple(reversed(actors))


def _expiry(exp: Any) -> datetime | None:
    if isinstance(exp, bool) or not isinstance(exp, int | float):
        return None
    try:
        return datetime.fromtimestamp(exp, tz=UTC)
    except (OverflowError, OSError, ValueError):
        return None
