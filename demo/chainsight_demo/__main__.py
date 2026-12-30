"""Run the demo.

    python -m chainsight_demo serve SERVICE        one process: token-service, orders-db or an agent
    python -m chainsight_demo run [S1 ...]         play scenarios against running services
    python -m chainsight_demo local [S1 ...]       start all five on this machine, play, stop

``run`` and ``local`` print one JSON line per run. ``local`` takes the two ChainSight keys from
DEMO_AGENT_KEY and DEMO_TOOL_KEY and the ingest address from CHAINSIGHT_INGEST_URL; without keys the demo
runs all the same, and nothing is recorded.
"""

import argparse
import contextlib
import json
import os
import subprocess
import sys
import time
from collections.abc import Iterator

import httpx

from .config import PORTS, port, url
from .scenarios import SCENARIOS, Scenario

OPERATOR = "operator-1"


def serve(service: str, host: str, port: int) -> None:
    import uvicorn

    from . import agents, orders, tokens

    factories = {"token-service": tokens.create_app, "orders-db": orders.create_app,
                 "orders-agent": agents.orders_agent, "billing-agent": agents.billing_agent,
                 "support-agent": agents.support_agent}  # fmt: skip
    uvicorn.run(factories[service](), host=host, port=port, log_level="warning")


def play(scenario: Scenario) -> dict[str, str | None]:
    """One run, as its user would start it: sign in, then ask support-agent."""
    with httpx.Client(timeout=60) as http:
        http.post(f"{url('orders-db')}/demo/orders/{scenario.order}/reset").raise_for_status()
        login = http.post(f"{url('token-service')}/login",
                          json={"user": OPERATOR, "scopes": list(scenario.operator_scopes)})  # fmt: skip
        login.raise_for_status()
        answer = http.post(f"{url('support-agent')}/chat", json={"text": scenario.text},
                           headers={"Authorization": f"Bearer {login.json()['access_token']}"})  # fmt: skip
        answer.raise_for_status()
    return {"name": scenario.name, "label": scenario.text, **answer.json()}


def wait_until_up(timeout_s: float = 30) -> None:
    deadline = time.monotonic() + timeout_s
    for service in PORTS:
        while True:
            with contextlib.suppress(httpx.TransportError):
                if httpx.get(f"{url(service)}/healthz", timeout=2).status_code == 200:
                    break
            if time.monotonic() > deadline:
                raise SystemExit(f"{service} is not answering at {url(service)}")
            time.sleep(0.1)


@contextlib.contextmanager
def services() -> Iterator[None]:
    """All five processes on this machine, stopped (and their events sent) on exit."""
    keys = {"orders-db": os.environ.get("DEMO_TOOL_KEY")}
    agent_key = os.environ.get("DEMO_AGENT_KEY")
    running: list[subprocess.Popen[bytes]] = []
    try:
        for service in PORTS:
            env = dict(os.environ)
            key = None if service == "token-service" else keys.get(service, agent_key)
            env.update({"CHAINSIGHT_API_KEY": key} if key else {"CHAINSIGHT_DISABLED": "1"})
            command = [sys.executable, "-m", "chainsight_demo", "serve", service]
            running.append(subprocess.Popen(command, env=env))
        wait_until_up()
        yield
    finally:
        for process in running:
            process.terminate()
        for process in running:
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m chainsight_demo", description="Replay scenarios S1 to S7.")
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("serve", help="run one service")
    one.add_argument("service", choices=list(PORTS))
    one.add_argument("--host", default="127.0.0.1")
    one.add_argument("--port", type=int, help="default: the port in the service's URL")
    for name, text in (("run", "play scenarios against running services"), ("local", "start everything, play, stop")):
        command = commands.add_parser(name, help=text)
        command.add_argument("names", nargs="*", metavar="SCENARIO", help=f"{', '.join(SCENARIOS)}; default: all")
    args = parser.parse_args()
    if args.command == "serve":
        serve(args.service, args.host, args.port or port(args.service))
        return
    if unknown := [n for n in args.names if n not in SCENARIOS]:
        parser.error(f"unknown scenario {', '.join(unknown)}; choose from {', '.join(SCENARIOS)}")
    with services() if args.command == "local" else contextlib.nullcontext():
        if args.command == "run":
            wait_until_up()
        for name in args.names or SCENARIOS:
            print(json.dumps(play(SCENARIOS[name])), flush=True)


if __name__ == "__main__":
    main()
