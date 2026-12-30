"""A2A adapter (sdk-design §3.3, context-propagation §3), for ``a2a-sdk`` 1.4 up to 2 (``chainsight[a2a]``).

Caller side, ``Interceptor``: a ``ClientCallInterceptor`` whose ``before`` records the hop (``cs.hop``) and puts
the envelope in ``message.metadata[URI]``, the URI in ``message.extensions``, and ``A2A-Extensions``,
``traceparent`` and ``baggage`` in the call's service parameters (sent as HTTP headers). It reads the outbound
credential from the ``Authorization`` service parameter, so list it after the SDK's ``AuthInterceptor``.

Callee side, ``wrap(executor)``: runs the executor inside ``cs.serve`` (envelope from the message metadata, else
the HTTP headers; credential from ``Authorization``; the server-assigned ``task_id`` and ``context_id``), and
reports each change of task state the executor publishes as a hop claim.

``instrument()`` (``cs.instrument_a2a()``) does both for you: every ``ClientFactory.create`` gets the
interceptor, every ``DefaultRequestHandler`` wraps its executor and declares the extension on its card.
Everything here is fail-open: the A2A call goes ahead unchanged if ChainSight fails.
"""

import re
import uuid
from typing import Any

from a2a.client.client_factory import ClientFactory
from a2a.client.interceptors import AfterArgs, BeforeArgs, ClientCallInterceptor
from a2a.extensions.common import HTTP_EXTENSION_HEADER
from a2a.server.agent_execution.agent_executor import AgentExecutor
from a2a.server.events.event_queue import EventQueue
from a2a.types.a2a_pb2 import AgentCard, AgentExtension, TaskState
from google.protobuf import json_format

from .. import agent as cs
from ..core import guard, limits
from ..core.context import EXTENSION_URI

_CLAIMS = {
    "TASK_STATE_COMPLETED": "completed",
    "TASK_STATE_FAILED": "failed",
    "TASK_STATE_REJECTED": "failed",
    "TASK_STATE_WORKING": "running",
    "TASK_STATE_SUBMITTED": "running",
}  # other states (canceled, input or auth required) make no claim: the agent has not said how it went


def agent_name(card_name: str) -> str:
    """An agent card's display name as a ChainSight agent name: ``Billing Agent`` -> ``billing-agent``."""
    name = re.sub(r"[^a-z0-9._-]+", "-", card_name.strip().lower()).strip("-._")[:63]
    return name if limits.NAME.fullmatch(name or "") else "unknown-agent"


class Interceptor(ClientCallInterceptor):
    """Records each ``send_message`` as a hop and attaches the ChainSight context to it."""

    def __init__(self, *, agent: str | None = None, credential: str | None = None) -> None:
        self._agent = agent  # the callee's ChainSight name; default: from its agent card
        self._credential = credential  # used when no Authorization service parameter is set

    async def before(self, args: BeforeArgs) -> None:
        try:
            self._before(args)
        except Exception as exc:
            guard.report("a2a.Interceptor.before", exc)

    async def after(self, args: AfterArgs) -> None:
        return None

    def _before(self, args: BeforeArgs) -> None:
        message = getattr(args.input, "message", None)
        if not args.method.startswith("send_message") or message is None:
            return
        params = dict(args.context.service_parameters or {}) if args.context else {}
        credential = _bearer(params) or self._credential
        if credential is None:
            guard.warn_once("a2a-credential", "chainsight: no Authorization service parameter on an A2A call; set it "
                            "with AuthInterceptor or pass Interceptor(credential=...) (a token set as a default "
                            "httpx header is not visible to interceptors)")  # fmt: skip
        if not message.message_id:
            message.message_id = str(uuid.uuid4())  # A2A requires one; the hop names it
        to = self._agent or agent_name(args.agent_card.name)
        h = cs.hop(to, credential, protocol="a2a", message_id=message.message_id,
                   context_id=message.context_id or None)  # fmt: skip
        if h.hop_id is None:
            return  # not initialised, or outside a run: the call goes ahead without context
        if EXTENSION_URI not in message.extensions:
            message.extensions.append(EXTENSION_URI)
        message.metadata.update(h.metadata)
        merged = dict(params)
        requested = {u.strip() for u in merged.get(HTTP_EXTENSION_HEADER, "").split(",") if u.strip()}
        merged[HTTP_EXTENSION_HEADER] = ",".join(sorted(requested | {EXTENSION_URI}))
        # Keep other baggage members; replace only ours. The envelope in the metadata is what the callee
        # reads first, so an existing traceparent (OpenTelemetry's) is left as it is.
        other = [m for m in merged.get("baggage", "").split(",") if m.strip() and not m.strip().startswith("cs.")]
        merged["baggage"] = ",".join([*other, h.headers["baggage"]])
        merged.setdefault("traceparent", h.headers["traceparent"])
        if args.context is None:
            from a2a.client.client import ClientCallContext

            args.context = ClientCallContext(service_parameters=merged)
        else:  # a copy: the caller's context object may be reused for other calls, or shared between tasks
            args.context = args.context.model_copy(update={"service_parameters": merged})


class _ClaimingQueue(EventQueue):
    """Passes every event on; a change of task state the executor publishes becomes a hop claim.

    An ``EventQueue`` subclass forwarding everything else, as a2a-sdk's own ``PluginEventQueue`` does.
    """

    def __init__(self, queue: Any) -> None:
        self._queue = queue
        self._last: str | None = None

    def __getattr__(self, name: str) -> Any:
        return getattr(self._queue, name)

    async def enqueue_event(self, event: Any) -> None:
        await self._queue.enqueue_event(event)  # claim only what was actually published
        try:
            self._claim(event)
        except Exception as exc:
            guard.report("a2a.claim", exc)

    def _claim(self, event: Any) -> None:
        status = getattr(event, "status", None)
        if status is not None and hasattr(status, "state"):
            claim = _CLAIMS.get(TaskState.Name(status.state))
        elif type(event).__name__ == "Message" and self._last is None:
            claim = "completed"  # a direct reply without a task: the agent answered, so it says it is done
        else:
            return  # an artifact, or a message inside a task
        if claim is not None and claim != self._last:
            self._last = claim
            # The agent may have claimed this itself, with the effects it says it had. The latest claim counts,
            # so neither the same status nor a late "running" from the task state may replace it.
            said = cs.last_hop_claim()
            if claim != said and not (claim == "running" and said is not None):
                cs.claim(claim, ("hop", None))  # the hop being served, even if a step is open


class InstrumentedExecutor(AgentExecutor):
    """Runs the wrapped executor inside ``cs.serve`` for the call it handles."""

    def __init__(self, inner: AgentExecutor) -> None:
        self.inner = inner

    async def execute(self, context: Any, event_queue: Any) -> None:
        headers, metadata = None, None
        try:
            state = getattr(context.call_context, "state", None) or {}
            headers = state.get("headers")
            if context.message is not None:
                metadata = json_format.MessageToDict(context.message.metadata)
        except Exception as exc:
            guard.report("a2a.InstrumentedExecutor", exc)
        async with cs.serve(headers, metadata=metadata, credential=_bearer(headers),
                            task_id=context.task_id, context_id=context.context_id):  # fmt: skip
            await self.inner.execute(context, _ClaimingQueue(event_queue))

    async def cancel(self, context: Any, event_queue: Any) -> None:
        await self.inner.cancel(context, event_queue)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)


def wrap(executor: AgentExecutor) -> AgentExecutor:
    if isinstance(executor, InstrumentedExecutor):
        return executor
    return InstrumentedExecutor(executor)


def declare(card: AgentCard) -> AgentCard:
    """Add the ChainSight extension to the card's capabilities (not required: callers without it still work)."""
    try:
        if not any(e.uri == EXTENSION_URI for e in card.capabilities.extensions):
            card.capabilities.extensions.append(
                AgentExtension(uri=EXTENSION_URI, description="ChainSight trace context", required=False)
            )
    except Exception as exc:
        guard.report("a2a.declare", exc)
    return card


_installed = False


def instrument() -> None:
    """Install the interceptor in every new client and wrap the executor of every new request handler."""
    global _installed
    if _installed:
        return
    original_create = ClientFactory.create

    def create(self: Any, card: AgentCard, interceptors: list[ClientCallInterceptor] | None = None) -> Any:
        chain = list(interceptors or [])
        if not any(isinstance(i, Interceptor) for i in chain):
            chain.append(Interceptor())  # last, so it sees the Authorization the auth interceptor set
        return original_create(self, card, chain)

    ClientFactory.create = create  # type: ignore[method-assign]
    patched = 0
    for module, cls_name in (("a2a.server.request_handlers.default_request_handler", "LegacyRequestHandler"),
                             ("a2a.server.request_handlers.default_request_handler", "DefaultRequestHandler"),
                             ("a2a.server.request_handlers.default_request_handler_v2",
                              "DefaultRequestHandlerV2")):  # fmt: skip
        try:
            cls = getattr(__import__(module, fromlist=[cls_name]), cls_name)
        except (ImportError, AttributeError):
            continue
        if not getattr(cls.__init__, "_chainsight", False):
            _patch_handler(cls)
            patched += 1
    if not patched:
        guard.warn_once("a2a-handlers", "chainsight: no a2a request handler found to instrument; wrap your "
                        "executor with chainsight.adapters.a2a.wrap()")  # fmt: skip
    _installed = True


def _patch_handler(cls: type) -> None:
    original_init = cls.__init__

    def __init__(self: Any, agent_executor: AgentExecutor, *args: Any, **kwargs: Any) -> None:
        card = kwargs.get("agent_card") or (args[1] if len(args) > 1 else None)
        if card is not None:
            declare(card)
        original_init(self, wrap(agent_executor), *args, **kwargs)

    __init__._chainsight = True  # type: ignore[attr-defined]
    cls.__init__ = __init__  # type: ignore[method-assign]


def _bearer(headers: Any) -> str | None:
    if not headers:
        return None
    try:
        value = next((v for k, v in dict(headers).items() if str(k).lower() == "authorization"), None)
    except Exception:
        return None
    if not isinstance(value, str) or not value.strip():
        return None
    scheme, _, token = value.strip().partition(" ")
    if scheme.lower() == "bearer":
        return token.strip() or None
    return value.strip()
