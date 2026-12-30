"""The tool surface (sdk-design §3.2): ``import chainsight.tool as cst``.

A tool reports what it saw and did for each call (``tool.report``): who called with which chain, the
credential it received (described, never sent), its own authorization decision and the effect on the record.
It never blocks or changes a call (ADR-0002). Only operations declared with ``@cst.operation`` are reported,
so health checks and other routes stay out of the record.
"""

import contextlib
import functools
import hashlib
import inspect
import json
import os
import random
import threading
import time
from collections.abc import Callable, Iterable, Mapping
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx

from . import __version__
from .core import config as config_mod
from .core import context as ctx_mod
from .core import guard, ids, limits
from .core.credential import Registry, View
from .core.credential import absent as _absent
from .core.emitter import Emitter
from .core.exporter import Exporter
from .core.fingerprint import PendingKeyHash
from .core.fingerprint import digest as fp_digest

EffectKind = Literal["none", "created", "updated", "deleted"]
_EFFECTS = ("none", "created", "updated", "deleted")


@dataclass(frozen=True)
class Operation:
    name: str
    requires: tuple[str, ...]
    effect: EffectKind
    idempotent: bool
    resource_pattern: str | None


_operations: dict[str, Operation] = {}
_ops_lock = threading.Lock()


@dataclass
class Invocation:
    """One call to the tool. Mutated by ``decide``/``effect`` while the handler runs."""

    invocation_id: str
    received: ctx_mod.Received | None
    view: View
    received_at: str
    t0: float
    idempotency_key_hash: Any  # PendingKeyHash, keyed when sent (the agent sends the same value)
    operation: Operation | None = None
    decision: dict[str, Any] | None = None
    effect: dict[str, Any] | None = None
    replayed: bool = False
    reported: bool = field(default=False, repr=False)


_current: ContextVar[Invocation | None] = ContextVar("chainsight_invocation", default=None)
# With the SDK off or not initialised a call keeps only its credential, so inbound_scopes() answers the same
# either way (fail-open) while the call path stays a near no-op; the scopes are read only when asked for.
_untracked: ContextVar[str | None] = ContextVar("chainsight_untracked_credential", default=None)
_UNTRACKED = Registry()


class _Tool:
    def __init__(self, emitter: Emitter, exporter: Exporter | None, version: str) -> None:
        self.emitter = emitter
        self.exporter = exporter
        self.version = version
        self.registry = Registry()
        self._manifest_sent: str | None = None
        self._manifest_next = 0.0
        self._manifest_wait = 0.0

    def publish_manifest(self, http: httpx.Client) -> bool:
        """PUT /v1/tools/{tool}/manifest when the declared operations change. True when nothing is left to do."""
        with _ops_lock:
            ops = sorted(_operations.values(), key=lambda o: o.name)
        if not ops:
            return False  # nothing declared yet: try again next cycle
        body = {
            "tool": self.emitter.name,
            "version": self.version,
            "operations": [{"name": o.name, "required_scopes": list(o.requires), "effect": o.effect,
                            "idempotent": o.idempotent, "resource_pattern": o.resource_pattern} for o in ops],
        }  # fmt: skip
        key = json.dumps(body, sort_keys=True)
        if key == self._manifest_sent or time.monotonic() < self._manifest_next:
            return False
        try:
            r = http.put(f"/v1/tools/{self.emitter.name}/manifest", json=body)
        except httpx.TransportError:
            self._back_off(None)
            return False
        if r.status_code == 200:
            self._manifest_sent, self._manifest_wait = key, 0.0
            return False  # keep watching: operations declared later publish again
        if r.status_code == 429 or r.status_code >= 500:
            self._back_off(r.headers.get("Retry-After"))
            return False
        guard.warn_once("manifest", "chainsight: publishing the %s manifest answered %s (a tool key bound to "
                        "this tool is needed); not retried", self.emitter.name, r.status_code)  # fmt: skip
        return True

    def _back_off(self, retry_after: str | None) -> None:
        """At most 6 manifest calls a minute per key (ingest-api §10): wait 10 s, doubling to 5 min."""
        self._manifest_wait = min(300.0, max(10.0, self._manifest_wait * 2))
        wait = random.uniform(self._manifest_wait / 2, self._manifest_wait)
        with contextlib.suppress(ValueError):
            wait = max(wait, float(retry_after)) if retry_after else wait
        self._manifest_next = time.monotonic() + min(wait, 300.0)


_client: _Tool | None = None


def _get() -> _Tool | None:
    client = _client
    return client if client is not None and client.emitter.enabled else None


# --- setup ---------------------------------------------------------------------------------


@guard.fail_open()
def init(api_key: str | None = None, tool: str | None = None, ingest_url: str | None = None, *,
         version: str = "unversioned", disabled: bool | None = None,
         transport: httpx.BaseTransport | None = None) -> None:  # fmt: skip
    """Configure this process as one tool. The manifest is published in the background."""
    global _client
    cfg = config_mod.load(api_key, ingest_url, disabled)
    name = tool or os.environ.get("CHAINSIGHT_TOOL")
    if name is None:
        raise ValueError("init needs tool= or CHAINSIGHT_TOOL")
    version = limits.printable(version, 32) or "unversioned"
    shutdown()
    if cfg.disabled:
        _client = _Tool(Emitter("tool", name, None), None, version)
        return
    if not cfg.api_key:
        raise ValueError("init needs api_key= or CHAINSIGHT_API_KEY")
    if not cfg.api_key.startswith("csk_tool_"):
        guard.warn_once("tool-key", "chainsight: the tool SDK needs a tool key (csk_tool_...) bound to %s", name)
    exporter = Exporter(cfg, f"chainsight-python/{__version__}", transport=transport)
    _client = _Tool(Emitter("tool", name, exporter), exporter, version)
    exporter.add_task(_client.publish_manifest)


@guard.fail_open(default=False)
def flush(timeout: float = 5.0) -> bool:
    client = _get()
    return client.exporter.flush(timeout) if client and client.exporter else True


@guard.fail_open()
def shutdown() -> None:
    global _client
    client, _client = _client, None
    if client is not None and client.exporter is not None:
        client.exporter.shutdown()


# --- declaring operations ------------------------------------------------------------------


def operation(name: str, requires: Iterable[str] = (), effect: EffectKind = "none", idempotent: bool = False,
              resource_pattern: str | None = None) -> Callable[[Callable[..., Any]], Callable[..., Any]]:  # fmt: skip
    """Declare an operation: the scopes it needs, what it changes, whether replays are safe.

    Put it under the framework's route decorator. It feeds the manifest and names the operation on the report;
    the function's signature is kept, so frameworks still see its parameters.
    """
    op: Operation | None = None
    try:
        if effect not in _EFFECTS:
            raise ValueError(f"effect must be one of {_EFFECTS}")
        op = Operation(limits.operation(name), tuple(limits.scopes(list(requires))[:32]), effect, bool(idempotent),
                       limits.printable(resource_pattern))  # fmt: skip
        with _ops_lock:
            _operations[op.name] = op
    except Exception as exc:
        guard.report("operation", exc)

    def wrap(fn: Callable[..., Any]) -> Callable[..., Any]:
        if op is None:
            return fn
        if inspect.iscoroutinefunction(fn):

            @functools.wraps(fn)
            async def async_handler(*args: Any, **kwargs: Any) -> Any:
                _name_operation(op)
                return await fn(*args, **kwargs)

            async_handler.__chainsight_op__ = op  # type: ignore[attr-defined]
            return async_handler

        @functools.wraps(fn)
        def handler(*args: Any, **kwargs: Any) -> Any:
            _name_operation(op)
            return fn(*args, **kwargs)

        handler.__chainsight_op__ = op  # type: ignore[attr-defined]
        return handler

    return wrap


def _name_operation(op: Operation) -> None:
    inv = _current.get()
    if inv is not None:
        inv.operation = op


# --- inside a handler ----------------------------------------------------------------------


@guard.fail_open()
def decide(allowed: bool, reason_code: str | None = None, missing_scopes: Iterable[str] = ()) -> None:
    """Record the tool's own authorization decision for the current call."""
    inv = _current.get()
    if inv is None:
        return
    inv.decision = {"result": "allowed" if allowed else "denied", "reason_code": limits.reason_code(reason_code),
                    "missing_scopes": limits.scopes(list(missing_scopes))}  # fmt: skip


@guard.fail_open()
def effect(kind: EffectKind, resource_ref: str | None = None, version_before: int | None = None,
           version_after: int | None = None, *, digest_of: Any = None) -> None:  # fmt: skip
    """Record what changed. ``digest_of`` is hashed here (SHA-256 of canonical JSON); only the digest is sent."""
    inv = _current.get()
    if inv is None:
        return
    if kind not in _EFFECTS:
        raise ValueError(f"effect kind must be one of {_EFFECTS}")
    for v in (version_before, version_after):
        if v is not None and (isinstance(v, bool) or not isinstance(v, int) or v < 0):
            raise ValueError("versions are non-negative integers")
    inv.effect = {"kind": kind, "resource_ref": limits.resource_ref(resource_ref), "version_before": version_before,
                  "version_after": version_after,
                  "digest_after": digest(digest_of) if digest_of is not None else None}  # fmt: skip


@guard.fail_open()
def replayed(value: bool = True) -> None:
    """Mark the current call as an idempotent replay (the tool returned a stored result, changing nothing)."""
    inv = _current.get()
    if inv is not None:
        inv.replayed = bool(value)


def inbound_scopes() -> list[str]:
    """Scopes of the credential this call carried, from its unverified JWT (demo convenience, not authorization)."""
    inv = _current.get()
    if inv is not None:
        return list(inv.view.scopes)
    credential = _untracked.get()
    return list(_UNTRACKED.view(credential).scopes) if credential else []


def digest(record: Any) -> str:
    """``sha256:`` + hex of canonical JSON: sorted keys, no whitespace, UTF-8."""
    canonical = json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()


# --- one invocation ------------------------------------------------------------------------


class invocation:
    """Report one call. ASGIMiddleware uses it; use it directly for other servers.

    ``status`` (the HTTP status, if any) fills the decision and outcome when the handler did not call
    ``decide``; an exception counts as a failure.
    """

    def __init__(self, headers: Any = None, *, credential: str | None = None, operation: str | None = None) -> None:
        self._args = (headers, credential, operation)
        self.inv: Invocation | None = None
        self.status: int | None = None
        self.endpoint: Any = None  # the routed handler (ASGI scope["endpoint"]), for calls refused before it ran
        self._token: Any = None
        self._untracked_token: Any = None

    def __enter__(self) -> "invocation":
        try:
            self._begin()
        except Exception as exc:
            guard.report("invocation", exc)
        return self

    def __exit__(self, exc_type, exc, tb) -> Literal[False]:
        try:
            if self._token is not None:
                try:
                    _current.reset(self._token)
                except ValueError:
                    _current.set(None)
            if self._untracked_token is not None:
                try:
                    _untracked.reset(self._untracked_token)
                except ValueError:
                    _untracked.set(None)
            self._report(exc)
        except Exception as error:
            guard.report("invocation", error)
        return False

    async def __aenter__(self) -> "invocation":
        return self.__enter__()

    async def __aexit__(self, exc_type, exc, tb) -> Literal[False]:
        return self.__exit__(exc_type, exc, tb)

    def _begin(self) -> None:
        client = _get()
        headers, credential, op_name = self._args
        if credential is None:
            credential = _bearer(headers)
        if client is None:
            self._untracked_token = _untracked.set(credential)
            return
        received = ctx_mod.parse_http(headers) if headers is not None else None
        key = _header(headers, "idempotency-key")
        view = client.registry.view(credential) if credential else _absent()
        self.inv = Invocation(ids.span_id(), received, view, ids.timestamp(), time.perf_counter(),
                              PendingKeyHash(fp_digest(key)) if key else None)  # fmt: skip
        if op_name is not None:
            with _ops_lock:
                self.inv.operation = _operations.get(op_name) or Operation(limits.operation(op_name), (), "none",
                                                                           False, None)  # fmt: skip
        self._token = _current.set(self.inv)

    def _report(self, exc: BaseException | None) -> None:
        client, inv = _get(), self.inv
        if inv is not None and inv.operation is None:
            # Refused before the handler body ran (an auth dependency, validation): name it from the route.
            inv.operation = getattr(self.endpoint, "__chainsight_op__", None)
        if client is None or inv is None or inv.reported or inv.operation is None:
            return
        inv.reported = True
        op = inv.operation
        # Once the response has started, its status is what the caller got: an error after that (the client
        # went away mid-body) does not turn a success into a failure.
        status = self.status if self.status is not None else (500 if exc is not None else None)
        if self.status is not None:
            exc = None
        missing_default = []
        if inv.view.scope_source != "unknown":  # scopes known: name what the operation needs and the call lacked
            missing_default = [s for s in op.requires if not _held(s, inv.view.scopes)]
        if inv.decision is not None:
            decision = inv.decision
        elif status is not None and status in (401, 403):
            decision = {"result": "denied", "reason_code": "missing_scope" if missing_default else None,
                        "missing_scopes": missing_default}  # fmt: skip
        elif status is not None and status >= 500:
            decision = {"result": "allowed", "reason_code": "unspecified", "missing_scopes": []}
        else:
            decision = {"result": "allowed", "reason_code": None, "missing_scopes": []}
        if decision["result"] == "denied":
            outcome = "denied"
        elif exc is None and (status is None or status < 400):
            outcome = "succeeded"
        else:
            outcome = "failed"
        changed = outcome == "succeeded" and not inv.replayed  # a replay returns a stored result, changing nothing
        eff = inv.effect or {"kind": op.effect if changed else "none", "resource_ref": None,
                             "version_before": None, "version_after": None, "digest_after": None}  # fmt: skip
        r = inv.received
        kind = client.registry.classify(inv.view, inbound=None, receiver=client.emitter.name)
        client.emitter.emit("tool.report", trace_id=r.trace_id if r else None, span_id=inv.invocation_id,
                            parent_span_id=r.parent_span_id if r else None, data={
            "invocation_id": inv.invocation_id,
            "step_id": r.parent_span_id if r else None,
            "attempt": r.attempt if r else 1,
            "operation": op.name,
            "caller": {"agent": r.chain[-1], "chain": list(r.chain)} if r else {"agent": None, "chain": []},
            "context": "present" if r else "missing",
            "credential": inv.view.event(kind),
            "received_at": inv.received_at,
            "decision": {**decision, "required_scopes": list(op.requires)},
            "outcome": outcome,
            "effect": eff,
            "idempotency": {"key_hash": inv.idempotency_key_hash, "replayed": inv.replayed},
            "duration_ms": max(0, int((time.perf_counter() - inv.t0) * 1000)),
        })  # fmt: skip


class ASGIMiddleware:
    """``app.add_middleware(cst.ASGIMiddleware)``: one ``tool.report`` per call to a declared operation."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        if _get() is None:  # off: keep only the credential, for inbound_scopes()
            try:
                token = _untracked.set(_bearer(scope.get("headers") or []))
            except Exception:
                token = None
            try:
                await self.app(scope, receive, send)
            finally:
                if token is not None:
                    _untracked.reset(token)
            return
        call = invocation(scope.get("headers") or [])

        async def send_wrapper(message: dict[str, Any]) -> None:
            if message.get("type") == "http.response.start" and call.status is None:
                call.status = message.get("status")
            await send(message)

        async with call:
            try:
                await self.app(scope, receive, send_wrapper)
            finally:
                call.endpoint = scope.get("endpoint")  # Starlette's router sets it on this scope


# --- helpers -------------------------------------------------------------------------------


def _header(headers: Any, name: str) -> str | None:
    if headers is None:
        return None
    try:
        return ctx_mod._get(headers, name)
    except Exception:
        return None


def _bearer(headers: Any) -> str | None:
    value = _header(headers, "authorization")
    if not value:
        return None
    scheme, _, token = value.strip().partition(" ")
    if scheme.lower() == "bearer":
        return token.strip() or None  # a bare "Bearer" carries no credential
    return value.strip()


def _held(scope: str, scopes: Iterable[str]) -> bool:
    """Exact match, or a held ``prefix:*`` covering the scope (as the server's findings rules read it)."""
    return any(h == scope or (h.endswith(":*") and scope.startswith(h[:-1])) for h in scopes)


def declared(name: str) -> Mapping[str, Any] | None:
    """The declared operation, for tests and debugging."""
    with _ops_lock:
        op = _operations.get(name)
    return None if op is None else {"name": op.name, "requires": list(op.requires), "effect": op.effect}
