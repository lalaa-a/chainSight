"""Background export of events (sdk-design §6.4, ingest-api §5 and §7).

The hot path only appends to a bounded in-memory queue. One daemon thread fetches ``GET /v1/sdk/config``
(the fingerprint salt), then flushes every interval or when the batch threshold is reached: it resolves the
fingerprint placeholders, gzips at most 500 events and 512 KB per request, and retries network errors, 429
and 5xx with full-jitter backoff. When the queue is full the oldest event is dropped and counted; the count
goes out in ``X-ChainSight-Dropped`` and is reset when a batch is accepted. Nothing here raises into user code.
"""

import atexit
import base64
import gzip
import json
import os
import random
import threading
import time
import weakref
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx

from . import guard
from .config import Config
from .fingerprint import Salt, resolve

MAX_BATCH_EVENTS = 500
MAX_BATCH_BYTES = 512 * 1024
MAX_EVENT_BYTES = 16 * 1024
MAX_RAW_BATCH_BYTES = 3 * 1024 * 1024  # the server refuses over 4 MB once decompressed (ingest-api §5)
BACKOFF_BASE_S = 0.5
BACKOFF_CAP_S = 30.0
MAX_ATTEMPTS = 6
SHUTDOWN_CEILING_S = 2.0
CONFIG_RETRY_CAP_S = 60.0


@dataclass(frozen=True)
class ServerConfig:
    project: str
    salt: Salt
    max_batch_events: int
    max_batch_bytes: int
    max_event_bytes: int


class Exporter:
    def __init__(self, cfg: Config, user_agent: str, *, transport: httpx.BaseTransport | None = None,
                 sleep: Callable[[float], None] | None = None) -> None:  # fmt: skip
        self.cfg = cfg
        self._user_agent, self._transport, self._sleep_fn = user_agent, transport, sleep
        url = urlsplit(cfg.ingest_url)
        if url.scheme != "https" and url.hostname not in ("localhost", "127.0.0.1", "::1"):
            guard.warn_once("plain-http", "chainsight: sending the API key over plain HTTP to %s", url.hostname)
        self._start()
        _live.add(self)
        atexit.register(self.shutdown)

    def _start(self) -> None:
        cfg = self.cfg
        self._queue: deque[dict[str, Any]] = deque()
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._idle = threading.Condition(self._lock)
        self._in_flight = 0
        self._tasks: list[Callable[[httpx.Client], bool]] = []
        self._unsent = 0  # events of the batch in hand not yet sent, counted as dropped on failure
        self.dropped = 0  # events lost since the last accepted batch
        self.server: ServerConfig | None = None
        self._config_wait = 0.0
        self._config_next = 0.0
        self._sleep = self._sleep_fn or self._stop.wait
        self._http = httpx.Client(
            base_url=cfg.ingest_url,
            timeout=httpx.Timeout(cfg.timeout_s, connect=min(2.0, cfg.timeout_s)),
            headers={"Authorization": f"Bearer {cfg.api_key or ''}", "User-Agent": self._user_agent},
            transport=self._transport,
        )
        self._thread = threading.Thread(target=self._run, name="chainsight-exporter", daemon=True)
        self._thread.start()

    def _after_fork(self) -> None:
        """In a forked child the thread is gone and the locks may be held: start afresh.

        The parent's queued events stay with the parent. The salt is kept (same project).
        """
        server, tasks, self.server = self.server, list(self._tasks), None
        self._start()
        self.server, self._tasks = server, tasks  # e.g. the tool manifest keeps being published

    # --- hot path ------------------------------------------------------------------------

    def enqueue(self, event: dict[str, Any]) -> None:
        with self._lock:
            if len(self._queue) >= self.cfg.queue_max:
                self._queue.popleft()
                self.dropped += 1
            self._queue.append(event)
            size = len(self._queue)
        if size >= self.cfg.flush_batch:
            self._wake.set()

    # --- control -------------------------------------------------------------------------

    def flush(self, timeout: float = 5.0) -> bool:
        """Send what is queued now; True when the queue emptied within ``timeout``."""
        deadline = time.monotonic() + timeout
        self._wake.set()
        with self._idle:
            while self._queue or self._in_flight:
                left = deadline - time.monotonic()
                if left <= 0 or self._stop.is_set() or not self._thread.is_alive():
                    return False
                self._idle.wait(min(left, 0.05))
                self._wake.set()
        return True

    def shutdown(self, timeout: float = SHUTDOWN_CEILING_S) -> None:
        if self._stop.is_set():
            return
        try:
            self.flush(timeout)
        finally:
            self._stop.set()
            self._wake.set()
            self._thread.join(0.5)
            self._http.close()
            atexit.unregister(self.shutdown)

    # --- worker --------------------------------------------------------------------------

    def _run(self) -> None:
        while not self._stop.is_set():
            self._wake.wait(self.cfg.flush_interval_s)
            self._wake.clear()
            try:
                self._run_tasks()
                self._drain()
            except Exception as exc:  # never let the thread die
                guard.warn_once("exporter", "chainsight: export failed: %s: %s", type(exc).__name__, exc)

    def add_task(self, task: Callable[[httpx.Client], bool]) -> None:
        """Run ``task(http)`` on the export thread each cycle until it returns True (e.g. the tool manifest)."""
        with self._lock:
            self._tasks.append(task)
        self._wake.set()

    def _run_tasks(self) -> None:
        with self._lock:
            tasks = list(self._tasks)
        for task in tasks:
            try:
                done = task(self._http)
            except Exception as exc:
                guard.warn_once("task", "chainsight: background task failed: %s: %s", type(exc).__name__, exc)
                done = False
            if done:
                with self._lock:
                    if task in self._tasks:
                        self._tasks.remove(task)

    def _drain(self) -> None:
        while not self._stop.is_set():
            if self.server is None and not self._fetch_config():
                return
            with self._lock:
                if not self._queue:
                    self._idle.notify_all()
                    return
                n = min(len(self._queue), self.server.max_batch_events)
                batch = [self._queue.popleft() for _ in range(n)]
                self._in_flight = n
            try:
                self._send_all(batch)
            except Exception as exc:  # whatever is left of the batch is lost: count it
                guard.warn_once("export", "chainsight: export failed: %s: %s", type(exc).__name__, exc)
                with self._lock:
                    self.dropped += self._unsent
            finally:
                with self._lock:
                    self._in_flight = 0
                    self._idle.notify_all()

    def _fetch_config(self) -> bool:
        now = time.monotonic()
        if now < self._config_next:
            return False
        try:
            r = self._http.get("/v1/sdk/config")
            if r.status_code == 200:
                self.server = _parse_config(r.json())
                return True
            guard.warn_once("config", "chainsight: GET /v1/sdk/config answered %s; events wait", r.status_code)
        except Exception as exc:
            guard.warn_once("config", "chainsight: GET /v1/sdk/config failed (%s); events wait", type(exc).__name__)
        self._config_wait = min(CONFIG_RETRY_CAP_S, max(BACKOFF_BASE_S, self._config_wait * 2))
        self._config_next = now + random.uniform(0, self._config_wait)
        return False

    def _send_all(self, batch: list[dict[str, Any]]) -> None:
        assert self.server is not None
        self._unsent = len(batch)
        bodies: list[bytes] = []
        for e in batch:
            try:
                raw = json.dumps(resolve(e, self.server.salt), separators=(",", ":")).encode()
            except Exception as exc:
                guard.warn_once("serialise", "chainsight: an event could not be encoded and was dropped: %s", exc)
                raw = b""
            if not raw or len(raw) > self.server.max_event_bytes:
                guard.warn_once("event-size", "chainsight: a %s event over %d bytes was dropped",
                                e.get("type"), self.server.max_event_bytes)  # fmt: skip
                with self._lock:
                    self.dropped += 1
                continue
            self._unsent -= 1
            bodies.append(raw)
        self._unsent = len(bodies)
        for chunk in self._chunks(bodies):
            self._send(chunk)
            self._unsent -= chunk[0]

    def _chunks(self, bodies: list[bytes]):
        """Split so every gzip body stays under the byte cap."""
        pending = [bodies] if bodies else []
        while pending:
            part = pending.pop(0)
            raw = b'{"events":[' + b",".join(part) + b"]}"
            payload = gzip.compress(raw)
            fits = len(payload) <= self.server.max_batch_bytes and len(raw) <= MAX_RAW_BATCH_BYTES
            if fits or len(part) == 1:
                yield len(part), payload
            else:
                mid = len(part) // 2
                pending[:0] = [part[:mid], part[mid:]]

    def _send(self, chunk: tuple[int, bytes]) -> None:
        count, payload = chunk
        for attempt in range(1, MAX_ATTEMPTS + 1):
            with self._lock:
                dropped = self.dropped
            headers = {"Content-Type": "application/json", "Content-Encoding": "gzip"}
            if dropped:
                headers["X-ChainSight-Dropped"] = str(dropped)
            retry_after: float | None = None
            try:
                r = self._http.post("/v1/events", content=payload, headers=headers)
                if r.status_code < 300:
                    if self._stored_any(r, count):  # an all-rejected batch records no gap (ingest-api §5)
                        with self._lock:
                            self.dropped -= dropped
                    return
                if r.status_code != 429 and r.status_code < 500:
                    # 400, 401, 403, 413: resending the same batch cannot succeed (ingest-api §5)
                    guard.warn_once(f"status-{r.status_code}", "chainsight: ingest answered %s; batch dropped",
                                    r.status_code)  # fmt: skip
                    with self._lock:
                        self.dropped += count
                    return
                retry_after = _retry_after(r.headers.get("Retry-After"))
            except httpx.TransportError as exc:
                guard.warn_once("network", "chainsight: ingest unreachable (%s); retrying", type(exc).__name__)
            if attempt == MAX_ATTEMPTS or self._stop.is_set():
                break
            backoff = random.uniform(0, min(BACKOFF_CAP_S, BACKOFF_BASE_S * 2 ** (attempt - 1)))
            self._sleep(min(BACKOFF_CAP_S, max(backoff, retry_after or 0.0)))
        with self._lock:  # gave up: the events are lost, which the next batch reports as a gap
            self.dropped += count

    def _stored_any(self, r: httpx.Response, count: int) -> bool:
        """Log rejections; True unless every event in the batch was rejected."""
        try:
            body = r.json()
            rejected = body.get("rejected") or [] if isinstance(body, dict) else []
            for item in rejected:
                reason = str(item.get("reason", "")) if isinstance(item, dict) else ""
                guard.warn_once("rejected:" + reason.split(":")[0], "chainsight: ingest rejected an event: %s",
                                reason)  # fmt: skip
            return len(rejected) < count
        except Exception:
            return True


def _parse_config(body: dict[str, Any]) -> ServerConfig:
    limits = body.get("limits") or {}

    def limit(key: str, cap: int, floor: int) -> int:
        return max(floor, min(cap, int(limits.get(key, cap))))

    salt = base64.b64decode(body["fingerprint_salt"], validate=True)
    if len(salt) < 16:
        raise ValueError("fingerprint salt too short")
    return ServerConfig(
        project=str(body.get("project", "")),
        salt=Salt(salt, max(1, int(body["salt_epoch"]))),
        max_batch_events=limit("max_batch_events", MAX_BATCH_EVENTS, 1),
        max_batch_bytes=limit("max_batch_bytes_gzip", MAX_BATCH_BYTES, 1024),
        max_event_bytes=limit("max_event_bytes", MAX_EVENT_BYTES, 1024),
    )


def _retry_after(value: str | None) -> float | None:
    try:
        return max(0.0, float(value)) if value else None
    except ValueError:
        return None


_live: "weakref.WeakSet[Exporter]" = weakref.WeakSet()


def _restart_in_child() -> None:
    for exporter in list(_live):
        if not exporter._stop.is_set():
            exporter._after_fork()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_restart_in_child)
