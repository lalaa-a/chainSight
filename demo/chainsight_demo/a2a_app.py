"""The A2A plumbing the three agents share: serve an executor, call another agent, exchange a token.

Nothing here mentions a ChainSight context: ``cs.instrument_a2a()`` adds it to both sides.
"""

import contextlib
import re
import secrets
from collections.abc import AsyncIterator, Iterable
from dataclasses import dataclass

import chainsight as cs
import httpx
from a2a.client import A2ACardResolver, ClientConfig, ClientFactory
from a2a.client.client import ClientCallContext
from a2a.helpers.proto_helpers import get_message_text, new_text_message
from a2a.server.agent_execution import AgentExecutor
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore
from a2a.types.a2a_pb2 import (
    AgentCapabilities,
    AgentCard,
    AgentInterface,
    AgentSkill,
    Role,
    SendMessageRequest,
    TaskState,
)
from a2a.utils.constants import PROTOCOL_VERSION_CURRENT, TransportProtocol
from fastapi import FastAPI

from .config import url
from .scenarios import Scenario
from .tokens import EXCHANGE

STATUS = {
    TaskState.TASK_STATE_COMPLETED: "completed",
    # A2A has no "I do not know" state: the agent hands the question back to a person instead.
    TaskState.TASK_STATE_INPUT_REQUIRED: "indeterminate",
}


@dataclass(frozen=True)
class Reply:
    status: str  # completed, indeterminate or failed: a ChainSight ClaimStatus
    text: str


def init(agent: str) -> None:
    """The two lines of setup every agent needs. The key and ingest URL come from CHAINSIGHT_* variables."""
    cs.init(agent=agent)
    cs.instrument_a2a()


@contextlib.asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    cs.shutdown()  # sends what is queued; uvicorn re-raises SIGTERM, so atexit hooks do not run


def serve(name: str, description: str, executor: AgentExecutor) -> FastAPI:
    card = AgentCard(
        name=name, description=description, version="1.0.0",
        supported_interfaces=[AgentInterface(url=f"{url(name)}/", protocol_binding=TransportProtocol.JSONRPC,
                                             protocol_version=PROTOCOL_VERSION_CURRENT)],
        skills=[AgentSkill(id="orders", name="Orders", description=description, tags=["orders", "demo"])],
        capabilities=AgentCapabilities(streaming=False), default_input_modes=["text"], default_output_modes=["text"],
    )  # fmt: skip
    handler = DefaultRequestHandler(agent_executor=executor, task_store=InMemoryTaskStore(), agent_card=card)
    app = FastAPI(title=f"Demo {name}", lifespan=lifespan)

    @app.get("/healthz")
    async def healthz() -> dict[str, bool]:
        return {"ok": True}

    app.router.routes.extend([*create_agent_card_routes(card), *create_jsonrpc_routes(handler, rpc_url="/")])
    return app


async def ask(agent: str, token: str, text: str) -> Reply:
    """Send one message to another agent and wait for its task."""
    async with httpx.AsyncClient(timeout=30) as http:
        card = await A2ACardResolver(http, url(agent)).get_agent_card()
        client = ClientFactory(ClientConfig(httpx_client=http, streaming=False)).create(card)
        request = SendMessageRequest(message=new_text_message(text, role=Role.ROLE_USER))
        context = ClientCallContext(service_parameters={"Authorization": f"Bearer {token}"})
        reply = Reply("failed", f"{agent} did not answer")
        async for response in client.send_message(request, context=context):
            if response.HasField("task"):
                status = response.task.status
                reply = Reply(STATUS.get(status.state, "failed"), get_message_text(status.message))
        return reply


async def delegate(agent: str, subject_token: str, audience: str, scopes: Iterable[str], scenario: Scenario) -> str:
    """The token to call ``audience`` with: ``subject_token`` exchanged for a narrower one (RFC 8693)."""
    if scenario.shared_service_account:
        # A session id: S7 delegates nothing, both agents use one service key
        return f"demo-session-{secrets.token_urlsafe(24)}"

    async def exchange(subject: str, requested: list[str]) -> str:
        async with httpx.AsyncClient(timeout=10) as http:
            response = await http.post(f"{url('token-service')}/token", data={
                "grant_type": EXCHANGE, "client_id": agent, "subject_token": subject, "audience": audience,
                "scope": " ".join(requested), "resource": f"orders/{scenario.order}",
            })  # fmt: skip
            response.raise_for_status()
            return response.json()["access_token"]

    return await cs.exchange(exchange, subject_token, scopes, audience=audience)


async def service_key() -> str:
    """The svc-integration key, registered as this agent's own credential."""
    async with httpx.AsyncClient(timeout=10) as http:
        response = await http.get(f"{url('token-service')}/service-accounts/svc-integration")
        response.raise_for_status()
        return cs.credential(response.json()["access_token"], kind="own")


def bearer(headers: object) -> str:
    """The token the caller sent. Read from the request, not from ChainSight, so the agent works with it off."""
    value = next((v for k, v in dict(headers or {}).items() if k.lower() == "authorization"), "")  # type: ignore[call-overload]
    match = re.fullmatch(r"Bearer (\S+)", value)
    if match is None:
        raise PermissionError("no bearer token on the call")
    return match.group(1)
