"""Fail-open chaos test (testing-strategy §4, ADR-0002): a ChainSight outage never changes a run.

S1, S2 and S4 run with the SDK disabled (the baseline), then with ingest (a) unreachable, (b) slow and (c)
answering 5xx, and with a malformed config. The agents' and the tool's results, and the user's exceptions, must
equal the baseline, and the instrumented runs must not be noticeably slower. When ingest comes back, the events
dropped meanwhile are reported in X-ChainSight-Dropped (the server records that as a telemetry gap; covered by the
server's ingest tests).
"""

import asyncio
import threading
import time
from dataclasses import replace

import httpx
import pytest

import chainsight as cs
import chainsight.tool as cst
from chainsight import agent as agent_mod
from chainsight import tool as tool_mod

from .fake_ingest import FakeIngest
from .scenarios import play

SCENARIOS = ("S1", "S2", "S4")


def unreachable(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("connection refused")


def slow(request: httpx.Request) -> httpx.Response:
    time.sleep(1.0)  # far slower than any call in the scenario
    return httpx.Response(503)


def failing(request: httpx.Request) -> httpx.Response:
    return httpx.Response(500)


def malformed(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/v1/sdk/config":
        return httpx.Response(200, content=b"{not json")
    return httpx.Response(202, json={"accepted": 0})


def start(handler) -> None:
    transport = httpx.MockTransport(handler)
    cs.init(api_key="csk_agent_x", agent="support-agent", ingest_url="http://ingest", transport=transport)
    cst.init(api_key="csk_tool_x", tool="orders-db", ingest_url="http://ingest", transport=transport)


def stop() -> float:
    """Shut both SDKs down; return how long that took (an exiting process waits this long at most)."""
    t0 = time.perf_counter()
    cs.shutdown()
    cst.shutdown()
    return time.perf_counter() - t0


async def timed(name: str, runs: int = 3) -> tuple[dict, float]:
    """The result, and the best of ``runs`` timings (one sample is too noisy on a shared CI runner)."""
    best, result = float("inf"), {}
    for _ in range(runs):
        t0 = time.perf_counter()
        result = await play(name)
        best = min(best, time.perf_counter() - t0)
    return result, best


@pytest.fixture(autouse=True)
def lenient(monkeypatch):
    monkeypatch.delenv("CHAINSIGHT_STRICT", raising=False)  # outages are logged, never raised
    yield
    stop()


@pytest.mark.parametrize("name", SCENARIOS)
@pytest.mark.parametrize("ingest", [unreachable, slow, failing, malformed], ids=lambda f: f.__name__)
async def test_an_outage_never_changes_a_run(name, ingest):
    cs.init(agent="support-agent", disabled=True)
    cst.init(tool="orders-db", disabled=True)
    baseline, base_s = await timed(name)
    stop()
    threads = threading.active_count()

    start(ingest)
    await play(name)  # warm-up: imports and first-call costs are not the SDK's per-call overhead
    result, chaos_s = await timed(name)

    assert result == baseline
    assert chaos_s < base_s + 0.25, f"instrumented run took {chaos_s:.3f}s vs {base_s:.3f}s"
    # Shutdown is bounded even with a slow ingest: two exporters, each a 2 s flush ceiling and a 0.5 s join.
    assert stop() < 6.0
    deadline = time.monotonic() + 2
    while threading.active_count() > threads and time.monotonic() < deadline:  # noqa: ASYNC110 (polls threads)
        await asyncio.sleep(0.05)  # a worker stuck in a 1 s slow request finishes it, then exits
    assert threading.active_count() <= threads, [t.name for t in threading.enumerate()]


async def test_the_drop_count_is_reported_when_ingest_returns():
    fake = FakeIngest(config_status=503)
    cs.init(api_key="csk_agent_x", agent="support-agent", ingest_url="http://ingest", transport=fake.transport())
    exporter = agent_mod._client.exporter
    exporter.cfg = replace(exporter.cfg, queue_max=10)  # a small queue, so the outage overflows it
    cst.init(tool="orders-db", disabled=True)
    for name in SCENARIOS:
        await play(name)
    dropped = exporter.dropped
    assert dropped > 0
    fake.config_status = 200  # ingest is back
    deadline = time.monotonic() + 5
    while not fake.events and time.monotonic() < deadline:
        exporter._config_next = 0  # skip the backoff wait (the worker may have just set a new one)
        cs.flush(0.5)
    assert cs.flush(3)
    assert fake.requests[-1].headers["x-chainsight-dropped"] == str(dropped)
    assert len(fake.events) == 10 and exporter.dropped == 0
    assert tool_mod._client is not None
