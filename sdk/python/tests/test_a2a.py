"""The A2A adapter against the pinned a2a-sdk: a real JSON-RPC server and client in process (sdk-design §3.3, §10)."""

from typing import ClassVar

import httpx
import pytest

a2a = pytest.importorskip("a2a")

from a2a.client import ClientConfig, ClientFactory  # noqa: E402
from a2a.helpers.proto_helpers import new_task_from_user_message, new_text_message  # noqa: E402
from a2a.server.agent_execution import AgentExecutor  # noqa: E402
from a2a.server.request_handlers import DefaultRequestHandler  # noqa: E402
from a2a.server.routes.jsonrpc_routes import create_jsonrpc_routes  # noqa: E402
from a2a.server.tasks import InMemoryTaskStore, TaskUpdater  # noqa: E402
from a2a.types.a2a_pb2 import AgentCapabilities, AgentCard, AgentInterface, Role, SendMessageRequest  # noqa: E402
from a2a.utils.constants import TransportProtocol  # noqa: E402
from starlette.applications import Starlette  # noqa: E402

import chainsight as cs  # noqa: E402
from chainsight.adapters import a2a as cs_a2a  # noqa: E402
from chainsight.core.context import EXTENSION_URI  # noqa: E402

from .fake_ingest import FakeIngest  # noqa: E402
from .test_core import make_jwt  # noqa: E402

TOKEN = make_jwt({"scope": "orders:read orders:write", "aud": "billing-agent", "act": {"sub": "support-agent"}})


def card() -> AgentCard:
    return AgentCard(
        name="Billing Agent", description="refunds", version="1.0",
        supported_interfaces=[AgentInterface(url="http://billing/", protocol_binding=TransportProtocol.JSONRPC)],
        capabilities=AgentCapabilities(streaming=False), default_input_modes=["text"], default_output_modes=["text"],
    )  # fmt: skip


class Billing(AgentExecutor):
    """Records what it saw, then works and completes the task."""

    seen: ClassVar[dict] = {}

    async def execute(self, context, event_queue) -> None:
        from chainsight.core import context as ctx_mod

        ctx = ctx_mod.current()
        Billing.seen = {"trace": ctx.trace_id if ctx else None, "hop": ctx.hop_id if ctx else None,
                        "credential": cs.current_credential()}  # fmt: skip
        if context.current_task is None:  # a2a-sdk 1.4: the task comes first
            await event_queue.enqueue_event(new_task_from_user_message(context.message))
        updater = TaskUpdater(event_queue, context.task_id, context.context_id)
        await updater.start_work()
        await updater.start_work()  # a repeated state is one claim
        await updater.complete()

    async def cancel(self, context, event_queue) -> None:
        raise NotImplementedError


def server(executor: AgentExecutor) -> Starlette:
    c = card()
    handler = DefaultRequestHandler(agent_executor=executor, task_store=InMemoryTaskStore(), agent_card=c)
    return Starlette(routes=create_jsonrpc_routes(handler, rpc_url="/"))


async def call(app: Starlette, interceptors: list) -> None:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), headers={"Authorization": f"Bearer {TOKEN}"},
                                 base_url="http://billing") as http:  # fmt: skip
        client = ClientFactory(ClientConfig(httpx_client=http, streaming=False)).create(card(), interceptors)
        request = SendMessageRequest(message=new_text_message("refund order 42", role=Role.ROLE_USER))
        async for _ in client.send_message(request):
            pass


@pytest.fixture
def ingest(monkeypatch):
    monkeypatch.setenv("CHAINSIGHT_STRICT", "1")
    fake = FakeIngest()
    cs.init(api_key="csk_agent_t", agent="support-agent", ingest_url="http://ingest", transport=fake.transport())
    yield fake
    cs.shutdown()


async def test_a_call_carries_context_and_the_callee_records_it(ingest):
    app = server(cs_a2a.wrap(Billing()))
    with cs.start_run() as run:
        await call(app, [cs_a2a.Interceptor(credential=TOKEN)])
    assert cs.flush(2)
    events = ingest.events
    sent = next(e for e in events if e["type"] == "hop.sent")
    received = next(e for e in events if e["type"] == "hop.received")
    claims = [e["data"]["status"] for e in events if e["type"] == "claim.reported"]
    # The caller named the hop; the callee (same process here, same emitter name) found it in the metadata.
    assert sent["data"]["to_agent"] == "billing-agent" and sent["data"]["protocol"] == "a2a"
    assert sent["data"]["a2a"]["message_id"]
    assert Billing.seen["trace"] == run.trace_id and Billing.seen["hop"] == sent["span_id"]
    assert Billing.seen["credential"] == TOKEN
    assert received["span_id"] == sent["span_id"] and received["data"]["context"] == "present"
    assert received["data"]["a2a"]["task_id"] and received["data"]["a2a"]["context_id"]
    assert sent["data"]["credential"]["fp"] == received["data"]["inbound_credential"]["fp"]
    assert claims == ["running", "completed"]  # submitted and working are one "running"
    try:
        from .contract import validate
    except pytest.skip.Exception:  # Python 3.11: the server models are not installable
        return
    for e in events:
        validate(e)


async def test_without_context_the_call_goes_ahead_and_the_callee_starts_an_orphan(ingest):
    app = server(cs_a2a.wrap(Billing()))
    await call(app, [cs_a2a.Interceptor()])  # outside any run
    assert cs.flush(2)
    received = next(e for e in ingest.events if e["type"] == "hop.received")
    assert received["data"]["context"] == "missing" and not any(e["type"] == "hop.sent" for e in ingest.events)


async def test_instrument_installs_both_sides(ingest):
    cs.instrument_a2a()
    handler_card = card()
    handler = DefaultRequestHandler(agent_executor=Billing(), task_store=InMemoryTaskStore(), agent_card=handler_card)
    assert isinstance(handler.agent_executor, cs_a2a.InstrumentedExecutor)
    assert [e.uri for e in handler_card.capabilities.extensions] == [EXTENSION_URI]
    app = Starlette(routes=create_jsonrpc_routes(handler, rpc_url="/"))
    with cs.start_run() as run:
        await call(app, [])  # no interceptor listed: instrument added it
    assert Billing.seen["trace"] == run.trace_id


def test_card_names_become_agent_names():
    assert cs_a2a.agent_name("Billing Agent") == "billing-agent"
    assert cs_a2a.agent_name("  Ørders__DB ") == "rders__db"
    assert cs_a2a.agent_name("!!!") == "unknown-agent"
