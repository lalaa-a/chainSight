"""The tool surface (sdk-design §3.2, §5.4): a FastAPI orders-db called by an agent through the SDK, in process."""

import json

import httpx
import pytest
from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import StreamingResponse

import chainsight as cs
import chainsight.tool as cst

from .fake_ingest import FakeIngest
from .test_core import make_jwt

READ_ONLY = make_jwt({"scope": "openid orders:read", "aud": "orders-agent",
                      "act": {"sub": "billing-agent", "act": {"sub": "support-agent"}}})  # fmt: skip
READ_WRITE = make_jwt({"scope": "orders:read orders:write", "aud": "orders-agent"})

DB: dict[int, dict] = {}

app = FastAPI()
app.add_middleware(cst.ASGIMiddleware)


@app.get("/orders/{oid}")
@cst.operation("orders.get", requires=["orders:read"], effect="none", idempotent=True,
               resource_pattern="orders/{id}")  # fmt: skip
def get_order(oid: int):  # sync: FastAPI runs it in a thread
    return DB[oid]


@app.post("/orders/{oid}/refund")
@cst.operation("orders.refund", requires=["orders:write"], effect="updated")
async def refund(oid: int):
    order = DB[oid]
    if "orders:write" not in cst.inbound_scopes():
        cst.decide(False, reason_code="missing_scope", missing_scopes=["orders:write"])
        cst.effect("none", f"orders/{oid}", order["version"], order["version"])
        raise HTTPException(403, "missing scope")
    cst.decide(True)
    before = order["version"]
    order["status"], order["version"] = "refunded", before + 1
    cst.effect("updated", f"orders/{oid}", before, order["version"], digest_of=order)
    return {"ok": True}


@app.post("/orders/{oid}/cancel")
@cst.operation("orders.cancel", requires=["orders:write"], effect="updated")
async def cancel(oid: int, fail: str = ""):
    if fail == "boom":
        raise RuntimeError("database down")
    if fail:
        raise HTTPException(int(fail))
    return {"ok": True}


def require_owner(oid: int):
    if oid != 42:
        raise HTTPException(403, "not your order")  # refused before the handler body runs


@app.delete("/orders/{oid}", dependencies=[Depends(require_owner)])
@cst.operation("orders.delete", requires=["orders:write"], effect="deleted")
async def delete(oid: int):
    return {"ok": True}


@app.post("/orders/{oid}/replay")
@cst.operation("orders.replay", requires=["orders:write"], effect="updated", idempotent=True)
async def replay(oid: int):
    cst.replayed()
    return {"ok": True}


@app.get("/orders/{oid}/export")
@cst.operation("orders.export", requires=["orders:read"])
async def export(oid: int):
    async def body():
        yield b"a"
        raise ConnectionResetError("client went away")

    return StreamingResponse(body())


@app.get("/healthz")
def health():
    return {"ok": True}


@pytest.fixture
def stack(monkeypatch):
    """An agent (orders-agent) and the tool (orders-db), each with its own fake ingest."""
    monkeypatch.setenv("CHAINSIGHT_STRICT", "1")
    DB.clear()
    DB[42] = {"id": 42, "status": "paid", "version": 7}
    agent_ingest, tool_ingest = FakeIngest(), FakeIngest()
    cs.init(api_key="csk_agent_a", agent="orders-agent", ingest_url="http://ingest",
            transport=agent_ingest.transport())  # fmt: skip
    cst.init(api_key="csk_tool_t", tool="orders-db", ingest_url="http://ingest", version="0.3.0",
             transport=tool_ingest.transport())  # fmt: skip

    class Stack:
        agent, tool = agent_ingest, tool_ingest

        @staticmethod
        def client(token: str) -> httpx.AsyncClient:
            return cs.async_http_client(transport=httpx.ASGITransport(app=app), base_url="http://orders-db",
                                        headers={"Authorization": f"Bearer {token}"})  # fmt: skip

        @staticmethod
        def reports() -> list[dict]:
            assert cst.flush(2)
            try:
                from .contract import validate
            except pytest.skip.Exception:
                validate = None
            out = [e for e in tool_ingest.events if e["type"] == "tool.report"]
            for e in out:
                if validate:
                    validate(e)
            return out

        @staticmethod
        def agent_events(type_: str) -> list[dict]:
            assert cs.flush(2)
            return [e for e in agent_ingest.events if e["type"] == type_]

    yield Stack()
    cs.shutdown()
    cst.shutdown()


async def test_denied_refund_matches_the_agents_step(stack):
    """S1 at the tool: the refund is denied for missing orders:write, record v7 -> v7."""
    async with cs.serve(credential=READ_ONLY), stack.client(READ_ONLY) as http:
        async with cs.step("orders-db", "orders.refund", resource_ref="orders/42") as s:
            r = await http.post("/orders/42/refund")
    assert r.status_code == 403
    [report] = stack.reports()
    [started] = stack.agent_events("step.started")
    d = report["data"]
    assert report["trace_id"] == started["trace_id"] and report["parent_span_id"] == s.step_id == d["step_id"]
    assert report["span_id"] == d["invocation_id"] and d["attempt"] == 1
    assert d["operation"] == "orders.refund" and d["context"] == "present"
    assert d["caller"] == {"agent": "orders-agent", "chain": ["orders-agent"]}
    assert d["decision"] == {"result": "denied", "reason_code": "missing_scope", "required_scopes": ["orders:write"],
                             "missing_scopes": ["orders:write"]}  # fmt: skip
    assert d["outcome"] == "denied"
    assert d["effect"] == {"kind": "none", "resource_ref": "orders/42", "version_before": 7, "version_after": 7,
                           "digest_after": None}  # fmt: skip
    # both sides describe the same credential the same way
    assert d["credential"]["fp"] == started["data"]["credential"]["fp"]
    assert d["credential"]["kind"] == "exchanged" and d["credential"]["act_chain"] == ["support-agent", "billing-agent"]
    assert READ_ONLY not in json.dumps(report)


async def test_allowed_refund_reports_the_effect_digest(stack):
    async with cs.serve(credential=READ_WRITE), stack.client(READ_WRITE) as http:
        async with cs.step("orders-db", "orders.refund", resource_ref="orders/42"):
            assert (await http.post("/orders/42/refund")).status_code == 200
    d = stack.reports()[0]["data"]
    assert (d["decision"]["result"], d["outcome"]) == ("allowed", "succeeded")
    assert d["effect"]["version_before"] == 7 and d["effect"]["version_after"] == 8
    assert d["effect"]["digest_after"] == cst.digest({"id": 42, "status": "refunded", "version": 8})
    assert "refunded" not in json.dumps(d)  # only the digest leaves


async def test_status_defaults_when_the_handler_records_nothing(stack):
    async with cs.serve(credential=READ_WRITE), stack.client(READ_ONLY) as http:
        for fail in ("", "403", "404", "boom"):
            async with cs.step("orders-db", "orders.cancel"):
                if fail == "boom":
                    with pytest.raises(RuntimeError):
                        await http.post("/orders/42/cancel", params={"fail": fail})
                else:
                    await http.post("/orders/42/cancel", params={"fail": fail})
    got = [(r["data"]["decision"]["result"], r["data"]["decision"]["reason_code"], r["data"]["outcome"],
            r["data"]["effect"]["kind"]) for r in stack.reports()]  # fmt: skip
    assert got == [
        ("allowed", None, "succeeded", "updated"),  # declared effect, versions unknown
        ("denied", "missing_scope", "denied", "none"),  # read-only token lacks orders:write
        ("allowed", None, "failed", "none"),
        ("allowed", "unspecified", "failed", "none"),  # exception: decision unknown
    ]
    assert stack.reports()[1]["data"]["decision"]["missing_scopes"] == ["orders:write"]


async def test_sync_handlers_and_retries_carry_the_attempt(stack):
    statuses = []
    async with cs.serve(credential=READ_ONLY), stack.client(READ_ONLY) as http:
        async with cs.step("orders-db", "orders.get", resource_ref="orders/42") as s:
            for _ in range(2):
                async with s.attempt():
                    statuses.append((await http.get("/orders/42")).status_code)
    reports = stack.reports()
    assert [r["data"]["attempt"] for r in reports] == [1, 2]
    assert {r["data"]["step_id"] for r in reports} == {s.step_id}
    assert all(r["data"]["operation"] == "orders.get" for r in reports)
    assert len({r["data"]["invocation_id"] for r in reports}) == 2


async def test_calls_without_context_are_unlinked(stack):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://orders-db") as http:
        await http.get("/orders/42")
    d = stack.reports()[0]
    assert d["trace_id"] is None and d["parent_span_id"] is None
    assert d["data"]["context"] == "missing" and d["data"]["step_id"] is None
    assert d["data"]["caller"] == {"agent": None, "chain": []}


async def test_undeclared_routes_are_not_reported(stack):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://orders-db") as http:
        assert (await http.get("/healthz")).status_code == 200
    assert stack.reports() == []


async def test_idempotency_key_is_hashed_like_the_agent_does(stack):
    async with cs.serve(credential=READ_WRITE), stack.client(READ_WRITE) as http:
        async with cs.step("orders-db", "orders.refund", idempotency_key="key-42"):
            await http.post("/orders/42/refund", headers={"Idempotency-Key": "key-42"})
    report = stack.reports()[0]
    [started] = stack.agent_events("step.started")
    assert report["data"]["idempotency"]["key_hash"] == started["data"]["idempotency_key_hash"]
    assert "key-42" not in json.dumps(report)


def test_manifest_is_published_from_the_declarations(stack):
    assert cst.flush(2)
    deadline = __import__("time").monotonic() + 2
    while not any(r.method == "PUT" for r in stack.tool.requests) and __import__("time").monotonic() < deadline:
        __import__("time").sleep(0.02)
    [put] = [r for r in stack.tool.requests if r.method == "PUT"]
    assert put.url.path == "/v1/tools/orders-db/manifest"
    body = json.loads(put.content)
    assert body["tool"] == "orders-db" and body["version"] == "0.3.0"
    ops = {o["name"]: o for o in body["operations"]}
    assert ops["orders.get"] == {"name": "orders.get", "required_scopes": ["orders:read"], "effect": "none",
                                 "idempotent": True, "resource_pattern": "orders/{id}"}  # fmt: skip
    assert ops["orders.refund"]["effect"] == "updated" and ops["orders.refund"]["idempotent"] is False
    try:
        from chainsight_server.ingest.manifest import Manifest
    except ImportError:
        return
    Manifest.model_validate(body)


async def test_plain_asgi_apps_work_without_a_framework(stack):
    @cst.operation("orders.ping")
    async def raw_app(scope, receive, send):
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    wrapped = cst.ASGIMiddleware(raw_app)
    async with cs.serve(credential=READ_ONLY), cs.async_http_client(transport=httpx.ASGITransport(app=wrapped)) as h:
        async with cs.step("orders-db", "orders.ping"):
            await h.get("http://orders-db/")
    assert stack.reports()[0]["data"]["outcome"] == "succeeded"


# --- review follow-ups ---------------------------------------------------------------------


async def test_refusals_in_a_dependency_are_reported(stack):
    async with cs.serve(credential=READ_WRITE), stack.client(READ_WRITE) as http:
        async with cs.step("orders-db", "orders.delete"):
            assert (await http.delete("/orders/7")).status_code == 403
    d = stack.reports()[0]["data"]
    assert (d["operation"], d["decision"]["result"], d["outcome"]) == ("orders.delete", "denied", "denied")
    assert d["decision"]["missing_scopes"] == []  # orders:write was held: refused for another reason


def test_wildcard_scopes_count_as_held():
    assert cst._held("orders:write", ["orders:*"]) and not cst._held("customers:read", ["orders:*"])


async def test_a_replay_without_an_effect_changes_nothing(stack):
    async with cs.serve(credential=READ_WRITE), stack.client(READ_WRITE) as http:
        async with cs.step("orders-db", "orders.replay"):
            await http.post("/orders/42/replay", headers={"Idempotency-Key": "k"})
    d = stack.reports()[0]["data"]
    assert d["outcome"] == "succeeded" and d["effect"]["kind"] == "none" and d["idempotency"]["replayed"] is True


async def test_an_error_after_the_response_started_keeps_its_status(stack):
    async with cs.serve(credential=READ_ONLY), stack.client(READ_ONLY) as http:
        async with cs.step("orders-db", "orders.export"):
            with pytest.raises(ConnectionResetError):
                await http.get("/orders/42/export")
    d = stack.reports()[0]["data"]
    assert (d["decision"]["result"], d["outcome"]) == ("allowed", "succeeded")


def test_a_bare_bearer_header_is_no_credential():
    assert cst._bearer({"authorization": "Bearer"}) is None
    assert cst._bearer({"authorization": "Bearer abc"}) == "abc"


def test_manifest_backs_off_on_network_errors(stack):
    calls = []

    def down(request):
        calls.append(request)
        raise httpx.ConnectError("down")

    client = cst._client
    with httpx.Client(transport=httpx.MockTransport(down), base_url="http://ingest") as http:
        client._manifest_sent = None
        assert client.publish_manifest(http) is False
        assert client.publish_manifest(http) is False  # waiting: no second call yet
    assert len(calls) == 1 and client._manifest_next > 0


@pytest.mark.parametrize("state", ["disabled", "uninitialised"])
async def test_inbound_scopes_answer_the_same_with_the_sdk_off(state):
    """Fail-open: turning ChainSight off must not change a tool that reads inbound_scopes()."""
    cst.shutdown()
    if state == "disabled":
        cst.init(tool="orders-db", disabled=True)
    app = FastAPI()
    app.add_middleware(cst.ASGIMiddleware)

    @app.get("/scopes")
    @cst.operation("orders.scopes")
    async def scopes():
        cst.decide(True)  # a no-op when off
        return cst.inbound_scopes()

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
        r = await http.get("/scopes", headers={"Authorization": f"Bearer {READ_WRITE}"})
        bare = await http.get("/scopes")
    with cst.invocation({"authorization": f"Bearer {READ_ONLY}"}):
        direct = cst.inbound_scopes()
    assert r.json() == ["orders:read", "orders:write"] and bare.json() == []
    assert direct == ["openid", "orders:read"] and cst.inbound_scopes() == []
    cst.shutdown()
