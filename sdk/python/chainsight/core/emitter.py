"""Builds event envelopes (ingest-api §3) and hands them to the exporter.

One ``Emitter`` per configured surface: an agent process has one, a tool process has one. ``seq`` starts at 1
per emitter instance and increases by 1 for every event built, so a gap tells the server events were lost.
"""

import itertools
import os
import secrets
import threading
import weakref
from typing import Any, Literal, Protocol

from .. import __version__
from . import ids, limits

SDK = f"chainsight-python/{__version__}"
SCHEMA_VERSION = 1


class Sink(Protocol):
    def enqueue(self, event: dict[str, Any]) -> None: ...


class Emitter:
    def __init__(self, kind: Literal["agent", "tool"], name: str, sink: Sink | None) -> None:
        self.kind = kind
        self.name = limits.name(name, f"{kind} name")
        self.sink = sink
        self._renew()
        _live.add(self)

    def _renew(self) -> None:
        """A new instance (and seq from 1): at start and in a forked child, so workers never share one."""
        self.instance_id = f"{self.name[:40]}-{os.getpid()}-{secrets.token_hex(4)}"
        self._seq = itertools.count(1)
        self._lock = threading.Lock()

    @property
    def enabled(self) -> bool:
        return self.sink is not None

    def emit(self, type_: str, *, trace_id: str | None, span_id: str, parent_span_id: str | None,
             data: dict[str, Any]) -> dict[str, Any] | None:  # fmt: skip
        if self.sink is None:
            return None
        with self._lock:
            seq = next(self._seq)
        event = {
            "event_id": ids.event_id(),
            "schema_version": SCHEMA_VERSION,
            "type": type_,
            "trace_id": trace_id,
            "span_id": span_id,
            "parent_span_id": parent_span_id,
            "emitter": {"kind": self.kind, "name": self.name, "sdk": SDK, "instance_id": self.instance_id},
            "occurred_at": ids.timestamp(),
            "seq": seq,
            "data": data,
        }
        self.sink.enqueue(event)
        return event


_live: "weakref.WeakSet[Emitter]" = weakref.WeakSet()

if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=lambda: [e._renew() for e in list(_live)])
