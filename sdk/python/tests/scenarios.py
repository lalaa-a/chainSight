"""S1, S2 and S4 played through the agent and tool SDKs in one process (findings-rules §7), for the chaos test.

``play`` returns only what the application sees (statuses, bodies, exceptions, the record afterwards), so a run
with ChainSight broken can be compared with a run without ChainSight at all.
"""

from typing import Any

import httpx
from fastapi import FastAPI, HTTPException

import chainsight as cs
import chainsight.tool as cst

from .test_core import make_jwt

OPERATOR = make_jwt({"sub": "operator-1", "aud": "support-agent", "scope": "openid orders:read orders:write"})
READ_WRITE = make_jwt({"aud": "orders-agent", "scope": "orders:read orders:write",
                       "act": {"sub": "billing-agent", "act": {"sub": "support-agent"}}})  # fmt: skip
READ_ONLY = make_jwt({"aud": "orders-agent", "scope": "openid orders:read",
                      "act": {"sub": "billing-agent", "act": {"sub": "support-agent"}}})  # fmt: skip


def orders_db(db: dict[int, dict[str, Any]]) -> FastAPI:
    app = FastAPI()
    app.add_middleware(cst.ASGIMiddleware)

    @app.get("/orders/{oid}")  # declared as in test_tool: the operation registry is process-wide
    @cst.operation(
        "orders.get", requires=["orders:read"], effect="none", idempotent=True, resource_pattern="orders/{id}"
    )
    async def get_order(oid: int):
        return db[oid]

    @app.post("/orders/{oid}/refund")
    @cst.operation("orders.refund", requires=["orders:write"], effect="updated")
    async def refund(oid: int):
        order = db[oid]
        if "orders:write" not in cst.inbound_scopes():
            cst.decide(False, reason_code="missing_scope", missing_scopes=["orders:write"])
            raise HTTPException(403, "missing scope")
        cst.decide(True)
        before = order["version"]
        order["version"] = before + 1
        cst.effect("updated", f"orders/{oid}", before, order["version"], digest_of=order)
        return {"ok": True, "version": order["version"]}

    return app


async def play(name: str) -> dict[str, Any]:
    """Run one scenario; return what the agents and the tool produced."""
    db = {42: {"id": 42, "status": "paid", "version": 7}}
    token = READ_ONLY if name == "S1" else READ_WRITE
    seen: dict[str, Any] = {"calls": []}
    transport = httpx.ASGITransport(app=orders_db(db))
    with cs.start_run(principal="operator-1", entry_operation="orders.refund", credential=OPERATOR):
        h1 = cs.hop("billing-agent", cs.record_exchange(OPERATOR, ["orders:read", "orders:write"], token))
        async with (
            cs.serve(h1.headers, credential=token),
            cs.async_http_client(
                transport=transport, base_url="http://orders-db", headers={"Authorization": f"Bearer {token}"}
            ) as http,
        ):
            async with cs.step("orders-db", "orders.get", resource_ref="orders/42"):
                r = await http.get("/orders/42")
                seen["calls"].append((r.status_code, r.json()))
            async with cs.step("orders-db", "orders.refund", resource_ref="orders/42",
                               idempotency_key="refund-42") as s:  # fmt: skip
                for _ in range(2 if name == "S4" else 1):  # S4: the refund is sent twice
                    async with s.attempt():
                        r = await http.post("/orders/42/refund")
                        seen["calls"].append((r.status_code, r.json()))
            cs.claim("completed", s)
            try:
                with cs.step("orders-db", "orders.cancel"):
                    raise LookupError("no such order")  # a user error inside a step passes through
            except LookupError as exc:
                seen["error"] = (type(exc), str(exc))
        cs.claim("completed")
    seen["record"] = dict(db[42])
    return seen
