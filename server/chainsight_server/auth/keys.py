"""Ingest API keys (backend-design §14, ADR-0006).

Format `csk_<role>_<32 base62>`. The database keeps SHA-256(full key) and a display
prefix (role prefix plus the first 8 secret characters). A fast hash is right here
because the secret is 190 random bits, not a password.
"""

import hashlib
import hmac
import re
import secrets
import string
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

Role = Literal["agent", "tool"]

_ALPHABET = string.digits + string.ascii_uppercase + string.ascii_lowercase  # base62
_SECRET_LEN = 32
_KEY_SHAPE = re.compile(r"^csk_(agent|tool)_([0-9A-Za-z]{32})$")
_NEGATIVE_TTL_S = 2.0
_LAST_USED_EVERY_S = 60.0
_CACHE_MAX = 10_000
# Database lookups for keys not in the cache, per process: random well-formed keys must not
# turn into an unbounded query stream before any rate limit applies.
_LOOKUPS_PER_S = 50.0


class LookupsExhausted(Exception):
    """Too many uncached key lookups right now; the caller answers 429."""

    def __init__(self, wait_s: float) -> None:
        self.wait_s = wait_s
        super().__init__(f"retry in {wait_s:.1f}s")


@dataclass(frozen=True, slots=True)
class NewKey:
    key_id: uuid.UUID
    key: str  # shown once, never stored
    prefix: str


@dataclass(frozen=True, slots=True)
class ResolvedKey:
    key_id: uuid.UUID
    project_id: uuid.UUID
    project_slug: str
    role: Role
    bound_name: str | None
    retention_days: int


def generate_key(role: Role) -> tuple[str, str, bytes]:
    """Return (full key, display prefix, SHA-256 hash)."""
    secret = "".join(secrets.choice(_ALPHABET) for _ in range(_SECRET_LEN))
    key = f"csk_{role}_{secret}"
    return key, f"csk_{role}_{secret[:8]}", hashlib.sha256(key.encode()).digest()


async def create_api_key(
    conn: AsyncConnection,
    project_id: uuid.UUID,
    role: Role,
    label: str,
    bound_name: str | None = None,
    created_by: uuid.UUID | None = None,
) -> NewKey:
    if (role == "tool") != (bound_name is not None):
        raise ValueError("tool keys need a bound_name; agent keys must not have one")
    key, prefix, key_hash = generate_key(role)
    key_id = await conn.scalar(
        text(
            "INSERT INTO api_keys (project_id, role, bound_name, label, prefix, key_hash, created_by) "
            "VALUES (:p, :role, :bound, :label, :prefix, :hash, :by) RETURNING key_id"
        ),
        {"p": project_id, "role": role, "bound": bound_name, "label": label, "prefix": prefix, "hash": key_hash,
         "by": created_by},
    )  # fmt: skip
    return NewKey(key_id=key_id, key=key, prefix=prefix)


class KeyResolver:
    """Bearer key to project and role, with a small per-process cache.

    Positive results are cached for `ttl_s` (revocation therefore takes effect within
    that time on every replica); unknown keys are cached for 2 s. The cache holds at most
    10,000 entries (least recently used dropped first), and lookups that miss it are limited
    to 50 a second per process.
    """

    def __init__(self, engine: AsyncEngine, ttl_s: float, clock=time.monotonic) -> None:
        self._engine = engine
        self._ttl = ttl_s
        self._clock = clock
        self._cache: OrderedDict[bytes, tuple[float, ResolvedKey | None]] = OrderedDict()
        self._last_used: dict[uuid.UUID, float] = {}
        self._lookup_tokens = _LOOKUPS_PER_S
        self._lookup_at = clock()

    async def resolve(self, presented: str) -> ResolvedKey | None:
        match = _KEY_SHAPE.match(presented)
        if not match:
            return None  # wrong shape: no query
        key_hash = hashlib.sha256(presented.encode()).digest()
        now = self._clock()
        cached = self._cache.get(key_hash)
        if cached and cached[0] > now:
            result = cached[1]
            self._cache.move_to_end(key_hash)
        else:
            self._spend_lookup(now)
            result = await self._lookup(f"csk_{match[1]}_{match[2][:8]}", key_hash)
            self._cache[key_hash] = (now + (self._ttl if result else _NEGATIVE_TTL_S), result)
            self._cache.move_to_end(key_hash)
            while len(self._cache) > _CACHE_MAX:
                self._cache.popitem(last=False)
        if result:
            await self._touch(result.key_id, now)
        return result

    def _spend_lookup(self, now: float) -> None:
        self._lookup_tokens = min(_LOOKUPS_PER_S, self._lookup_tokens + (now - self._lookup_at) * _LOOKUPS_PER_S)
        self._lookup_at = now
        if self._lookup_tokens < 1:
            raise LookupsExhausted((1 - self._lookup_tokens) / _LOOKUPS_PER_S)
        self._lookup_tokens -= 1

    async def _lookup(self, prefix: str, key_hash: bytes) -> ResolvedKey | None:
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                text(
                    "SELECT k.key_id, k.project_id, p.slug, k.role, k.bound_name, k.key_hash, k.revoked_at, "
                    "p.retention_days FROM api_keys k JOIN projects p USING (project_id) WHERE k.prefix = :prefix"
                ),
                {"prefix": prefix},
            )
            for row in rows:
                if hmac.compare_digest(bytes(row.key_hash), key_hash) and row.revoked_at is None:
                    return ResolvedKey(row.key_id, row.project_id, row.slug, row.role, row.bound_name,
                                       row.retention_days)  # fmt: skip
        return None

    async def _touch(self, key_id: uuid.UUID, now: float) -> None:
        # last_used_at at most once a minute per key and process.
        if now - self._last_used.get(key_id, -_LAST_USED_EVERY_S) < _LAST_USED_EVERY_S:
            return
        self._last_used[key_id] = now
        async with self._engine.begin() as conn:
            await conn.execute(
                text("UPDATE api_keys SET last_used_at = :t WHERE key_id = :k"), {"t": datetime.now(UTC), "k": key_id}
            )

    def forget(self) -> None:
        self._cache.clear()
