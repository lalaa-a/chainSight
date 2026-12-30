"""Mock orders tool, ``orders-db``: versioned order records behind an HTTP API, reported by the Tool SDK."""

import asyncio
import contextlib
from collections.abc import AsyncIterator
from typing import Any

import chainsight.tool as cst
from fastapi import FastAPI, Header, HTTPException

from .config import refund_timeout_s
from .scenarios import BY_ORDER, READ, WRITE


class LoseRefunds:
    """Swallows refunds whose script says the request is lost, as a broken gateway in front of the tool would.

    It wraps the ChainSight middleware, so the tool never sees the call and there is no tool record (S5).
    """

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] == "http" and scope["method"] == "POST":
            parts = scope["path"].strip("/").split("/")  # orders/{id}/refund
            if len(parts) == 3 and parts[2] == "refund" and parts[1].isdecimal():
                scenario = BY_ORDER.get(int(parts[1]))
                if scenario is not None and scenario.refund_fault == "lost":
                    while (await receive())["type"] != "http.disconnect":
                        pass
                    return
        await self.app(scope, receive, send)


def create_app() -> FastAPI:
    cst.init(tool="orders-db", version="1.0.0")

    @contextlib.asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        cst.shutdown()  # sends what is queued; uvicorn re-raises SIGTERM, so atexit hooks do not run

    app = FastAPI(title="Demo orders-db", lifespan=lifespan)
    app.add_middleware(cst.ASGIMiddleware)
    app.add_middleware(LoseRefunds)  # added last, so it is outermost
    db: dict[int, dict[str, Any]] = {}
    replies: dict[tuple[int, str], dict[str, Any]] = {}  # by order and idempotency key
    stalled: set[int] = set()

    def reset(oid: int) -> None:
        db[oid] = {"id": oid, "status": "paid", "version": BY_ORDER[oid].version}
        stalled.discard(oid)
        for key in [k for k in replies if k[0] == oid]:
            del replies[key]

    for oid in BY_ORDER:
        reset(oid)

    def load(oid: int, scope: str) -> dict[str, Any]:
        """The tool's own authorization, then the record."""
        if oid not in db:
            raise HTTPException(404, "no such order")
        order = db[oid]
        # A real tool verifies the token first; inbound_scopes() only decodes it.
        if scope not in cst.inbound_scopes():
            cst.decide(False, reason_code="missing_scope", missing_scopes=[scope])
            cst.effect("none", f"orders/{oid}", order["version"], order["version"])
            raise HTTPException(403, f"missing scope {scope}")
        cst.decide(True)
        return order

    @app.get("/healthz")
    async def healthz() -> dict[str, bool]:
        return {"ok": True}

    @app.post("/demo/orders/{oid}/reset")
    async def reset_order(oid: int) -> dict[str, Any]:
        """Put the record back for another run. Not a declared operation, so ChainSight does not report it."""
        if oid not in db:
            raise HTTPException(404, "no such order")
        reset(oid)
        return db[oid]

    @app.get("/orders/{oid}")
    @cst.operation("orders.get", requires=[READ], effect="none", idempotent=True, resource_pattern="orders/{id}")
    async def get_order(oid: int) -> dict[str, Any]:
        order = load(oid, READ)
        cst.effect("none", f"orders/{oid}", order["version"], order["version"])
        return order

    @app.post("/orders/{oid}/refund")
    @cst.operation("orders.refund", requires=[WRITE], effect="updated", resource_pattern="orders/{id}")
    async def refund(oid: int, idempotency_key: str | None = Header(None)) -> dict[str, Any]:
        order = load(oid, WRITE)
        if idempotency_key and (oid, idempotency_key) in replies:
            cst.replayed()
            cst.effect("none", f"orders/{oid}", order["version"], order["version"])
            return replies[oid, idempotency_key]
        before = order["version"]
        order["status"], order["version"] = "refunded", before + 1
        cst.effect("updated", f"orders/{oid}", before, order["version"], digest_of=order)
        reply = dict(order)
        if idempotency_key:
            replies[oid, idempotency_key] = reply
        scenario = BY_ORDER[oid]
        if scenario.refund_fault == "stall" and oid not in stalled:
            stalled.add(oid)  # the first try only: it has committed, but the caller stops waiting (S4)
            await asyncio.sleep(refund_timeout_s() * 1.5)
        return reply

    return app
