"""Cross-project isolation (WS2-16): a member of project A cannot read or change project B.

Both projects hold a run with the same trace id and the same step id (ids are only unique per
project). B's step has a retry the tool allowed, so it has two tool records where A's has one and
was denied: any query that loses its project filter shows up here.
"""

import re

from sqlalchemy import text

from . import events as ev
from .test_auth import ORIGIN
from .test_ingest_api import make_project
from .test_permissions import _aggregate
from .test_projector import scenario, send
from .test_query import API, s1_denied, settle

OTHER = "/api/v1/projects/other-team"

# Bodies for the routes that change something; any other project route is read with GET.
BODIES = {
    ("POST", "/api/v1/projects/{project}/keys"): {"role": "agent", "label": "x"},
    ("POST", "/api/v1/projects/{project}/keys/{key_id}/revoke"): None,
    ("PATCH", "/api/v1/projects/{project}/settings"): {"retention_days": 7},
}


async def _two_projects(client, db, settings, signed_in):
    other = await make_project(db, "other-team")
    await send(client, signed_in, s1_denied())
    await send(client, other, scenario())  # the full S1: the refund is retried and allowed
    await settle(db, settings, signed_in.id)
    await settle(db, settings, other.id)
    await _aggregate(db, settings)
    async with db.connect() as conn:
        invocations = {p: await conn.scalar(text("SELECT count(*) FROM invocations WHERE project_id = :p"), {"p": p})
                       for p in (signed_in.id, other.id)}  # fmt: skip
        step = await conn.scalar(text("SELECT step_id FROM steps WHERE project_id = :p AND tool IS NOT NULL"),
                                 {"p": other.id})  # fmt: skip
        hop = await conn.scalar(text("SELECT hop_id FROM hops WHERE project_id = :p LIMIT 1"), {"p": other.id})
        key = await conn.scalar(text("SELECT key_id FROM api_keys WHERE project_id = :p LIMIT 1"), {"p": other.id})
    assert (invocations[signed_in.id], invocations[other.id]) == (1, 2)
    return other, step, hop, key


async def test_every_project_route_is_404_for_a_project_the_user_is_not_in(client, db, settings, signed_in) -> None:
    other, step, hop, key = await _two_projects(client, db, settings, signed_in)
    values = {"project": "other-team", "trace_id": ev.TRACE, "hop_id": hop, "step_id": step,
              "key_id": str(key)}  # fmt: skip
    app = client._transport.app  # type: ignore[attr-defined]
    checked = set()
    # From the OpenAPI document: included routers are not flattened into `app.routes` in this FastAPI.
    for path, operations in app.openapi()["paths"].items():
        if "{project}" not in path:
            continue
        for method in sorted(m.upper() for m in operations):
            url = re.sub(r"\{(\w+)\}", lambda m: values[m[1]], path)
            kwargs = {"headers": ORIGIN}
            if (method, path) in BODIES and BODIES[(method, path)] is not None:
                kwargs["json"] = BODIES[(method, path)]
            response = await client.request(method, url, **kwargs)
            assert response.status_code == 404, (method, path, response.status_code, response.text)
            checked.add((method, path))
    assert set(BODIES) <= checked  # a renamed change route must not drop out of this test
    assert len(checked) >= 13
    async with db.connect() as conn:  # and nothing in B changed
        assert await conn.scalar(text("SELECT count(*) FROM api_keys WHERE project_id = :p"), {"p": other.id}) == 2
        assert await conn.scalar(text("SELECT count(*) FROM api_keys WHERE project_id = :p AND revoked_at IS NOT NULL"),
                                 {"p": other.id}) == 0  # fmt: skip
        assert await conn.scalar(text("SELECT retention_days FROM projects WHERE project_id = :p"),
                                 {"p": other.id}) == 14  # fmt: skip


async def test_a_projects_reads_never_include_the_other_projects_rows(client, db, settings, signed_in) -> None:
    _, step, _, _ = await _two_projects(client, db, settings, signed_in)

    page = (await client.get(f"{API}/runs")).json()
    assert [r["trace_id"] for r in page["items"]] == [ev.TRACE] and sum(page["counts"].values()) == 1
    detail = (await client.get(f"{API}/runs/{ev.TRACE}")).json()
    assert [(s["step_id"], s["outcome"]) for s in detail["steps"]] == [(step, "denied")]
    mine = (await client.get(f"{API}/runs/{ev.TRACE}/steps/{step}")).json()
    assert len(mine["invocations"]) == 1
    bundle = (await client.get(f"{API}/runs/{ev.TRACE}/export")).json()
    assert [len(s["invocations"]) for s in bundle["steps"]] == [1]

    # B's orders-agent used orders:write (its allowed retry); A's refund was denied.
    agents = {a["agent"]: a for a in (await client.get(f"{API}/permissions")).json()["agents"]}
    assert agents["orders-agent"]["used"] == []

    async with db.connect() as conn:
        own_keys = {str(r.key_id) for r in await conn.execute(
            text("SELECT key_id FROM api_keys WHERE project_id = :p"), {"p": signed_in.id})}  # fmt: skip
    assert {k["key_id"] for k in (await client.get(f"{API}/keys")).json()} == own_keys
    setup = (await client.get(f"{API}/setup")).json()
    assert {k["key_id"] for k in setup["keys"]} == own_keys
    assert [p["slug"] for p in (await client.get("/api/v1/projects")).json()] == ["acme-support"]
    assert [m["project"] for m in (await client.get("/api/v1/auth/me")).json()["memberships"]] == ["acme-support"]
