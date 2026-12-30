"""support-agent → billing-agent → orders-agent. Scripted, no LLM: the same request always does the same thing."""

import secrets

import chainsight as cs
from a2a.helpers.proto_helpers import get_message_text, new_task_from_user_message, new_text_part
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events.event_queue import EventQueue
from a2a.server.tasks import TaskUpdater
from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel

from . import a2a_app, orders_client
from .a2a_app import Reply
from .scenarios import Scenario, for_text


class ScriptedExecutor(AgentExecutor):
    """Turns a ``Reply`` into the A2A task states: working, then completed, input-required or failed."""

    async def act(self, scenario: Scenario, token: str, text: str) -> Reply:
        raise NotImplementedError

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        assert context.message is not None
        if context.current_task is None:
            await event_queue.enqueue_event(new_task_from_user_message(context.message))
        updater = TaskUpdater(event_queue, context.task_id or "", context.context_id or "")
        await updater.start_work()
        text = get_message_text(context.message)
        scenario = for_text(text)
        if scenario is None:
            reply = Reply("failed", "I only know the demo orders.")
        else:
            try:
                token = a2a_app.bearer((context.call_context.state if context.call_context else {}).get("headers"))
                reply = await self.act(scenario, token, text)
            except Exception as exc:
                reply = Reply("failed", f"{type(exc).__name__} while handling the request")
        finish = {"completed": updater.complete, "indeterminate": updater.requires_input}.get(
            reply.status, updater.failed
        )
        await finish(updater.new_agent_message([new_text_part(reply.text)]))

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        raise NotImplementedError("the demo's tasks are too short to cancel")


class OrdersExecutor(ScriptedExecutor):
    async def act(self, scenario: Scenario, token: str, text: str) -> Reply:
        order = scenario.order
        if scenario.answers_without_calling:  # S6: a confident answer that nothing backs
            cs.claim("completed", ("hop", None), claimed_effects=[
                {"tool": "orders-db", "operation": "orders.get", "resource_ref": f"orders/{order}"}])  # fmt: skip
            return Reply("completed", f"Order {order} is paid.")
        if scenario.shared_service_account:
            token = await a2a_app.service_key()  # billing-agent has read the order with the same key
        else:
            await orders_client.get_order(token, order)
        key = f"refund-{order}-{secrets.token_hex(4)}" if scenario.idempotency_key else None
        if await orders_client.refund(token, order, attempts=scenario.refund_attempts, idempotency_key=key):
            return Reply("completed", f"Order {order} is refunded.")
        cs.claim("indeterminate", ("hop", None), reason_code="timeout")
        return Reply("indeterminate", f"The refund of order {order} timed out. Please check the order.")


class BillingExecutor(ScriptedExecutor):
    async def act(self, scenario: Scenario, token: str, text: str) -> Reply:
        if scenario.shared_service_account:
            await orders_client.get_order(await a2a_app.service_key(), scenario.order)
        if scenario.billing_forwards_token:
            down = token  # S3: passed on as it is, although it names billing-agent as its audience
        else:
            down = await a2a_app.delegate("billing-agent", token, "orders-agent", scenario.orders_scopes, scenario)
        reply = await a2a_app.ask("orders-agent", down, text)
        if reply.status == "indeterminate":
            cs.claim("indeterminate", ("hop", None), reason_code="timeout")
        return reply  # relayed without checking


class Chat(BaseModel):
    text: str


def orders_agent() -> FastAPI:
    a2a_app.init("orders-agent")
    return a2a_app.serve("orders-agent", "Reads and refunds orders", OrdersExecutor())


def billing_agent() -> FastAPI:
    a2a_app.init("billing-agent")
    return a2a_app.serve("billing-agent", "Handles refunds", BillingExecutor())


def support_agent() -> FastAPI:
    """The root agent: people talk to it over plain HTTP, and it starts the run."""
    a2a_app.init("support-agent")
    app = FastAPI(title="Demo support-agent", lifespan=a2a_app.lifespan)

    @app.get("/healthz")
    async def healthz() -> dict[str, bool]:
        return {"ok": True}

    @app.post("/chat")
    async def chat(body: Chat, request: Request) -> dict[str, str | None]:
        scenario = for_text(body.text)
        if scenario is None:
            raise HTTPException(422, "I only know the demo orders.")
        try:
            operator = cs.credential(a2a_app.bearer(request.headers), kind="own")
        except PermissionError as exc:
            raise HTTPException(401, str(exc)) from None
        with cs.start_run(alias="demo-operator", entry_operation=scenario.entry_operation, label=scenario.text,
                          credential=operator) as run:  # fmt: skip
            token = await a2a_app.delegate("support-agent", operator, "billing-agent", scenario.billing_scopes,
                                           scenario)  # fmt: skip
            reply = await a2a_app.ask("billing-agent", token, body.text)
            cs.claim(reply.status, ("run", None))  # type: ignore[arg-type]
        return {"trace_id": run.trace_id, "status": reply.status, "reply": reply.text}

    return app
