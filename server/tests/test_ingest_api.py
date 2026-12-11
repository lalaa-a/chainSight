"""POST /v1/events, PUT manifest and GET sdk/config through the real app and PostgreSQL."""

import base64
import gzip
import json
import uuid
from dataclasses import dataclass

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from chainsight_server.auth.keys import create_api_key
from chainsight_server.db.projects import create_project
from chainsight_server.ingest.schemas import uuid7_time
from chainsight_server.main import create_app
from chainsight_server.settings import Settings

from . import events as ev


@dataclass
class Project:
    id: uuid.UUID
    agent_key: str
    tool_key: str


async def make_project(db: AsyncEngine, slug: str = "acme-support") -> Project:
    async with db.begin() as conn:
        pid = await create_project(conn, slug, "Acme Support")
        agent = await create_api_key(conn, pid, "agent", "agents")
        tool = await create_api_key(conn, pid, "tool", "orders tool", bound_name="orders-db")
    return Project(pid, agent.key, tool.key)


@pytest.fixture
async def project(db: AsyncEngine) -> Project:
    return await make_project(db)


def auth(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


async def post(client: httpx.AsyncClient, key: str, events: list, **headers: str) -> httpx.Response:
    return await client.post("/v1/events", json={"events": events}, headers={**auth(key), **headers})


async def count(db: AsyncEngine, sql: str, **params) -> int:
    async with db.connect() as conn:
        return await conn.scalar(text(sql), params)


# --- accepting events ----------------------------------------------------------------------


async def test_agent_batch_is_accepted_and_stored(client, db, project) -> None:
    batch = ev.agent_batch()
    r = await post(client, project.agent_key, batch)
    assert r.status_code == 202
    assert r.json() == {"accepted": 7, "duplicates": 0, "rejected": []}
    assert await count(db, "SELECT count(*) FROM raw_events WHERE project_id = :p", p=project.id) == 7


async def test_stored_row_matches_the_event(client, db, project) -> None:
    event = ev.step_started()
    await post(client, project.agent_key, [event])
    async with db.connect() as conn:
        row = (await conn.execute(text("SELECT * FROM raw_events"))).one()
    assert str(row.event_id) == event["event_id"]
    assert row.event_ts == uuid7_time(uuid.UUID(event["event_id"]))
    assert (row.type, row.trace_id, row.span_id, row.parent_span_id) == (
        "step.started", ev.TRACE, ev.STEP_REFUND, ev.HOP2,
    )  # fmt: skip
    assert (row.emitter_kind, row.emitter_name, row.emitter_instance, row.seq) == (
        "agent", "orders-agent", "orders-agent-1", 4,
    )  # fmt: skip
    assert row.payload["data"]["operation"] == "orders.refund"


async def test_tool_report_with_tool_key(client, project) -> None:
    r = await post(client, project.tool_key, [ev.tool_report(), ev.unlinked_tool_report()])
    assert r.json() == {"accepted": 2, "duplicates": 0, "rejected": []}


async def test_resent_batch_counts_as_duplicates(client, db, project) -> None:
    batch = ev.agent_batch()
    await post(client, project.agent_key, batch)
    r = await post(client, project.agent_key, batch)
    assert r.json() == {"accepted": 0, "duplicates": 7, "rejected": []}
    assert await count(db, "SELECT count(*) FROM raw_events") == 7


async def test_same_event_twice_in_one_batch(client, db, project) -> None:
    event = ev.run_started()
    r = await post(client, project.agent_key, [event, ev.clone(event)])
    assert r.json() == {"accepted": 1, "duplicates": 1, "rejected": []}


async def test_invalid_events_are_rejected_individually(client, db, project) -> None:
    bad = ev.claim_reported()
    bad["data"]["prompt"] = "secret prompt"
    batch = [ev.run_started(), bad, ev.tool_report()]
    r = await post(client, project.agent_key, batch)
    assert r.status_code == 202
    body = r.json()
    assert (body["accepted"], body["duplicates"]) == (1, 0)
    assert body["rejected"] == [
        {"index": 1, "event_id": bad["event_id"], "reason": "schema_invalid: unknown field: data.prompt"},
        {"index": 2, "event_id": batch[2]["event_id"],
         "reason": "forbidden_event_type: agent keys cannot send tool.report"},
    ]  # fmt: skip
    async with db.connect() as conn:
        payloads = (await conn.execute(text("SELECT payload::text FROM raw_events"))).scalars().all()
    assert not any("secret prompt" in p for p in payloads)


async def test_batch_of_only_invalid_events_is_still_202(client, db, project) -> None:
    r = await post(client, project.agent_key, [ev.clone(ev.run_started(), seq=0)])
    assert r.status_code == 202
    assert r.json()["accepted"] == 0 and len(r.json()["rejected"]) == 1


async def test_agent_key_sending_only_tool_reports_gets_403(client, db, project) -> None:
    r = await post(client, project.agent_key, [ev.tool_report()])
    assert r.status_code == 403
    assert r.headers["content-type"] == "application/problem+json"
    assert r.json()["type"] == "urn:chainsight:problem:forbidden"
    assert await count(db, "SELECT count(*) FROM raw_events") == 0


async def test_tool_key_for_another_tool_gets_403(client, db) -> None:
    async with db.begin() as conn:
        pid = await create_project(conn, "other-proj", "Other")
        key = await create_api_key(conn, pid, "tool", "payments", bound_name="payments-api")
    r = await post(client, key.key, [ev.tool_report()])
    assert r.status_code == 403
    assert "bound to payments-api" in r.json()["detail"]


async def test_event_ids_are_scoped_to_a_project(client, db, project) -> None:
    other = await make_project(db, "second-proj")
    event = ev.run_started()
    assert (await post(client, project.agent_key, [event])).json()["accepted"] == 1
    assert (await post(client, other.agent_key, [ev.clone(event)])).json()["accepted"] == 1
    assert await count(db, "SELECT count(DISTINCT project_id) FROM raw_events") == 2


async def test_dropped_header_and_counts_land_in_emitter_stats(client, db, project) -> None:
    batch = [ev.hop_received(), ev.step_started(), ev.step_finished()]  # all from orders-agent-1
    await post(client, project.agent_key, batch, **{"X-ChainSight-Dropped": "3"})
    async with db.connect() as conn:
        row = (await conn.execute(text("SELECT * FROM emitter_stats"))).one()
    assert (row.emitter_name, row.instance_id, row.events_accepted, row.dropped, row.max_seq) == (
        "orders-agent", "orders-agent-1", 3, 3, 5,
    )  # fmt: skip


async def test_unreadable_dropped_header_is_ignored(client, db, project) -> None:
    r = await post(client, project.agent_key, [ev.run_started()], **{"X-ChainSight-Dropped": "-4"})
    assert r.status_code == 202
    assert await count(db, "SELECT dropped FROM emitter_stats") == 0


async def test_gzip_body(client, project) -> None:
    body = gzip.compress(json.dumps({"events": ev.agent_batch()}).encode())
    r = await client.post("/v1/events", content=body, headers={
        **auth(project.agent_key), "Content-Type": "application/json", "Content-Encoding": "gzip",
    })  # fmt: skip
    assert r.status_code == 202 and r.json()["accepted"] == 7


# --- whole-request errors ------------------------------------------------------------------


@pytest.mark.parametrize(
    "header",
    [None, "Basic abc", "Bearer ", "Bearer csk_agent_short", "Bearer csk_agent_" + "A" * 32],
)
async def test_missing_malformed_or_unknown_key_is_401(client, project, header) -> None:
    headers = {"Authorization": header} if header else {}
    r = await client.post("/v1/events", json={"events": [ev.run_started()]}, headers=headers)
    assert r.status_code == 401
    assert r.headers["www-authenticate"] == "Bearer"
    assert r.json()["type"] == "urn:chainsight:problem:unauthorized"


async def test_revoked_key_is_401(client, db, project) -> None:
    async with db.begin() as conn:
        await conn.execute(text("UPDATE api_keys SET revoked_at = now() WHERE role = 'agent'"))
    client._transport.app.state.key_resolver.forget()  # skip the cache TTL
    assert (await post(client, project.agent_key, [ev.run_started()])).status_code == 401


async def test_last_used_at_is_recorded(client, db, project) -> None:
    await post(client, project.agent_key, [ev.run_started()])
    assert await count(db, "SELECT count(*) FROM api_keys WHERE role = 'agent' AND last_used_at IS NOT NULL") == 1


@pytest.mark.parametrize(
    ("headers", "status"),
    [({"Content-Type": "text/plain"}, 415), ({"Content-Type": "application/json", "Content-Encoding": "br"}, 415)],
)
async def test_wrong_media_type_or_encoding_is_415(client, project, headers, status) -> None:
    r = await client.post("/v1/events", content=b"{}", headers={**auth(project.agent_key), **headers})
    assert r.status_code == status
    assert r.json()["type"] == "urn:chainsight:problem:unsupported-media-type"


@pytest.mark.parametrize(
    "body",
    [b"not json", b"[]", b'{"events": []}', b'{"events": {}}', b'{"events": [], "extra": 1}',
     json.dumps({"events": [{}] * 501}).encode()],
)  # fmt: skip
async def test_malformed_batch_is_422(client, project, body: bytes) -> None:
    r = await client.post("/v1/events", content=body,
                          headers={**auth(project.agent_key), "Content-Type": "application/json"})  # fmt: skip
    assert r.status_code == 422
    assert r.json()["type"] == "urn:chainsight:problem:validation-failed"
    assert "errors" in r.json()


async def test_body_over_the_wire_cap_is_413(client, project) -> None:
    body = b'{"events": [' + b" " * 600_000 + b"]}"
    r = await client.post("/v1/events", content=body,
                          headers={**auth(project.agent_key), "Content-Type": "application/json"})  # fmt: skip
    assert r.status_code == 413


async def test_gzip_bomb_is_413(client, project) -> None:
    body = gzip.compress(b'{"events": [' + b" " * 5_000_000 + b"]}")
    assert len(body) < 524288
    r = await client.post("/v1/events", content=body, headers={
        **auth(project.agent_key), "Content-Type": "application/json", "Content-Encoding": "gzip",
    })  # fmt: skip
    assert r.status_code == 413


async def test_rate_limit_is_429_with_retry_after(db, settings: Settings, project) -> None:
    tight = settings.model_copy(update={"ingest_rps_per_key": 1})  # burst 2
    app = create_app(tight, engine=db)
    transport = httpx.ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url="http://api.test") as c,
    ):
        codes = [(await post(c, project.agent_key, [ev.run_started()])).status_code for _ in range(3)]
        last = await post(c, project.agent_key, [ev.run_started()])
    assert codes == [202, 202, 429]
    assert last.headers["retry-after"] == "1"
    assert last.json()["retry_after_s"] == 1


# --- manifest and sdk config ---------------------------------------------------------------

MANIFEST = {
    "tool": "orders-db",
    "version": "0.3.0",
    "operations": [
        {"name": "orders.get", "required_scopes": ["orders:read"], "effect": "none", "idempotent": True,
         "resource_pattern": "orders/{id}"},
        {"name": "orders.refund", "required_scopes": ["orders:write"], "effect": "updated", "idempotent": False,
         "resource_pattern": "orders/{id}"},
    ],
}  # fmt: skip


async def put_manifest(client, key: str, body: dict, tool: str = "orders-db") -> httpx.Response:
    return await client.put(f"/v1/tools/{tool}/manifest", json=body, headers=auth(key))


async def test_manifest_is_stored_and_idempotent(client, db, project) -> None:
    first = await put_manifest(client, project.tool_key, MANIFEST)
    assert first.status_code == 200
    assert first.json() == {"tool": "orders-db", "version": "0.3.0", "operations": 2, "changed": True}
    assert (await put_manifest(client, project.tool_key, MANIFEST)).json()["changed"] is False
    async with db.connect() as conn:
        ops = (
            await conn.execute(text("SELECT name, required_scopes, effect FROM tool_operations ORDER BY name"))
        ).all()
    assert [tuple(o) for o in ops] == [("orders.get", ["orders:read"], "none"),
                                       ("orders.refund", ["orders:write"], "updated")]  # fmt: skip


async def test_manifest_change_replaces_operations(client, db, project) -> None:
    await put_manifest(client, project.tool_key, MANIFEST)
    smaller = {**MANIFEST, "version": "0.4.0", "operations": MANIFEST["operations"][:1]}
    assert (await put_manifest(client, project.tool_key, smaller)).json()["changed"] is True
    assert await count(db, "SELECT count(*) FROM tool_operations") == 1
    assert await count(db, "SELECT count(*) FROM tools WHERE manifest_version = '0.4.0'") == 1


@pytest.mark.parametrize(
    ("who", "tool", "body_tool"),
    [("agent", "orders-db", "orders-db"), ("tool", "payments-api", "payments-api"), ("tool", "orders-db", "other")],
)
async def test_manifest_needs_the_bound_tool_key(client, project, who, tool, body_tool) -> None:
    key = project.agent_key if who == "agent" else project.tool_key
    r = await put_manifest(client, key, {**MANIFEST, "tool": body_tool}, tool=tool)
    assert r.status_code == 403


async def test_invalid_manifest_is_422(client, project) -> None:
    duplicate = {**MANIFEST, "operations": [MANIFEST["operations"][0]] * 2}
    r = await put_manifest(client, project.tool_key, duplicate)
    assert r.status_code == 422
    assert r.json()["errors"]


async def test_sdk_config_returns_the_salt_uncached(client, project) -> None:
    r = await client.get("/v1/sdk/config", headers=auth(project.agent_key))
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-store"
    body = r.json()
    assert body["project"] == "acme-support"
    assert len(base64.b64decode(body["fingerprint_salt"])) == 32
    assert body["schema"] == {"current": 1, "accepted": [1]}
    assert body["limits"]["max_batch_events"] == 500
    assert body["server_time"].endswith("Z")


# --- review findings -----------------------------------------------------------------------


async def test_deeply_nested_body_is_422(client, project) -> None:
    body = b"[" * 200_000 + b"]" * 200_000
    r = await client.post("/v1/events", content=body,
                          headers={**auth(project.agent_key), "Content-Type": "application/json"})  # fmt: skip
    assert r.status_code == 422


async def test_unhashable_type_is_a_rejection_not_a_500(client, project) -> None:
    r = await post(client, project.agent_key, [{"type": []}, ev.run_started()])
    assert r.status_code == 202
    assert r.json()["accepted"] == 1 and r.json()["rejected"][0]["reason"].startswith("unknown_type")


async def test_gzip_with_trailing_data_is_422(client, project) -> None:
    body = gzip.compress(json.dumps({"events": [ev.run_started()]}).encode()) + b"garbage"
    r = await client.post("/v1/events", content=body, headers={
        **auth(project.agent_key), "Content-Type": "application/json", "Content-Encoding": "gzip",
    })  # fmt: skip
    assert r.status_code == 422


async def test_non_ascii_digits_in_headers_are_ignored(client, project) -> None:
    headers = {**auth(project.agent_key), "X-ChainSight-Dropped": "²".encode("latin-1")}  # isdigit() is True for ²
    r = await client.post("/v1/events", json={"events": [ev.run_started()]}, headers=headers)
    assert r.status_code == 202


async def test_first_copy_wins_for_a_duplicate_with_different_content(client, db, project) -> None:
    first = ev.run_started()
    second = ev.clone(first, seq=99)
    await post(client, project.agent_key, [first])
    assert (await post(client, project.agent_key, [second])).json()["duplicates"] == 1
    assert await count(db, "SELECT seq FROM raw_events") == 1


async def test_retried_batch_does_not_count_drops_twice(client, db, project) -> None:
    batch = [ev.run_started()]
    await post(client, project.agent_key, batch, **{"X-ChainSight-Dropped": "5"})
    await post(client, project.agent_key, batch, **{"X-ChainSight-Dropped": "5"})
    assert await count(db, "SELECT sum(dropped) FROM emitter_stats") == 5


async def test_batch_with_several_emitters_records_each(client, db, project) -> None:
    await post(client, project.agent_key, [ev.run_started(), ev.hop_received(), ev.credential_exchanged()])
    async with db.connect() as conn:
        rows = (await conn.execute(text("SELECT emitter_name, events_accepted FROM emitter_stats ORDER BY 1"))).all()
    assert [tuple(r) for r in rows] == [("billing-agent", 1), ("orders-agent", 1), ("support-agent", 1)]


async def test_concurrent_first_manifests_do_not_collide(client, db, project) -> None:
    import asyncio

    results = await asyncio.gather(*(put_manifest(client, project.tool_key, MANIFEST) for _ in range(4)))
    assert [r.status_code for r in results] == [200] * 4
    assert sorted(r.json()["changed"] for r in results) == [False, False, False, True]
