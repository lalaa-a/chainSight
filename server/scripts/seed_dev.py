"""Seed a local development database with a user, a project, keys and demo runs.

Dev only: it reuses the test suite's event builders, so it needs the dev dependencies.

    export CHAINSIGHT_DATABASE_URL=postgresql+asyncpg://chainsight:chainsight@127.0.0.1:55432/chainsight
    uv run alembic upgrade head
    uv run uvicorn chainsight_server.main:app            # in another shell, and the worker
    uv run python scripts/seed_dev.py --api http://localhost:8000

Posts S1 (denied, and retried to success) and S2-S7 of findings-rules §7. Prints the dashboard login and the
two API keys. Run it again to add more runs to the same project
(the user and project are reused; new keys are made each time).
"""

import argparse
import asyncio
import sys
from pathlib import Path

from sqlalchemy import make_url, text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from chainsight_server.auth.keys import create_api_key
from chainsight_server.auth.sessions import add_member, create_user
from chainsight_server.db import create_engine
from chainsight_server.db.projects import create_project
from chainsight_server.settings import get_settings
from scripts.send_scenarios import RUNS, send

EMAIL = "dev@chainsight.local"
SLUG = "acme-support"


LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


def refuse_remote(database_url: str) -> None:
    """The seeded owner has a published password: never seed a shared database by accident."""
    url = make_url(database_url)
    query_host = url.query.get("host")  # libpq also takes the host from ?host=
    hosts = [url.host or "localhost"] + ([query_host] if isinstance(query_host, str) else list(query_host or []))
    for host in hosts:
        if host in LOCAL_HOSTS or host.startswith("/"):  # no host, or a /path: a local Unix socket
            continue
        raise SystemExit(f"refusing to seed {host}: this script is for a local database (pass --force to override)")


async def setup(password: str, force: bool) -> tuple[str, str]:
    settings = get_settings()
    if not force:
        refuse_remote(settings.database_url)
    engine = create_engine(settings)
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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--api", default="http://localhost:8000")
    parser.add_argument("--password", default="chainsight-dev-password")
    parser.add_argument("--force", action="store_true", help="seed a database that is not on this machine")
    args = parser.parse_args()
    agent_key, tool_key = asyncio.run(setup(args.password, args.force))
    for build in RUNS.values():
        send(args.api, agent_key, tool_key, build())
    print(f"login: {EMAIL} / {args.password}\nproject: {SLUG}\nagent key: {agent_key}\ntool key: {tool_key}")
    print("Runs settle about 10 s after their last event once the worker is running.")


if __name__ == "__main__":
    main()
