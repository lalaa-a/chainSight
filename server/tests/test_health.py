import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from chainsight_server.db.migrations import head_revision


async def test_healthz_needs_no_database(client: httpx.AsyncClient) -> None:
    r = await client.get("/healthz")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


async def test_readyz_reports_head_revision(client: httpx.AsyncClient) -> None:
    r = await client.get("/readyz")
    assert r.status_code == 200
    assert r.json() == {"status": "ready", "revision": head_revision()}


async def test_readyz_fails_when_schema_is_behind(client: httpx.AsyncClient, db: AsyncEngine) -> None:
    async with db.begin() as conn:
        await conn.execute(text("UPDATE alembic_version SET version_num = 'older'"))
    try:
        r = await client.get("/readyz")
        assert r.status_code == 503
        assert r.headers["content-type"] == "application/problem+json"
        assert r.json()["type"] == "urn:chainsight:problem:unavailable"
        assert "older" in r.json()["detail"]
    finally:
        async with db.begin() as conn:
            await conn.execute(text("UPDATE alembic_version SET version_num = :v"), {"v": head_revision()})


async def test_request_id_is_echoed_when_well_formed(client: httpx.AsyncClient) -> None:
    r = await client.get("/healthz", headers={"X-Request-ID": "abc_DEF-123"})
    assert r.headers["x-request-id"] == "abc_DEF-123"


async def test_request_id_is_replaced_when_malformed(client: httpx.AsyncClient) -> None:
    r = await client.get("/healthz", headers={"X-Request-ID": "bad id with spaces"})
    rid = r.headers["x-request-id"]
    assert rid.startswith("req_") and rid != "bad id with spaces"


async def test_unknown_route_is_problem_json(client: httpx.AsyncClient) -> None:
    r = await client.get("/nope", headers={"X-Request-ID": "req_test0001"})
    assert r.status_code == 404
    assert r.headers["content-type"] == "application/problem+json"
    body = r.json()
    assert body["type"] == "urn:chainsight:problem:not-found"
    assert body["status"] == 404
    assert body["instance"] == "req_test0001"
