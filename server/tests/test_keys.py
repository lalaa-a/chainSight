"""Key resolver cache behaviour, with a fake clock."""

import pytest
from sqlalchemy import text

from chainsight_server.auth import keys
from chainsight_server.auth.keys import KeyResolver, LookupsExhausted, create_api_key, generate_key
from chainsight_server.db.projects import create_project


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_generated_key_shape() -> None:
    key, prefix, key_hash = generate_key("tool")
    assert key.startswith("csk_tool_") and len(key) == len("csk_tool_") + 32
    assert prefix == key[: len("csk_tool_") + 8]
    assert len(key_hash) == 32


async def test_revocation_takes_effect_after_the_cache_ttl(db) -> None:
    async with db.begin() as conn:
        pid = await create_project(conn, "cache-proj", "Cache")
        new = await create_api_key(conn, pid, "agent", "a")
    clock = Clock()
    resolver = KeyResolver(db, ttl_s=10, clock=clock)
    assert await resolver.resolve(new.key) is not None
    async with db.begin() as conn:
        await conn.execute(text("UPDATE api_keys SET revoked_at = now()"))
    clock.now += 9
    assert await resolver.resolve(new.key) is not None  # still cached
    clock.now += 2
    assert await resolver.resolve(new.key) is None


async def test_uncached_lookups_are_limited(db, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(keys, "_LOOKUPS_PER_S", 3.0)
    clock = Clock()
    resolver = KeyResolver(db, ttl_s=10, clock=clock)
    for _ in range(3):
        assert await resolver.resolve(generate_key("agent")[0]) is None
    with pytest.raises(LookupsExhausted):
        await resolver.resolve(generate_key("agent")[0])
    clock.now += 1
    assert await resolver.resolve(generate_key("agent")[0]) is None


async def test_cache_size_is_bounded(db, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(keys, "_CACHE_MAX", 5)
    resolver = KeyResolver(db, ttl_s=10, clock=Clock())
    for _ in range(12):
        await resolver.resolve(generate_key("agent")[0])
    assert len(resolver._cache) == 5
