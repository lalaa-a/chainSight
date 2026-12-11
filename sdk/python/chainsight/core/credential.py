"""Describing and classifying credentials (context-propagation §6 and §7).

A credential is seen once on the hot path: its SHA-256 and the few JWT claims ChainSight keeps are cached by
that digest, and the value itself is dropped. ``Credential`` is the handle ``cs.credential(...)`` returns: it
is the string (so it can be put in a header), but its ``repr`` never shows the value.
"""

import secrets
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, Literal

from . import jwt, limits
from .fingerprint import SALT_EPOCH, PendingFp, PendingPrincipal, digest
from .ids import timestamp

Kind = Literal["own", "exchanged", "forwarded", "shared", "unknown"]
_CACHE_MAX = 1024


class Credential(str):
    """A credential string the developer registered, with its kind and (for opaque values) its scopes."""

    __slots__ = ()

    def __repr__(self) -> str:
        return "Credential(<redacted>)"

    __str__ = str.__str__

    @property
    def value(self) -> str:
        """The plain string, for an Authorization header."""
        return str.__str__(self)


@dataclass(frozen=True)
class View:
    """What ChainSight keeps about one credential. ``digest`` never leaves the process."""

    digest: bytes = field(repr=False)
    scopes: tuple[str, ...]
    scope_source: Literal["jwt", "declared", "unknown"]
    aud: tuple[str, ...]
    act_chain: tuple[str, ...]
    expires_at: str | None
    subject_digest: bytes | None = field(repr=False)  # the JWT `sub`, for principal_ref at the root only

    def event(self, kind: Kind) -> dict[str, Any]:
        """The wire object, with a fingerprint placeholder resolved when the batch is sent."""
        return {
            "fp": PendingFp(self.digest),
            "kind": kind,
            "scopes": list(self.scopes),
            "scope_source": self.scope_source,
            "aud": list(self.aud),
            "act_chain": list(self.act_chain),
            "expires_at": self.expires_at,
            "salt_epoch": SALT_EPOCH,
        }

    def principal(self) -> PendingPrincipal | None:
        return PendingPrincipal(self.subject_digest) if self.subject_digest else None


def absent() -> View:
    """Stands in when no credential was given: a random fingerprint that matches nothing, kind unknown."""
    return View(secrets.token_bytes(32), (), "unknown", (), (), None, None)


class Registry:
    """Credentials registered with ``cs.credential`` or produced by an exchange, and the view cache."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._declared: OrderedDict[bytes, tuple[Kind, tuple[str, ...] | None]] = OrderedDict()
        self._exchanged: OrderedDict[bytes, None] = OrderedDict()
        self._views: OrderedDict[bytes, View] = OrderedDict()

    def register(self, value: str, kind: Kind, scopes: list[str] | None) -> Credential:
        d = digest(value)
        declared = tuple(limits.scopes(scopes)) if scopes is not None else None
        with self._lock:
            _put(self._declared, d, (kind, declared))
            self._views.pop(d, None)
        return Credential(value)

    def mark_exchanged(self, value: str) -> None:
        with self._lock:
            _put(self._exchanged, digest(value), None)

    def view(self, value: str) -> View:
        d = digest(value)
        with self._lock:
            cached = self._views.get(d)
            if cached is not None:
                self._views.move_to_end(d)
                return cached
            declared = self._declared.get(d)
        claims = jwt.decode(value)
        scopes: tuple[str, ...] = ()
        source: Literal["jwt", "declared", "unknown"] = "unknown"
        if claims is not None and claims.scopes is not None:
            scopes, source = tuple(limits.scopes(claims.scopes)), "jwt"
        elif declared is not None and declared[1] is not None:
            scopes, source = declared[1], "declared"
        view = View(
            digest=d,
            scopes=scopes,
            scope_source=source,
            aud=tuple(limits.audiences(list(claims.aud))) if claims else (),
            act_chain=tuple(limits.names(list(claims.act_chain))) if claims else (),
            expires_at=timestamp(claims.expires_at) if claims and claims.expires_at else None,
            subject_digest=digest(claims.sub) if claims and claims.sub else None,
        )
        with self._lock:
            _put(self._views, d, view)
        return view

    def classify(self, outbound: View, *, inbound: View | None, receiver: str) -> Kind:
        """context-propagation §7. ``shared`` is derived on the server only."""
        if inbound is not None and outbound.digest == inbound.digest and receiver not in outbound.aud:
            return "forwarded"
        with self._lock:
            exchanged = outbound.digest in self._exchanged
            declared = self._declared.get(outbound.digest)
        if exchanged or outbound.act_chain:
            return "exchanged"
        if declared is not None:
            return declared[0]
        return "unknown"

    def declared_kind(self, view: View) -> Kind | None:
        with self._lock:
            declared = self._declared.get(view.digest)
        return declared[0] if declared else None


def _put(cache: OrderedDict, key: bytes, value: Any) -> None:
    cache[key] = value
    cache.move_to_end(key)
    while len(cache) > _CACHE_MAX:
        cache.popitem(last=False)
