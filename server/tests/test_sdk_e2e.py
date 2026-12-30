"""S1 produced by the real Python SDK, settled by this server: the stored verdicts, findings and run status equal
the findings-rules §7 oracle (testing-strategy §4, "replayed through real SDKs").

Three agents (support-agent → billing-agent → orders-agent) and a FastAPI orders-db use only the public SDK API.
The SDK's exporter sends to an in-memory collector; the collected batches are then posted to this server's ingest
API with the project's agent and tool keys, exactly as sent (no rejected events allowed), and settled.
"""

import base64
import gzip
import json
from datetime import timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import text

cs = pytest.importorskip("chainsight")
cst = pytest.importorskip("chainsight.tool")
fastapi = pytest.importorskip("fastapi")

from chainsight_server.query.detail import run_detail  # noqa: E402

from .test_ingest_api import make_project, post  # noqa: E402
from .test_projector import send  # noqa: E402
from .test_settlement import _run, _runner  # noqa: E402


def jwt(payload: dict[str, Any]) -> str:
    def part(obj: dict[str, Any]) -> str:
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).rstrip(b"=").decode()

    return f"{part({'alg': 'none'})}.{part(payload)}.sig"


# Synthetic tokens, as the demo's mock token service would issue them (domain-model §8).
OPERATOR = jwt({"sub": "operator-1", "aud": "support-agent",
                "scope": "openid orders:read orders:write customers:read"})  # fmt: skip
TO_BILLING = jwt({"aud": "billing-agent", "scope": "orders:read orders:write", "act": {"sub": "support-agent"}})
TO_ORDERS = jwt({"aud": "orders-agent", "scope": "openid orders:read",  # write requested, not granted
                 "act": {"sub": "billing-agent", "act": {"sub": "support-agent"}}})  # fmt: skip


class Collector:
    """Stands in for ingest while the SDKs run: answers the config call and keeps every event batch."""

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def transport(self) -> httpx.MockTransport:
        def handle(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/v1/sdk/config":
                return httpx.Response(200, json={"project": "e2e", "salt_epoch": 1,
                                                 "fingerprint_salt": base64.b64encode(b"e" * 32).decode()})  # fmt: skip
            if request.url.path == "/v1/events":
                batch = json.loads(gzip.decompress(request.content))["events"]
                self.events.extend(batch)
                return httpx.Response(202, json={"accepted": len(batch), "duplicates": 0, "rejected": []})
            return httpx.Response(200, json={"changed": True})  # the manifest

        return httpx.MockTransport(handle)


def orders_db() -> Any:
    db = {42: {"id": 42, "status": "paid", "version": 7}}
    app = fastapi.FastAPI()
    app.add_middleware(cst.ASGIMiddleware)

    @app.get("/orders/{oid}")
    @cst.operation("orders.get", requires=["orders:read"], effect="none", idempotent=True)
    async def get_order(oid: int):
        cst.effect("none", f"orders/{oid}", db[oid]["version"], db[oid]["version"])
        return db[oid]

    @app.post("/orders/{oid}/refund")
    @cst.operation("orders.refund", requires=["orders:write"], effect="updated")
    async def refund(oid: int):
        order = db[oid]
        if "orders:write" not in cst.inbound_scopes():
            cst.decide(False, reason_code="missing_scope", missing_scopes=["orders:write"])
            cst.effect("none", f"orders/{oid}", order["version"], order["version"])
            raise fastapi.HTTPException(403, "missing scope")
        cst.decide(True)
        before = order["version"]
        order["status"], order["version"] = "refunded", before + 1
        cst.effect("updated", f"orders/{oid}", before, order["version"], digest_of=order)
        return {"ok": True}

    return app


async def play_s1(collector: Collector) -> dict[str, str]:
    """Run S1 through the SDK. One process plays each agent in turn (one SDK instance per agent)."""
    ids: dict[str, str] = {}

    def become(agent: str) -> None:
        cs.flush(2)
        cs.init(api_key="csk_agent_e2e", agent=agent, ingest_url="http://ingest", transport=collector.transport())

    cst.init(api_key="csk_tool_e2e", tool="orders-db", ingest_url="http://ingest", transport=collector.transport())
    tool = httpx.ASGITransport(app=orders_db())

    become("support-agent")
    operator = cs.credential(OPERATOR, kind="own")
    with cs.start_run(principal="operator-1", alias="demo-operator", entry_operation="orders.refund",
                      label="Refund order 42", credential=operator) as run:  # fmt: skip
        ids["trace"] = run.trace_id
        down = cs.record_exchange(operator, ["orders:read", "orders:write"], TO_BILLING)
        h1 = cs.hop("billing-agent", down)

        become("billing-agent")  # the call arrives at billing-agent
        with cs.serve(h1.headers, credential=TO_BILLING):
            down2 = cs.exchange(lambda subject, scopes: TO_ORDERS, cs.current_credential(),
                                ["orders:read", "orders:write"])  # fmt: skip
            h2 = cs.hop("orders-agent", down2)
            ids["h2"] = h2.hop_id

            become("orders-agent")  # and on to orders-agent
            async with (
                cs.serve(h2.headers, credential=TO_ORDERS),
                cs.async_http_client(
                    transport=tool, base_url="http://orders-db", headers={"Authorization": f"Bearer {TO_ORDERS}"}
                ) as http,
            ):
                async with cs.step("orders-db", "orders.get", resource_ref="orders/42"):
                    await http.get("/orders/42")
                async with cs.step("orders-db", "orders.refund", resource_ref="orders/42") as refund:
                    await http.post("/orders/42/refund")  # 403: the token lost orders:write at billing → orders
                ids["refund"] = refund.step_id
                # The agent still says the refund is done: ChainSight records the claim beside the tool's record.
                cs.claim("completed", refund, claimed_effects=[{"tool": "orders-db", "operation": "orders.refund",
                                                                "resource_ref": "orders/42"}])  # fmt: skip
                cs.claim("completed")  # orders-agent's hop

            become("billing-agent")
            cs.claim("completed")  # billing-agent's hop

        become("support-agent")
        cs.claim("completed")  # the run
    cs.flush(2)
    assert cst.flush(2)
    cs.shutdown()
    cst.shutdown()
    return ids


async def settle(db, settings, project) -> tuple[dict[str, str], set[tuple]]:
    last = (await _run(db, project.id)).last_ingest_at
    await _runner(db, settings, last + timedelta(seconds=60)).run_once()
    async with db.connect() as conn:
        p = {"p": project.id}
        steps = {r.operation: r.verdict for r in await conn.execute(
            text("SELECT operation, verdict FROM steps WHERE project_id = :p"), p)}  # fmt: skip
        sql = "SELECT code, severity, subject_type, subject_id FROM findings WHERE project_id = :p"
        return steps, {tuple(r) for r in await conn.execute(text(sql), p)}


async def test_s1_from_the_real_sdk_settles_to_the_oracle(client, db, settings) -> None:
    collector = Collector()
    ids = await play_s1(collector)
    events = [e for e in collector.events if e["trace_id"] in (ids["trace"], None)]
    assert {e["type"] for e in events} == {
        "run.started",
        "hop.sent",
        "hop.received",
        "credential.exchanged",
        "step.started",
        "step.finished",
        "claim.reported",
        "tool.report",
    }

    project = await make_project(db)  # the tool key is bound to orders-db
    await send(client, project, events)  # asserts 202 with nothing rejected
    steps, findings = await settle(db, settings, project)
    run = await _run(db, project.id)
    assert steps == {"orders.get": "verified", "orders.refund": "contradicted"}
    assert findings == {("authority_lost", "high", "hop", ids["h2"]),
                        ("claim_contradicted", "high", "step", ids["refund"])}  # fmt: skip
    assert run.trace_id == ids["trace"] and run.status == "failed" and run.settled_at is not None
    # Nothing secret reached the server.
    raw = json.dumps(events)
    assert all(t not in raw for t in (OPERATOR, TO_BILLING, TO_ORDERS, "operator-1"))


async def test_events_an_agent_dropped_show_as_a_telemetry_gap_not_as_findings(client, db, settings) -> None:
    """Fail-open chaos (testing-strategy §4): orders-agent's queue overflowed during an outage, so its oldest
    events are gone and its next batch reports how many. The run names the gap and adds no finding the
    complete run would not have."""
    collector = Collector()
    ids = await play_s1(collector)
    events = [e for e in collector.events if e["trace_id"] in (ids["trace"], None)]
    complete = await make_project(db)
    await send(client, complete, events)
    _, expected = await settle(db, settings, complete)

    orders = [e for e in events if e["emitter"]["name"] == "orders-agent"]
    lost = orders[:3]  # drop-oldest
    assert [e["type"] for e in lost] == ["hop.received", "step.started", "step.finished"]
    project = await make_project(db, "acme-gap")
    others = [e for e in events if e["emitter"]["name"] != "orders-agent"]
    await send(client, project, others)
    response = await post(client, project.agent_key, orders[3:], **{"X-ChainSight-Dropped": str(len(lost))})
    assert response.status_code == 202 and response.json()["rejected"] == [], response.text
    _, findings = await settle(db, settings, project)

    async with db.connect() as conn:
        detail = await run_detail(conn, project.id, ids["trace"])
    assert detail is not None
    assert [g.model_dump() for g in detail.run.telemetry_gaps] == [{"emitter": "orders-agent", "dropped": 3}]
    assert findings and findings <= expected, (findings, expected)
