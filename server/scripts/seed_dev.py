"""Seed a local development database with a user, a project, keys and demo runs.

Dev only: it reuses the test suite's event builders, so it needs the dev dependencies.

    export CHAINSIGHT_DATABASE_URL=postgresql+asyncpg://chainsight:chainsight@127.0.0.1:55432/chainsight
    uv run alembic upgrade head
    uv run uvicorn chainsight_server.main:app            # in another shell, and the worker
    uv run python scripts/seed_dev.py --api http://localhost:8000

Prints the dashboard login and the two API keys. Run it again to add more runs to the same project
(the user and project are reused; new keys are made each time).
"""

import argparse
import asyncio
import secrets
import sys
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from chainsight_server.auth.keys import create_api_key  # noqa: E402
from chainsight_server.auth.sessions import add_member, create_user  # noqa: E402
from chainsight_server.db import create_engine  # noqa: E402
from chainsight_server.db.projects import create_project  # noqa: E402
from chainsight_server.settings import get_settings  # noqa: E402
from tests import events as ev  # noqa: E402
from tests.test_projector import scenario  # noqa: E402

EMAIL = "dev@chainsight.local"
SLUG = "acme-support"


def with_trace(events: list[dict[str, Any]], label: str) -> list[dict[str, Any]]:
    """A copy of a run under a fresh trace id and fresh event ids."""
    trace = secrets.token_hex(16)
    out = []
    for e in events:
        e = ev.clone(e, event_id=ev.uuid7(), trace_id=trace)
        if e["type"] == "claim.reported" and e["data"]["subject"]["type"] == "run":
            e["data"]["subject"]["id"] = trace
        if e["type"] == "run.started":
            e["data"]["label"] = label
        out.append(e)
    return out


def runs() -> list[list[dict[str, Any]]]:
    full = scenario()
    denied = [e for i, e in enumerate(full) if i not in (9, 10, 11)]  # no retry: the refund stays denied
    return [with_trace(denied, "refund order 42 (denied)"), with_trace(scenario(), "refund order 42 (retried)")]


async def setup(password: str) -> tuple[str, str]:
    engine = create_engine(get_settings())
    try:
        async with engine.begin() as conn:
            user_id = await conn.scalar(text("SELECT user_id FROM users WHERE email = :e"), {"e": EMAIL})
            if user_id is None:
                user_id = await create_user(conn, EMAIL, "Dev", password)
            project_id = await conn.scalar(text("SELECT project_id FROM projects WHERE slug = :s"), {"s": SLUG})
            if project_id is None:
                project_id = await create_project(conn, SLUG, "Acme support agents", created_by=user_id)
                await add_member(conn, project_id, user_id, "owner")
            agent = await create_api_key(conn, project_id, "agent", "seed agents")
            tool = await create_api_key(conn, project_id, "tool", "seed orders-db", bound_name="orders-db")
        return agent.key, tool.key
    finally:
        await engine.dispose()


def send(api: str, agent_key: str, tool_key: str, events: list[dict[str, Any]]) -> None:
    for key, part in ((agent_key, [e for e in events if e["type"] != "tool.report"]),
                      (tool_key, [e for e in events if e["type"] == "tool.report"])):  # fmt: skip
        if part:
            response = httpx.post(f"{api}/v1/events", json={"events": part},
                                  headers={"authorization": f"Bearer {key}"}, timeout=10)  # fmt: skip
            response.raise_for_status()
            if response.json()["rejected"]:
                raise SystemExit(f"rejected: {response.json()['rejected']}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--api", default="http://localhost:8000")
    parser.add_argument("--password", default="chainsight-dev-password")
    args = parser.parse_args()
    agent_key, tool_key = asyncio.run(setup(args.password))
    for events in runs():
        send(args.api, agent_key, tool_key, events)
    print(f"login: {EMAIL} / {args.password}\nproject: {SLUG}\nagent key: {agent_key}\ntool key: {tool_key}")
    print("Runs settle about 10 s after their last event once the worker is running.")


if __name__ == "__main__":
    main()
