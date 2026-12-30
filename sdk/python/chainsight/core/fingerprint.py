"""Keyed fingerprints (context-propagation §6 and §8, ADR-0005).

The hot path keeps only ``sha256(secret)``; the raw credential or subject is never stored. The keyed value,
``HMAC-SHA256(project salt, sha256(secret))``, is computed when the event is sent, because the salt arrives
from ``GET /v1/sdk/config`` in the background. Events built before the salt is known therefore carry a
placeholder (``PendingFp``, ``PendingPrincipal``, ``SALT_EPOCH``) that ``resolve`` replaces at send time.
"""

import hashlib
import hmac
from dataclasses import dataclass, field
from typing import Any


def digest(secret: str | bytes) -> bytes:
    """The unkeyed SHA-256 of a credential or subject. Kept in memory only, never sent."""
    raw = secret.encode() if isinstance(secret, str) else secret
    return hashlib.sha256(raw).digest()


@dataclass(frozen=True)
class Salt:
    key: bytes = field(repr=False)
    epoch: int

    def fp(self, secret_digest: bytes) -> str:
        return "fp_" + hmac.new(self.key, secret_digest, hashlib.sha256).hexdigest()[:20]

    def key_hash(self, key_digest: bytes) -> str:
        return hmac.new(self.key, b"idempotency:" + key_digest, hashlib.sha256).hexdigest()

    def principal(self, subject_digest: bytes) -> str:
        return "u_" + hmac.new(self.key, subject_digest, hashlib.sha256).hexdigest()[:12]


@dataclass(frozen=True)
class PendingFp:
    digest: bytes

    def __repr__(self) -> str:  # never show even the unkeyed digest in logs
        return "PendingFp(...)"


@dataclass(frozen=True)
class PendingPrincipal:
    digest: bytes

    def __repr__(self) -> str:
        return "PendingPrincipal(...)"


@dataclass(frozen=True)
class PendingKeyHash:
    """An idempotency key, keyed like a fingerprint but full length (64 hex), as ingest-api §8 expects."""

    digest: bytes

    def __repr__(self) -> str:
        return "PendingKeyHash(...)"


class _SaltEpoch:
    def __repr__(self) -> str:
        return "SALT_EPOCH"


SALT_EPOCH: Any = _SaltEpoch()


def resolve(value: Any, salt: Salt) -> Any:
    """A copy of an event (or any part of one) with every placeholder replaced."""
    if isinstance(value, dict):
        return {k: resolve(v, salt) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [resolve(v, salt) for v in value]
    if isinstance(value, PendingFp):
        return salt.fp(value.digest)
    if isinstance(value, PendingKeyHash):
        return salt.key_hash(value.digest)
    if isinstance(value, PendingPrincipal):
        return salt.principal(value.digest)
    if value is SALT_EPOCH:
        return salt.epoch
    return value
