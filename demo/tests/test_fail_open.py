"""The demo's users get the same answers with ChainSight off or down (ADR-0002, WS4-11). Needs no server."""

import socket

import pytest

from chainsight_demo.__main__ import play, services
from chainsight_demo.config import PORTS
from chainsight_demo.scenarios import SCENARIOS

ANSWERS = {
    "S1": ("completed", "Order 42 is refunded."),
    "S2": ("completed", "Order 57 is refunded."),
    "S3": ("completed", "Order 61 is refunded."),
    "S4": ("completed", "Order 73 is refunded."),
    "S5": ("indeterminate", "The refund of order 80 timed out. Please check the order."),
    "S6": ("completed", "Order 19 is paid."),
    "S7": ("completed", "Order 12 is refunded."),
}


@pytest.mark.parametrize("chainsight", ["off", "unreachable"])
def test_answers_do_not_depend_on_chainsight(chainsight: str, monkeypatch: pytest.MonkeyPatch) -> None:
    sockets = [socket.create_server(("127.0.0.1", 0)) for _ in range(len(PORTS) + 1)]
    ports = [s.getsockname()[1] for s in sockets]
    for s in sockets:
        s.close()
    for service, port in zip(PORTS, ports, strict=False):
        monkeypatch.setenv(f"DEMO_{service.upper().replace('-', '_')}_URL", f"http://127.0.0.1:{port}")
    for name in ("DEMO_AGENT_KEY", "DEMO_TOOL_KEY", "CHAINSIGHT_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    if chainsight == "unreachable":
        monkeypatch.setenv("CHAINSIGHT_INGEST_URL", f"http://127.0.0.1:{ports[-1]}")  # nothing listens here
        monkeypatch.setenv("DEMO_AGENT_KEY", "csk_agent_none")
        monkeypatch.setenv("DEMO_TOOL_KEY", "csk_tool_none")
    with services():
        runs = {name: play(scenario) for name, scenario in SCENARIOS.items()}
    assert {name: (r["status"], r["reply"]) for name, r in runs.items()} == ANSWERS
    recorded = {r["trace_id"] is not None for r in runs.values()}
    assert recorded == {chainsight == "unreachable"}  # the SDK was off, or on and failing
