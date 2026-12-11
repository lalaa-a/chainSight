"""Shared fixtures: one throwaway PostgreSQL database per test session, migrated to head.

Needs a PostgreSQL 16 server. Default: the local test container
(`docker run -d --name chainsight-pg-test -e POSTGRES_USER=chainsight -e POSTGRES_PASSWORD=chainsight
 -e POSTGRES_DB=chainsight -p 127.0.0.1:55432:5432 postgres:16-alpine`).
Override with CHAINSIGHT_TEST_ADMIN_URL (an asyncpg URL to a database the tests may create databases from).
"""

import asyncio
import os
import secrets
from collections.abc import AsyncIterator

import asyncpg
import httpx
import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

ADMIN_URL = os.environ.get("CHAINSIGHT_TEST_ADMIN_URL", "postgresql://chainsight:chainsight@127.0.0.1:55432/chainsight")
TEST_DB = f"chainsight_test_{secrets.token_hex(4)}"
TEST_DB_URL = ADMIN_URL.rsplit("/", 1)[0] + "/" + TEST_DB
SQLA_URL = TEST_DB_URL.replace("postgresql://", "postgresql+asyncpg://", 1)

# Settings are read from the environment; set them before the app is imported anywhere.
os.environ.update(
    CHAINSIGHT_DATABASE_URL=SQLA_URL,
    CHAINSIGHT_PUBLIC_INGEST_URL="http://ingest.test",
    CHAINSIGHT_ALLOWED_ORIGINS="http://dashboard.test",
    CHAINSIGHT_ENV="development",
    CHAINSIGHT_DB_POOL_SIZE="5",
)

from chainsight_server.db import create_engine  # noqa: E402
from chainsight_server.db.migrations import alembic_config  # noqa: E402
from chainsight_server.main import create_app  # noqa: E402
from chainsight_server.settings import Settings  # noqa: E402

# Tables emptied between tests; CASCADE reaches every project-scoped table.
_TRUNCATE = "TRUNCATE users, projects RESTART IDENTITY CASCADE"


async def _admin(sql: str) -> None:
    conn = await asyncpg.connect(ADMIN_URL)
    try:
        await conn.execute(sql)
    finally:
        await conn.close()


@pytest.fixture(scope="session")
def settings() -> Settings:
    return Settings()  # type: ignore[call-arg]


@pytest.fixture(scope="session")
async def database() -> AsyncIterator[str]:
    await _admin(f'CREATE DATABASE "{TEST_DB}"')
    try:
        # env.py calls asyncio.run, so migrate from a worker thread.
        await asyncio.to_thread(command.upgrade, alembic_config(SQLA_URL), "head")
        yield SQLA_URL
    finally:
        await _admin(f'DROP DATABASE IF EXISTS "{TEST_DB}" WITH (FORCE)')


@pytest.fixture(scope="session")
async def engine(database: str, settings: Settings) -> AsyncIterator[AsyncEngine]:
    eng = create_engine(settings)
    yield eng
    await eng.dispose()


@pytest.fixture
async def db(engine: AsyncEngine) -> AsyncIterator[AsyncEngine]:
    """The engine, with every table emptied after the test."""
    yield engine
    async with engine.begin() as conn:
        await conn.execute(text(_TRUNCATE))


@pytest.fixture
async def client(db: AsyncEngine, settings: Settings) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(settings, engine=db)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="https://api.test") as c:
            yield c


@pytest.fixture
async def signed_in(client, db):
    """A project and a signed-in owner of it (the client carries the session cookie)."""
    from chainsight_server.auth.sessions import add_member, create_user

    from .test_auth import ORIGIN, PASSWORD
    from .test_ingest_api import make_project

    project = await make_project(db)
    async with db.begin() as conn:
        user_id = await create_user(conn, "dev@example.test", "Dev", PASSWORD)
        await add_member(conn, project.id, user_id, "owner")
    response = await client.post("/api/v1/auth/login", json={"email": "dev@example.test", "password": PASSWORD},
                                 headers=ORIGIN)  # fmt: skip
    assert response.status_code == 200
    return project
