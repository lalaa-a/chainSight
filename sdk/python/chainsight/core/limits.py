"""Field rules mirrored from the server (ingest-api §8; server ``ingest/schemas.py``).

Required values that break a rule raise ``ValueError`` (the fail-open guard logs it and drops the call, or
re-raises in strict mode). Optional values are cleaned instead: dropped or clipped, so one bad label does not
lose the event.
"""

import re

NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,62}$")
OPERATION = re.compile(r"^[a-z0-9][a-z0-9._-]{0,95}$")
SCOPE = re.compile(r"^[A-Za-z0-9._:/*-]{1,128}$")
REASON_CODE = re.compile(r"^[a-z0-9_]{1,64}$")
EMAIL_LIKE = re.compile(r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}")
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_WHITESPACE_RUN = re.compile(r"\s{2,}")

CHAIN_MAX = 16
SCOPES_MAX = 64
AUD_MAX = 16
LABEL_MAX = 80
ALIAS_MAX = 64
TEXT_MAX = 128  # resource_ref, audience, A2A ids


def _shape(value: object) -> str:
    """Describe a rejected value without echoing it: it may be a credential passed by mistake."""
    return (
        f"got {type(value).__name__} of length {len(value)}"
        if isinstance(value, str)
        else f"got {type(value).__name__}"
    )


def name(value: str, what: str = "name") -> str:
    if not isinstance(value, str) or not NAME.fullmatch(value):
        raise ValueError(f"{what} must match {NAME.pattern} ({_shape(value)})")
    return value


def operation(value: str) -> str:
    if not isinstance(value, str) or not OPERATION.fullmatch(value):
        raise ValueError(f"operation must match {OPERATION.pattern} ({_shape(value)})")
    return value


def reason_code(value: str | None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not REASON_CODE.fullmatch(value):
        raise ValueError(f"reason_code must match {REASON_CODE.pattern} ({_shape(value)})")
    return value


def resource_ref(value: str | None) -> str | None:
    """An identifier such as ``orders/42``, never content. Invalid values become None."""
    if not isinstance(value, str) or not value or len(value) > TEXT_MAX:
        return None
    if _CONTROL.search(value) or _WHITESPACE_RUN.search(value) or not value.isprintable():
        return None
    return value


def text(value: str | None, cap: int) -> str | None:
    """Free text (label, alias): control characters removed, clipped to ``cap``, None when empty."""
    if not isinstance(value, str):
        return None
    value = value.encode("utf-8", "ignore").decode("utf-8")  # drops lone surrogates the server rejects
    value = "".join(c for c in _CONTROL.sub("", value) if c.isprintable() or c == " ").strip()[:cap]
    return value or None


def printable(value: object, cap: int = TEXT_MAX) -> str | None:
    if not isinstance(value, str) or not value or len(value) > cap or not value.isprintable():
        return None
    return value


def scopes(values: object) -> list[str]:
    """A set of valid scope strings, order kept, at most 64. Invalid entries are dropped."""
    if not isinstance(values, list | tuple | set | frozenset):
        return []
    out: list[str] = []
    for v in values:
        if isinstance(v, str) and SCOPE.fullmatch(v) and v not in out:
            out.append(v)
    return out[:SCOPES_MAX]


def names(values: object) -> list[str]:
    """Agent names that pass the rule, at most 16 (the last 16, so the nearest callers are kept)."""
    if not isinstance(values, list | tuple):
        return []
    return [v for v in values if isinstance(v, str) and NAME.fullmatch(v)][-CHAIN_MAX:]


def chain(values: object) -> list[str] | None:
    """A received chain: None if any entry is invalid, else the last 16 names."""
    if not isinstance(values, list | tuple) or not values or len(values) > 256:
        return None
    if not all(isinstance(v, str) and NAME.fullmatch(v) for v in values):
        return None
    return list(values)[-CHAIN_MAX:]


def audiences(values: object) -> list[str]:
    if not isinstance(values, list | tuple):
        return []
    return [v for v in (printable(x) for x in values) if v][:AUD_MAX]
