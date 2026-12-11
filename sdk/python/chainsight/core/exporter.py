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
import random
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx

from . import guard
from .config import Config
from .fingerprint import Salt, resolve

MAX_BATCH_EVENTS = 500
MAX_BATCH_BYTES = 512 * 1024
MAX_EVENT_BYTES = 16 * 1024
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
        self._queue: deque[dict[str, Any]] = deque()
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._idle = threading.Condition(self._lock)
        self._in_flight = 0
        self.dropped = 0  # events lost since the last accepted batch
        self.server: ServerConfig | None = None
        self._config_wait = 0.0
        self._config_next = 0.0
        self._sleep = sleep or self._stop.wait
        self._http = httpx.Client(
            base_url=cfg.ingest_url,
            timeout=httpx.Timeout(cfg.timeout_s, connect=min(2.0, cfg.timeout_s)),
            headers={"Authorization": f"Bearer {cfg.api_key}", "User-Agent": user_agent},
            transport=transport,
        )
        self._thread = threading.Thread(target=self._run, name="chainsight-exporter", daemon=True)
        self._thread.start()
        atexit.register(self.shutdown)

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
                self._drain()
            except Exception as exc:  # never let the thread die
                guard.warn_once("exporter", "chainsight: export failed: %s: %s", type(exc).__name__, exc)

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
        bodies: list[bytes] = []
        for e in batch:
            raw = json.dumps(resolve(e, self.server.salt), separators=(",", ":")).encode()
            if len(raw) > self.server.max_event_bytes:
                guard.warn_once("event-size", "chainsight: a %s event over %d bytes was dropped",
                                e.get("type"), self.server.max_event_bytes)  # fmt: skip
                with self._lock:
                    self.dropped += 1
                continue
            bodies.append(raw)
        for chunk in self._chunks(bodies):
            self._send(chunk)

    def _chunks(self, bodies: list[bytes]):
        """Split so every gzip body stays under the byte cap."""
        pending = [bodies] if bodies else []
        while pending:
            part = pending.pop(0)
            payload = gzip.compress(b'{"events":[' + b",".join(part) + b"]}")
            if len(payload) <= self.server.max_batch_bytes or len(part) == 1:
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
                    with self._lock:
                        self.dropped -= dropped
                    self._log_rejected(r)
                    return
                if r.status_code != 429 and r.status_code < 500:
                    # 400, 401, 403, 413: resending the same batch cannot succeed (ingest-api §5)
                    guard.warn_once(f"status-{r.status_code}", "chainsight: ingest answered %s; batch dropped",
                                    r.status_code)  # fmt: skip
                    with self._lock:
                        self.dropped += count
                    return
                retry_after = _retry_after(r.headers.get("Retry-After"))
            except httpx.HTTPError as exc:
                guard.warn_once("network", "chainsight: ingest unreachable (%s); retrying", type(exc).__name__)
            if attempt == MAX_ATTEMPTS or self._stop.is_set():
                break
            backoff = random.uniform(0, min(BACKOFF_CAP_S, BACKOFF_BASE_S * 2 ** (attempt - 1)))
            self._sleep(min(BACKOFF_CAP_S, max(backoff, retry_after or 0.0)))
        with self._lock:  # gave up: the events are lost, which the next batch reports as a gap
            self.dropped += count

    def _log_rejected(self, r: httpx.Response) -> None:
        try:
            rejected = r.json().get("rejected") or []
        except ValueError:
            return
        for item in rejected:
            reason = str(item.get("reason", ""))
            guard.warn_once("rejected:" + reason.split(":")[0], "chainsight: ingest rejected an event: %s", reason)


def _parse_config(body: dict[str, Any]) -> ServerConfig:
    limits = body.get("limits") or {}
    return ServerConfig(
        project=str(body.get("project", "")),
        salt=Salt(base64.b64decode(body["fingerprint_salt"]), int(body["salt_epoch"])),
        max_batch_events=min(MAX_BATCH_EVENTS, int(limits.get("max_batch_events", MAX_BATCH_EVENTS))),
        max_batch_bytes=min(MAX_BATCH_BYTES, int(limits.get("max_batch_bytes_gzip", MAX_BATCH_BYTES))),
        max_event_bytes=min(MAX_EVENT_BYTES, int(limits.get("max_event_bytes", MAX_EVENT_BYTES))),
    )


def _retry_after(value: str | None) -> float | None:
    try:
        return max(0.0, float(value)) if value else None
    except ValueError:
        return None
