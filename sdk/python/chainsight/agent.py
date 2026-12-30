"""The agent surface (sdk-design §3.1), exported as ``chainsight.*``.

Every public function is fail-open: an SDK error is logged and the call becomes a no-op, while exceptions
raised by the developer's own code inside a ``with`` block pass through unchanged. Before ``init`` (or with
``CHAINSIGHT_DISABLED=1``) the context managers still work but record nothing and add no headers.
"""

import inspect
import os
import threading
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Iterable, Mapping
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx

from . import __version__
from .core import config as config_mod
from .core import context as ctx_mod
from .core import guard, ids, limits
from .core.context import Context
from .core.credential import Credential, Kind, Registry, View
from .core.credential import absent as _absent
from .core.emitter import Emitter
from .core.exporter import Exporter
from .core.fingerprint import PendingKeyHash, PendingPrincipal, digest

ClaimStatus = Literal["running", "completed", "failed", "indeterminate"]
_PENDING_EXCHANGES_MAX = 256
_HOP_CLAIMS_MAX = 1024
_REQUESTED_MAX = 1024


@dataclass
class _Exchange:
    method: str
    audience: str
    subject: View
    result: View
    requested: list[str]
    granted: list[str]
    occurred_at: str
    trace_id: str | None  # the run it was made in (None: outside any run, adopted by the first one to use it)
    owner: str | None  # the hop being served or the run's root span, flushed when that scope ends


class _Agent:
    def __init__(self, emitter: Emitter, exporter: Exporter | None) -> None:
        self.emitter = emitter
        self.exporter = exporter
        self.registry = _REGISTRY
        self._lock = threading.Lock()
        self._exchanges: OrderedDict[bytes, _Exchange] = OrderedDict()
        self._requested: OrderedDict[bytes, list[str]] = OrderedDict()  # exchanged token -> scopes asked for
        self._hop_claims: OrderedDict[str, str] = OrderedDict()  # hop id -> the status last claimed

    @property
    def salt(self):
        server = self.exporter.server if self.exporter else None
        return server.salt if server else None

    def principal_now(self, subject_digest: bytes) -> str | None:
        """principal_ref for the envelope, available only once the salt is known."""
        salt = self.salt
        return salt.principal(subject_digest) if salt is not None else None

    def emit(self, type_: str, *, trace_id: str | None, span_id: str, parent: str | None,
             data: dict[str, Any], occurred_at: str | None = None) -> None:  # fmt: skip
        event = self.emitter.emit(type_, trace_id=trace_id, span_id=span_id, parent_span_id=parent, data=data)
        if event is not None and occurred_at is not None:
            event["occurred_at"] = occurred_at

    def note_hop_claim(self, hop_id: str, status: str) -> None:
        with self._lock:
            self._hop_claims[hop_id] = status
            self._hop_claims.move_to_end(hop_id)
            while len(self._hop_claims) > _HOP_CLAIMS_MAX:
                self._hop_claims.popitem(last=False)

    def last_hop_claim(self, hop_id: str) -> str | None:
        with self._lock:
            return self._hop_claims.get(hop_id)

    # --- exchanges ----------------------------------------------------------------------

    def hold_exchange(self, record: _Exchange) -> None:
        with self._lock:
            self._exchanges[record.result.digest] = record
            self._requested[record.result.digest] = record.requested
            self._requested.move_to_end(record.result.digest)
            while len(self._requested) > _REQUESTED_MAX:
                self._requested.popitem(last=False)
            while len(self._exchanges) > _PENDING_EXCHANGES_MAX:
                self._exchanges.popitem(last=False)

    def requested_for(self, view: View) -> list[str]:
        """What the exchange that produced this token asked for, also when a cached token is used again."""
        with self._lock:
            return list(self._requested.get(view.digest, ()))

    def take_exchange(self, view: View, trace_id: str) -> _Exchange | None:
        """The pending exchange that produced this token, if it belongs to this run (or to none)."""
        with self._lock:
            record = self._exchanges.get(view.digest)
            if record is None or record.trace_id not in (None, trace_id):
                return None
            return self._exchanges.pop(view.digest)

    def emit_exchange(self, record: _Exchange, *, trace_id: str, hop_id: str | None, span_id: str,
                      parent: str | None) -> None:  # fmt: skip
        self.emit("credential.exchanged", trace_id=trace_id, span_id=hop_id or span_id, parent=parent,
                  occurred_at=record.occurred_at, data={
                      "hop_id": hop_id, "method": record.method, "audience": record.audience,
                      "subject_fp": record.subject.event("unknown")["fp"],
                      "requested_scopes": record.requested, "granted_scopes": record.granted,
                      "result_fp": record.result.event("unknown")["fp"],
                  })  # fmt: skip

    def flush_exchanges(self, trace_id: str, span_id: str) -> None:
        """Exchanges made in a run or served hop that is ending and never used: sent without a hop."""
        with self._lock:
            mine = [k for k, r in self._exchanges.items() if r.trace_id == trace_id and r.owner == span_id]
            records = [self._exchanges.pop(k) for k in mine]
        for r in records:
            self.emit_exchange(r, trace_id=trace_id, hop_id=None, span_id=span_id, parent=None)


_client: _Agent | None = None
_REGISTRY = Registry()  # process-wide, so credentials registered before init() are kept


def _get() -> _Agent | None:
    client = _client
    return client if client is not None and client.emitter.enabled else None


# --- setup ---------------------------------------------------------------------------------


@guard.fail_open()
def init(api_key: str | None = None, agent: str | None = None, ingest_url: str | None = None, *,
         disabled: bool | None = None, transport: httpx.BaseTransport | None = None) -> None:  # fmt: skip
    """Configure this process as one agent. ``transport`` is for tests."""
    global _client
    cfg = config_mod.load(api_key, ingest_url, disabled)
    name = agent or os.environ.get("CHAINSIGHT_AGENT")
    if name is None:
        raise ValueError("init needs agent= or CHAINSIGHT_AGENT")
    limits.name(name, "agent name")
    if not cfg.disabled and not cfg.api_key:
        raise ValueError("init needs api_key= or CHAINSIGHT_API_KEY")
    shutdown()  # only once the new configuration is known to be usable
    if cfg.disabled:
        _client = _Agent(Emitter("agent", name, None), None)
        return
    if not cfg.api_key.startswith("csk_agent_"):
        guard.warn_once("agent-key", "chainsight: the agent SDK needs an agent key (csk_agent_...)")
    exporter = Exporter(cfg, f"chainsight-python/{__version__}", transport=transport)
    _client = _Agent(Emitter("agent", name, exporter), exporter)


@guard.fail_open(default=False)
def flush(timeout: float = 5.0) -> bool:
    """Send queued events now (for short scripts and tests)."""
    client = _get()
    return client.exporter.flush(timeout) if client and client.exporter else True


@guard.fail_open()
def shutdown() -> None:
    global _client
    client, _client = _client, None
    if client is not None and client.exporter is not None:
        client.exporter.shutdown()


@guard.fail_open()
def instrument_a2a() -> None:
    """Record every A2A call: needs ``chainsight[a2a]`` (sdk-design §3.3). Call once, after ``init``."""
    client = _get()
    if client is None:
        return  # disabled or not configured: install nothing
    from .adapters import a2a

    a2a.instrument()


# --- credentials ---------------------------------------------------------------------------


@guard.fail_open(default=lambda: None)
def _register(value: str, kind: Kind, scopes: list[str] | None) -> Credential | None:
    return _REGISTRY.register(value, kind, scopes)


def credential(value: str, scopes: list[str] | None = None, kind: Kind = "own") -> str:
    """Register a credential (scopes are needed for opaque ones). Returns a handle that is the string."""
    handle = _register(value, kind, scopes)
    return handle if handle is not None else value


def current_credential() -> Credential | None:
    """The credential this agent received for the current hop (or the run's, at the root)."""
    ctx = ctx_mod.current()
    return Credential(ctx.raw_inbound) if ctx and ctx.raw_inbound else None


def _outbound(client: "_Agent", ctx: Context, credential: str | None) -> View:
    """The credential sent on: the one given, else the one received; a fresh stand-in when there is none,
    so a run or hop without credentials never looks like forwarding."""
    if credential:
        return _view(client, credential)
    if ctx.raw_inbound and ctx.inbound is not None:
        return ctx.inbound
    return _absent()


def _principal(client: "_Agent", ctx: Context) -> str | None:
    if ctx.principal_ref:
        return ctx.principal_ref
    return client.principal_now(ctx.principal_digest) if ctx.principal_digest else None


def _view(client: _Agent, value: str | None) -> View:
    return client.registry.view(str.__str__(value)) if value else _absent()


@guard.fail_open(default=lambda: None)
def _record(client: _Agent, subject: str, requested: Iterable[str], result: Any, method: str,
            audience: str | None, granted: Iterable[str] | None) -> None:  # fmt: skip
    if method not in ("rfc8693", "custom"):
        raise ValueError("method must be rfc8693 or custom")
    if not isinstance(result, str) or not result:
        raise ValueError("the exchange result must be the token string")
    raw = str.__str__(result)
    result_view = client.registry.view(raw)
    granted_list = limits.scopes(list(granted)) if granted is not None else None
    if result_view.scope_source == "jwt":
        granted_list = list(result_view.scopes) if granted_list is None else granted_list
    elif granted_list is not None:  # opaque: the granted scopes describe the token from now on
        client.registry.register(raw, "exchanged", granted_list)
        result_view = client.registry.view(raw)
    if granted_list is None:
        guard.warn_once("exchange-scopes", "chainsight: an exchange returned an opaque token; pass granted_scopes= "
                        "to record it")  # fmt: skip
        return
    client.registry.mark_exchanged(raw)
    aud = limits.printable(audience) or (result_view.aud[0] if result_view.aud else None) or "unspecified"
    ctx = ctx_mod.current()
    client.hold_exchange(_Exchange(method, aud, _view(client, subject), result_view,
                                   limits.scopes(list(requested)), granted_list, ids.timestamp(),
                                   ctx.trace_id if ctx else None,
                                   (ctx.hop_id or ctx.root_span_id) if ctx else None))  # fmt: skip


def record_exchange(subject_token: str, requested_scopes: Iterable[str], result_token: str, *,
                    method: str = "rfc8693", audience: str | None = None,
                    granted_scopes: Iterable[str] | None = None) -> str:  # fmt: skip
    """Record a token exchange the developer already made. Returns ``result_token``.

    Sent as ``credential.exchanged`` when the token is first used: on a hop it names that hop.
    """
    client = _get()
    if client is not None:
        _record(client, subject_token, requested_scopes, result_token, method, audience, granted_scopes)
    return result_token


def exchange(fn: Callable[[str, list[str]], Any], subject_token: str, requested_scopes: Iterable[str], *,
             method: str = "rfc8693", audience: str | None = None) -> Any:  # fmt: skip
    """Call the developer's exchange function as ``fn(subject_token, requested_scopes)`` and record it.

    Works with sync and async functions (``await cs.exchange(...)`` for the latter). Exceptions from ``fn``
    pass through unchanged.
    """
    requested = list(requested_scopes)
    result = fn(subject_token, requested)
    if inspect.isawaitable(result):

        async def finish(awaitable: Awaitable[Any]) -> Any:
            token = await awaitable
            return record_exchange(subject_token, requested, token, method=method, audience=audience)

        return finish(result)
    return record_exchange(subject_token, requested, result, method=method, audience=audience)


# --- context managers ----------------------------------------------------------------------


class _Scope:
    """Shared sync/async context-manager plumbing: enter sets a Context, exit restores the previous one."""

    _token: Any = None

    def _set(self, ctx: Context | None) -> None:
        self._token = ctx_mod.set_current(ctx) if ctx is not None else None

    def _restore(self) -> None:
        if self._token is not None:
            try:
                ctx_mod.reset(self._token)
            except ValueError:  # exited in another context (a generator moved across tasks)
                ctx_mod.set_current(None)
            self._token = None

    def __enter__(self):
        guard_call(self._enter)
        return self

    def __exit__(self, exc_type, exc, tb) -> Literal[False]:
        guard_call(self._exit, exc)
        self._restore()
        return False  # never swallow the developer's exception

    async def __aenter__(self):
        return self.__enter__()

    async def __aexit__(self, exc_type, exc, tb) -> Literal[False]:
        return self.__exit__(exc_type, exc, tb)

    def _enter(self) -> None: ...

    def _exit(self, exc: BaseException | None) -> None: ...


def guard_call(fn: Callable[..., Any], *args: Any) -> Any:
    try:
        return fn(*args)
    except Exception as exc:
        guard.report(f"{type(fn.__self__).__name__}.{fn.__name__}" if hasattr(fn, "__self__") else "call", exc)
        return None


class Run(_Scope):
    """``with cs.start_run(...)``: the root agent starts a run (``run.started``)."""

    def __init__(self, principal: str | None, alias: str | None, entry_operation: str, label: str | None,
                 credential: str | None) -> None:  # fmt: skip
        self.trace_id: str | None = None
        self.span_id: str | None = None
        self._args = (principal, alias, entry_operation, label, credential)

    def _enter(self) -> None:
        client = _get()
        if client is None:
            return
        principal, alias, entry_operation, label, credential = self._args
        limits.operation(entry_operation)
        alias = limits.text(alias, limits.ALIAS_MAX)
        if alias and limits.EMAIL_LIKE.search(alias):
            guard.warn_once("alias-email", "chainsight: principal alias looks like an email; use a pseudonym")
        view = _view(client, credential)
        subject = digest(principal) if principal else (view.subject_digest or view.digest)
        self.trace_id, self.span_id = ids.trace_id(), ids.span_id()
        principal_now = client.principal_now(subject)  # None until the salt arrives; resolved later
        own_kind = client.registry.declared_kind(view) or ("exchanged" if view.act_chain else "unknown")
        client.emit("run.started", trace_id=self.trace_id, span_id=self.span_id, parent=None, data={
            "principal_ref": PendingPrincipal(subject),
            "principal_alias": alias,
            "entry_operation": entry_operation,
            "label": limits.text(label, limits.LABEL_MAX),
            "inbound_credential": view.event(own_kind),
        })  # fmt: skip
        ctx = Context(self.trace_id, self.span_id, (client.emitter.name,), principal_now, alias,
                      root_span_id=self.span_id, inbound=view, principal_digest=subject,
                      raw_inbound=str.__str__(credential) if credential else None)  # fmt: skip
        self._set(ctx)

    def _exit(self, exc: BaseException | None) -> None:
        client = _get()
        if client is not None and self.trace_id and self.span_id:
            client.flush_exchanges(self.trace_id, self.span_id)


def start_run(principal: str | None = None, alias: str | None = None, entry_operation: str = "run",
              label: str | None = None, *, credential: str | None = None) -> Run:  # fmt: skip
    """Root agent only: start a run. ``principal`` (or the credential's JWT ``sub``) is keyed before sending."""
    return Run(principal, alias, entry_operation, label, credential)


@dataclass
class Hop:
    """An outbound call to another agent. Put ``headers`` (HTTP) or ``metadata`` (A2A) on the request."""

    hop_id: str | None = None
    headers: dict[str, str] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)


@guard.fail_open(default=Hop)
def hop(to_agent: str, credential: str | None = None, *, protocol: Literal["a2a", "http"] = "http",
        requested_scopes: Iterable[str] | None = None, message_id: str | None = None,
        context_id: str | None = None) -> Hop:  # fmt: skip
    """Record a hand-off to ``to_agent`` (``hop.sent``) and return the context to send with it."""
    client, ctx = _get(), ctx_mod.current()
    if client is None:
        return Hop()
    limits.name(to_agent, "to_agent")
    if ctx is None:
        guard.warn_once("hop-no-context", "chainsight: hop() outside a run or served hop; the callee will "
                        "start an orphan run")  # fmt: skip
        return Hop()
    if protocol == "a2a" and not limits.printable(message_id):
        raise ValueError("an a2a hop needs the message_id")
    hop_id = ids.span_id()
    parent = ctx.hop_id or ctx.root_span_id
    outbound = _outbound(client, ctx, credential)
    exchanged = client.take_exchange(outbound, ctx.trace_id)
    if exchanged is not None:
        client.emit_exchange(exchanged, trace_id=ctx.trace_id, hop_id=hop_id, span_id=hop_id, parent=parent)
    kind = client.registry.classify(outbound, inbound=ctx.inbound, receiver=to_agent)
    delegated = list(outbound.scopes)
    if requested_scopes is not None:
        requested = limits.scopes(list(requested_scopes))
    else:  # asked for by an exchange, else by nobody: a token passed on as it is requested nothing
        requested = client.requested_for(outbound)
    chain = [*ctx.chain, to_agent][-limits.CHAIN_MAX :]
    client.emit("hop.sent", trace_id=ctx.trace_id, span_id=hop_id, parent=parent, data={
        "to_agent": to_agent,
        "chain": chain,
        "protocol": protocol,
        "a2a": {"message_id": message_id, "context_id": limits.printable(context_id)} if protocol == "a2a" else None,
        "held_scopes": list(ctx.inbound.scopes) if ctx.inbound else [],
        "requested_scopes": requested,
        "delegated_scopes": delegated,
        "credential": outbound.event(kind),
    })  # fmt: skip
    sent_chain = list(ctx.chain)  # the envelope carries names so far, caller last
    principal = _principal(client, ctx)
    headers = ctx_mod.http_headers(ctx.trace_id, hop_id, sent_chain, principal, ctx.principal_alias)
    env = ctx_mod.envelope(ctx.trace_id, hop_id, sent_chain, principal, ctx.principal_alias)
    return Hop(hop_id, headers, {ctx_mod.EXTENSION_URI: env})


class Served(_Scope):
    """``with cs.serve(...)``: this agent handles a call (``hop.received``)."""

    def __init__(self, headers: Any, metadata: Mapping[str, Any] | None, credential: str | None,
                 task_id: str | None, context_id: str | None) -> None:  # fmt: skip
        self._args = (headers, metadata, credential, task_id, context_id)
        self.trace_id: str | None = None
        self.hop_id: str | None = None
        self.context_present = False

    def _enter(self) -> None:
        client = _get()
        if client is None:
            return
        headers, metadata, credential, task_id, context_id = self._args
        me = client.emitter.name
        received = None
        if metadata:
            received = ctx_mod.parse_envelope(metadata.get(ctx_mod.EXTENSION_URI))
        if received is None and headers is not None:
            received = ctx_mod.parse_http(headers)
        view = _view(client, credential)
        kind = client.registry.classify(view, inbound=None, receiver=me)
        a2a = None
        if task_id or context_id:
            a2a = {"task_id": limits.printable(task_id), "context_id": limits.printable(context_id)}
        if received is not None:
            self.trace_id, self.hop_id, self.context_present = received.trace_id, received.parent_span_id, True
            chain = (*received.chain, me)[-limits.CHAIN_MAX :]
            data = {"from_agent": received.chain[-1], "chain": list(chain), "context": "present"}
            principal, alias = received.principal_ref, received.principal_alias
        else:  # missing context: an orphan run rooted here (context-propagation §5)
            self.trace_id, self.hop_id = ids.trace_id(), ids.span_id()
            chain = (me,)
            data = {"from_agent": None, "chain": [me], "context": "missing"}
            principal, alias = None, None
        client.emit("hop.received", trace_id=self.trace_id, span_id=self.hop_id, parent=None,
                    data={**data, "a2a": a2a, "inbound_credential": view.event(kind)})  # fmt: skip
        ctx = Context(self.trace_id, self.hop_id, tuple(chain), principal, alias, hop_id=self.hop_id, inbound=view,
                      raw_inbound=str.__str__(credential) if credential else None)  # fmt: skip
        self._set(ctx)

    def _exit(self, exc: BaseException | None) -> None:
        client = _get()
        if client is not None and self.trace_id and self.hop_id:
            client.flush_exchanges(self.trace_id, self.hop_id)


def serve(headers: Any = None, *, metadata: Mapping[str, Any] | None = None, credential: str | None = None,
          task_id: str | None = None, context_id: str | None = None) -> Served:  # fmt: skip
    """Handle an inbound call: context from A2A ``metadata`` first, then ``traceparent``/``baggage`` headers."""
    return Served(headers, metadata, credential, task_id, context_id)


class Attempt(_Scope):
    """One try of a step. ``step.started`` when it begins, ``step.finished`` when it ends."""

    def __init__(self, step: "Step", number: int) -> None:
        self.step, self.number = step, number
        self.http_status: int | None = None  # noted by cs.http_client from the response
        self._t0 = 0.0
        self._began = self._done = False
        self._attempt_token: Any = None

    def begin(self) -> None:
        if not self._began:
            self._began, self._t0 = True, time.perf_counter()
            self.step._emit_started(self.number)

    def _enter(self) -> None:
        self.begin()
        base = ctx_mod.current()
        if base is not None and self.step.step_id:
            self._set(base.child(step_id=self.step.step_id, span_id=self.step.step_id, attempt=self.number))
            self._attempt_token = _current_attempt.set(self)

    def _exit(self, exc: BaseException | None) -> None:
        self._clear_attempt()
        self.finish(exc)

    def _clear_attempt(self) -> None:
        if self._attempt_token is not None:
            try:
                _current_attempt.reset(self._attempt_token)
            except ValueError:
                _current_attempt.set(None)
            self._attempt_token = None

    def finish(self, exc: BaseException | None) -> None:
        if self._began and not self._done:
            self._done = True
            self.step._emit_finished(self, exc)


_current_attempt: ContextVar[Attempt | None] = ContextVar("chainsight_attempt", default=None)


class Step(_Scope):
    """``with cs.step(tool, operation) as s``: one logical tool operation; ``s.attempt()`` per try.

    Attempt 1 begins with the step. Without ``s.attempt()`` the whole block is attempt 1; with it, the first
    ``s.attempt()`` is attempt 1 and each later one the next number, all under the same ``step_id``.
    """

    def __init__(self, tool: str, operation: str, resource_ref: str | None, idempotency_key: str | None,
                 credential: str | None) -> None:  # fmt: skip
        self._args = (tool, operation, resource_ref, idempotency_key, credential)
        self.step_id: str | None = None
        self._ctx: Context | None = None
        self._data: dict[str, Any] = {}
        self._first: Attempt | None = None
        self._handed_first = False
        self._number = 1

    def _enter(self) -> None:
        client, ctx = _get(), ctx_mod.current()
        if client is None:
            return
        tool, operation, resource_ref, idempotency_key, credential = self._args
        limits.name(tool, "tool")
        limits.operation(operation)
        if ctx is None:
            guard.warn_once("step-no-context", "chainsight: step() outside a run or served hop is not recorded")
            return
        outbound = _outbound(client, ctx, credential)
        exchanged = client.take_exchange(outbound, ctx.trace_id)
        if exchanged is not None:
            client.emit_exchange(exchanged, trace_id=ctx.trace_id, hop_id=None, span_id=ctx.span_id, parent=None)
        # Forwarding is an agent-to-agent rule (context-propagation §7, F2; the server re-checks it on hops
        # only). At a tool, presenting the token this agent received is its normal use, so no forwarded test.
        kind = client.registry.classify(outbound, inbound=None, receiver=tool)
        self.step_id = ids.span_id()
        self._ctx = ctx
        self._data = {
            "tool": tool, "operation": operation, "resource_ref": limits.resource_ref(resource_ref),
            "idempotency_key_hash": PendingKeyHash(digest(idempotency_key)) if idempotency_key else None,
            "credential": outbound.event(kind),
        }  # fmt: skip
        self._first = Attempt(self, 1)
        self._first._enter()
        # The step owns attempt 1's context until the developer opens it with s.attempt().
        self._token, self._first._token = self._first._token, None
        self._attempt_token, self._first._attempt_token = self._first._attempt_token, None

    def _parent(self) -> str | None:
        return (self._ctx.hop_id or self._ctx.root_span_id) if self._ctx else None

    def _emit_started(self, number: int) -> None:
        client = _get()
        if client is None or self._ctx is None or self.step_id is None:
            return
        client.emit("step.started", trace_id=self._ctx.trace_id, span_id=self.step_id, parent=self._parent(),
                    data={**self._data, "attempt": number})  # fmt: skip

    def _emit_finished(self, attempt: Attempt, exc: BaseException | None) -> None:
        client = _get()
        if client is None or self._ctx is None or self.step_id is None:
            return
        result = "response"
        if exc is not None:
            result = "timeout" if isinstance(exc, TimeoutError | httpx.TimeoutException) else "error"
        client.emit("step.finished", trace_id=self._ctx.trace_id, span_id=self.step_id, parent=self._parent(),
                    data={"attempt": attempt.number, "result": result, "http_status": attempt.http_status,
                          "duration_ms": max(0, int((time.perf_counter() - attempt._t0) * 1000))})  # fmt: skip

    def attempt(self) -> Attempt:
        """A context manager for one try: attempt 1 on the first call, then 2, 3, ... (at most 100)."""
        if not self._handed_first and self._first is not None:
            self._handed_first = True
            return self._first
        self._number = min(self._number + 1, 100)
        return Attempt(self, self._number)

    def _exit(self, exc: BaseException | None) -> None:
        token, self._attempt_token = getattr(self, "_attempt_token", None), None
        if token is not None:
            try:
                _current_attempt.reset(token)
            except ValueError:
                _current_attempt.set(None)
        if self._first is not None:
            self._first.finish(exc)  # no-op when s.attempt() already finished it


def step(tool: str, operation: str, resource_ref: str | None = None, idempotency_key: str | None = None, *,
         credential: str | None = None) -> Step:  # fmt: skip
    """One logical tool operation. ``idempotency_key`` is hashed (SHA-256); the key itself is never sent.

    ``credential`` is the token sent to the tool; by default the one this agent received.
    """
    return Step(tool, operation, resource_ref, idempotency_key, credential)


# --- claims --------------------------------------------------------------------------------


@guard.fail_open()
def claim(status: ClaimStatus, subject: tuple[str, str | None] | Step | None = None, *,
          reason_code: str | None = None, claimed_effects: Iterable[Mapping[str, Any]] = ()) -> None:  # fmt: skip
    """What this agent says happened. Not checked against the tool: ChainSight records both."""
    client, ctx = _get(), ctx_mod.current()
    if client is None:
        return
    if status not in ("running", "completed", "failed", "indeterminate"):
        raise ValueError(f"unknown claim status {status!r}")
    if ctx is None:
        guard.warn_once("claim-no-context", "chainsight: claim() outside a run or served hop is not recorded")
        return
    if isinstance(subject, Step):
        subject = ("step", subject.step_id)
    if subject is None:
        subject = ("step", ctx.step_id) if ctx.step_id else ("hop", ctx.hop_id) if ctx.hop_id else ("run", None)
    kind, sid = subject
    if kind == "run":
        sid, span, parent = ctx.trace_id, ctx.root_span_id or ctx.hop_id or ctx.span_id, None
    elif kind == "hop":
        sid = sid or ctx.hop_id
        span, parent = sid, None
    elif kind == "step":
        span, parent = sid, ctx.hop_id or ctx.root_span_id
    else:
        raise ValueError(f"unknown claim subject {kind!r}")
    if not (ids.is_trace_id(sid) if kind == "run" else ids.is_span_id(sid)):
        raise ValueError(f"no {kind} to claim about here")
    effects = []
    for e in claimed_effects:
        effects.append({"tool": limits.name(e["tool"], "tool"), "operation": limits.operation(e["operation"]),
                        "resource_ref": limits.resource_ref(e.get("resource_ref"))})  # fmt: skip
    client.emit("claim.reported", trace_id=ctx.trace_id, span_id=span, parent=parent, data={
        "subject": {"type": kind, "id": sid}, "status": status,
        "reason_code": _clean_reason(reason_code), "claimed_effects": effects[:64],
    })  # fmt: skip
    if kind == "hop" and sid:
        client.note_hop_claim(sid, status)


def last_hop_claim() -> str | None:
    """The status last claimed about the hop being served (for adapters)."""
    client, ctx = _get(), ctx_mod.current()
    return client.last_hop_claim(ctx.hop_id) if client and ctx and ctx.hop_id else None


def _clean_reason(value: str | None) -> str | None:
    try:
        return limits.reason_code(value)
    except ValueError as exc:
        guard.report("claim.reason_code", exc)  # optional field: dropped, the claim is still sent
        return None


# --- outbound HTTP -------------------------------------------------------------------------


def headers() -> dict[str, str]:
    """``traceparent`` and ``baggage`` for a call made now: inside a step they name the step and attempt."""
    try:
        ctx = ctx_mod.current()
        if ctx is None or _get() is None:
            return {}
        attempt = ctx.attempt if ctx.step_id else None
        client = _get()
        assert client is not None
        return ctx_mod.http_headers(ctx.trace_id, ctx.span_id, list(ctx.chain), _principal(client, ctx),
                                    ctx.principal_alias, attempt)  # fmt: skip
    except Exception as exc:
        guard.report("headers", exc)
        return {}


def _request_hook(only_hosts: frozenset[str] | None) -> Callable[[httpx.Request], None]:
    def hook(request: httpx.Request) -> None:
        if only_hosts is not None and request.url.host not in only_hosts:
            return  # e.g. an LLM API: no ChainSight context leaves for hosts that are not tools or agents
        for k, v in headers().items():
            request.headers[k] = v

    return hook


def _on_response(response: httpx.Response) -> None:
    ctx = ctx_mod.current()
    if ctx is None or ctx.step_id is None:
        return
    attempt = _current_attempt.get()
    if attempt is not None and attempt.step.step_id == ctx.step_id:
        attempt.http_status = response.status_code


async def _on_response_async(response: httpx.Response) -> None:
    _on_response(response)


def _hosts(only_hosts: Iterable[str] | None) -> frozenset[str] | None:
    return frozenset(only_hosts) if only_hosts is not None else None


def http_client(*, only_hosts: Iterable[str] | None = None, **kwargs: Any) -> httpx.Client:
    """An ``httpx.Client`` that adds ChainSight context to requests and notes the step's HTTP status.

    ``traceparent``/``baggage`` carry the trace id, agent chain and pseudonymous principal; pass
    ``only_hosts`` to send them only to your agents and tools when the same client also calls other APIs.
    """
    hooks = kwargs.pop("event_hooks", {}) or {}
    on_request = _request_hook(_hosts(only_hosts))
    return httpx.Client(event_hooks={"request": [*hooks.get("request", []), on_request],
                                     "response": [*hooks.get("response", []), _on_response]}, **kwargs)  # fmt: skip


def async_http_client(*, only_hosts: Iterable[str] | None = None, **kwargs: Any) -> httpx.AsyncClient:
    hooks = kwargs.pop("event_hooks", {}) or {}
    on_request = _request_hook(_hosts(only_hosts))

    async def on_request_async(request: httpx.Request) -> None:
        on_request(request)

    return httpx.AsyncClient(event_hooks={"request": [*hooks.get("request", []), on_request_async],
                                          "response": [*hooks.get("response", []), _on_response_async]},
                             **kwargs)  # fmt: skip
