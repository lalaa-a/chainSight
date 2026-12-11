"""Post scenario runs (findings-rules §7) to a running API with an agent key and a tool key.

Dev and test only: it reuses the test suite's event builders, so it needs the dev dependencies. No database
access, so it works against any stack, including Docker Compose:

    uv run python scripts/send_scenarios.py --api http://localhost:8000 \\
        --agent-key csk_agent_... --tool-key csk_tool_... S1-denied S3

Names: S1-denied (the refund stays denied), S1-retried (denied, then retried to success), S2 to S7.
Default: all of them. Prints one JSON line per run: {"name", "label", "trace_id"}. The tool key must be
bound to orders-db.
"""

import argparse
import json
import secrets
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests import events as ev
from tests.scenarios import SCENARIOS
from tests.test_projector import scenario

Events = list[dict[str, Any]]


def with_trace(events: Events, label: str | None = None) -> Events:
    """A copy of a run under a fresh trace id and fresh event ids."""
    trace = secrets.token_hex(16)
    invocations: dict[str, str] = {}  # a tool's invocation ids are unique, so each copy needs its own
    out = []
    for e in events:
        e = ev.clone(e, event_id=ev.uuid7(), trace_id=trace)
        if e["type"] == "tool.report":
            old = e["data"]["invocation_id"]
            e["data"]["invocation_id"] = e["span_id"] = invocations.setdefault(old, secrets.token_hex(8))
        if e["type"] == "claim.reported" and e["data"]["subject"]["type"] == "run":
            e["data"]["subject"]["id"] = trace
        if e["type"] == "run.started" and label is not None:
            e["data"]["label"] = label
        out.append(e)
    return out


def _s1_denied() -> Events:
    full = scenario()
    return with_trace([e for i, e in enumerate(full) if i not in (9, 10, 11)], "Refund order 42 (denied)")


RUNS: dict[str, Callable[[], Events]] = {
    "S1-denied": _s1_denied,  # no retry: the refund stays denied
    "S1-retried": lambda: with_trace(scenario(), "Refund order 42 (retried)"),
    **SCENARIOS,  # S2-S7 build a fresh trace and fresh invocation ids per call
}


def send(api: str, agent_key: str, tool_key: str, events: Events) -> None:
    for key, part in ((agent_key, [e for e in events if e["type"] != "tool.report"]),
                      (tool_key, [e for e in events if e["type"] == "tool.report"])):  # fmt: skip
        if part:
            response = httpx.post(f"{api}/v1/events", json={"events": part},
                                  headers={"authorization": f"Bearer {key}"}, timeout=10)  # fmt: skip
            response.raise_for_status()
            if response.json()["rejected"]:
                raise SystemExit(f"rejected: {response.json()['rejected']}")


def run_info(name: str, events: Events) -> dict[str, str]:
    started = next(e for e in events if e["type"] == "run.started")
    return {"name": name, "label": started["data"].get("label"), "trace_id": started["trace_id"]}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--api", default="http://localhost:8000")
    parser.add_argument("--agent-key", required=True)
    parser.add_argument("--tool-key", required=True)
    parser.add_argument("names", nargs="*", metavar="NAME", help=", ".join(RUNS))
    args = parser.parse_args()
    if unknown := [n for n in args.names if n not in RUNS]:
        parser.error(f"unknown run {', '.join(unknown)}; choose from {', '.join(RUNS)}")
    for name in args.names or list(RUNS):
        events = RUNS[name]()
        send(args.api.rstrip("/"), args.agent_key, args.tool_key, events)
        print(json.dumps(run_info(name, events)), flush=True)


if __name__ == "__main__":
    main()
