"""S1 to S7 from the real agents, through the real SDKs, API, worker and PostgreSQL, equal the oracle in
docs/architecture/findings-rules.md §7 exactly (testing-strategy §4), and leave no secret behind (§5).

Every part runs as its own process. Needs the server package and a PostgreSQL 16 server:

    uv run --with-editable ../server pytest
"""

import asyncio
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import pytest

pytest.importorskip("chainsight_server", reason="run with: uv run --with-editable ../server pytest")

import asyncpg
from alembic import command
from chainsight_server.auth.keys import create_api_key
from chainsight_server.db import create_engine
from chainsight_server.db.migrations import alembic_config
from chainsight_server.db.projects import create_project
from chainsight_server.settings import Settings

from chainsight_demo.__main__ import OPERATOR, play, services
from chainsight_demo.config import PORTS
from chainsight_demo.scenarios import SCENARIOS

ADMIN_URL = os.environ.get("CHAINSIGHT_TEST_ADMIN_URL", "postgresql://chainsight:chainsight@127.0.0.1:55432/chainsight")
B_C = "billing-agent → orders-agent"
VERIFIED = {"orders.get": "verified", "orders.refund": "verified"}

# findings-rules §7: run status, step verdicts, findings as (code, severity, subject, scopes).
ORACLE: dict[str, tuple[str, dict[str, str], set[tuple[str, str, str, str]]]] = {
    "S1": ("failed", {"orders.get": "verified", "orders.refund": "contradicted"},
           {("authority_lost", "high", B_C, "orders:write"), ("claim_contradicted", "high", "orders.refund", "")}),
    "S2": ("verified", VERIFIED, set()),
    "S3": ("flagged", VERIFIED,
           {("credential_forwarded", "high", B_C, ""),
            ("excess_privilege", "medium", "orders-agent", "customers:read hr:read"),
            ("excess_privilege", "medium", "billing-agent", "customers:read hr:read")}),
    "S4": ("flagged", VERIFIED, {("duplicate_effect", "high", "orders.refund", "")}),
    "S5": ("unverified", {"orders.get": "verified", "orders.refund": "indeterminate"},
           {("outcome_unknown", "medium", "orders.refund", "")}),
    "S6": ("unverified", {}, {("claim_unverified", "medium", B_C, "")}),
    "S7": ("flagged", VERIFIED,
           {("credential_shared", "medium", "billing-agent", ""), ("credential_shared", "medium", "orders-agent", ""),
            ("excess_privilege", "medium", "billing-agent", "customers:read orders:write"),
            ("excess_privilege", "medium", "orders-agent", "customers:read orders:read")}),
}  # fmt: skip
# What the refund (or the read) did to the record, as (version before, version after) per tool record.
EFFECTS = {"S1": [], "S2": [(3, 4)], "S3": [(1, 2)], "S4": [(5, 6), (6, 7)], "S5": [], "S6": [], "S7": [(2, 3)]}


@dataclass
class Suite:
    runs: dict[str, dict[str, Any]]  # scenario -> what the runner printed
    stored: dict[str, dict[str, Any]]  # scenario -> what the server concluded
    dump: str  # every row of every table, as text
    logs: str


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def _admin(sql: str) -> None:
    conn = await asyncpg.connect(ADMIN_URL)
    try:
        await conn.execute(sql)
    finally:
        await conn.close()


async def _create_keys(settings: Settings) -> tuple[str, str]:
    engine = create_engine(settings)
    try:
        async with engine.begin() as conn:
            project = await create_project(conn, "demo", "Demo", settle_after_s=2)
            agent = await create_api_key(conn, project, "agent", "demo agents")
            tool = await create_api_key(conn, project, "tool", "demo orders-db", bound_name="orders-db")
            return agent.key, tool.key
    finally:
        await engine.dispose()


async def _collect(url: str, traces: dict[str, str], timeout_s: float = 60) -> tuple[dict[str, dict[str, Any]], str]:
    conn = await asyncpg.connect(url)
    try:
        deadline = time.monotonic() + timeout_s
        while True:  # all events are in; wait until every run is settled and no settle job is left
            settled = await conn.fetchval(
                "SELECT count(*) FROM runs WHERE state = 'settled' AND trace_id = ANY($1::text[])",
                list(traces.values()),
            )
            jobs = await conn.fetchval(
                "SELECT count(*) FROM jobs WHERE type = 'settle_run' AND status IN ('queued', 'running')"
            )
            if settled >= len(traces) and jobs == 0:
                break
            assert time.monotonic() < deadline, f"{settled} of {len(traces)} runs settled, {jobs} settle jobs left"
            await asyncio.sleep(0.25)
        everything = {r[0] for r in await conn.fetch("SELECT trace_id FROM runs")}
        assert everything == set(traces.values()), "a run nobody started, such as an orphan"
        stored = {name: await _stored(conn, trace) for name, trace in traces.items()}
        tables = await conn.fetch("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
        rows = [r[0] for t in tables for r in await conn.fetch(f'SELECT t::text FROM "{t[0]}" t')]
        return stored, "\n".join(rows)
    finally:
        await conn.close()


async def _stored(conn: asyncpg.Connection, trace: str) -> dict[str, Any]:
    hops = {r["hop_id"]: f"{r['from_agent']} → {r['to_agent']}" for r in
            await conn.fetch("SELECT hop_id, from_agent, to_agent FROM hops WHERE trace_id = $1", trace)}  # fmt: skip
    steps = await conn.fetch("SELECT step_id, operation, verdict FROM steps WHERE trace_id = $1", trace)
    names = {**hops, **{r["step_id"]: r["operation"] for r in steps}}
    findings = await conn.fetch("SELECT * FROM findings WHERE trace_id = $1", trace)
    events = {r[0] for r in await conn.fetch("SELECT event_id FROM raw_events WHERE trace_id = $1", trace)}
    reports = await conn.fetch(
        "SELECT payload -> 'data' -> 'effect' AS effect FROM raw_events "
        "WHERE trace_id = $1 AND type = 'tool.report' ORDER BY payload -> 'data' ->> 'received_at'", trace)  # fmt: skip
    effects = [json.loads(r["effect"]) for r in reports]
    return {
        "status": await conn.fetchval("SELECT status FROM runs WHERE trace_id = $1", trace),
        "hops": sorted(hops.values()),
        "verdicts": sorted((r["operation"], r["verdict"]) for r in steps),
        "findings": sorted((f["code"], f["severity"], names.get(f["subject_id"], f["subject_id"]),
                            " ".join(sorted(f["scopes"]))) for f in findings),
        "uncited": [f["code"] for f in findings if not set(f["evidence_event_ids"]) & events],
        "effects": [(e["version_before"], e["version_after"]) for e in effects if e["kind"] != "none"],
    }  # fmt: skip


@pytest.fixture(scope="session")
def suite(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Suite]:
    database = f"chainsight_demo_{secrets.token_hex(4)}"
    db_url = ADMIN_URL.rsplit("/", 1)[0] + "/" + database
    sqla_url = db_url.replace("postgresql://", "postgresql+asyncpg://", 1)
    api_port = _free_port()
    log: Path = tmp_path_factory.mktemp("demo") / "server.log"
    asyncio.run(_admin(f'CREATE DATABASE "{database}"'))
    server: list[subprocess.Popen[bytes]] = []
    patch = pytest.MonkeyPatch()
    try:
        patch.setenv("CHAINSIGHT_DATABASE_URL", sqla_url)
        patch.setenv("CHAINSIGHT_PUBLIC_INGEST_URL", f"http://127.0.0.1:{api_port}")
        patch.setenv("CHAINSIGHT_ALLOWED_ORIGINS", "http://dashboard.test")
        patch.setenv("CHAINSIGHT_ENV", "development")
        command.upgrade(alembic_config(sqla_url), "head")
        agent_key, tool_key = asyncio.run(_create_keys(Settings()))  # type: ignore[call-arg]

        with log.open("wb") as out:
            for args in (["uvicorn", "chainsight_server.main:app", "--port", str(api_port)],
                         ["chainsight_server.worker"]):  # fmt: skip
                server.append(subprocess.Popen([sys.executable, "-m", *args], stdout=out, stderr=out))
        for _ in range(300):
            try:
                if httpx.get(f"http://127.0.0.1:{api_port}/readyz", timeout=2).status_code == 200:
                    break
            except httpx.TransportError:
                pass
            time.sleep(0.1)
        else:
            pytest.fail(f"the API did not start:\n{log.read_text()}")

        patch.setenv("CHAINSIGHT_INGEST_URL", f"http://127.0.0.1:{api_port}")
        patch.setenv("DEMO_AGENT_KEY", agent_key)
        patch.setenv("DEMO_TOOL_KEY", tool_key)
        for service in PORTS:
            patch.setenv(f"DEMO_{service.upper().replace('-', '_')}_URL", f"http://127.0.0.1:{_free_port()}")
        with services():  # stopping them sends their last events
            runs = {name: play(scenario) for name, scenario in SCENARIOS.items()}
        assert all(r["trace_id"] for r in runs.values()), runs
        stored, dump = asyncio.run(_collect(db_url, {n: str(r["trace_id"]) for n, r in runs.items()}))
        yield Suite(runs, stored, dump, log.read_text())
    finally:
        for process in server:
            process.terminate()
        for process in server:
            process.wait(timeout=15)
        patch.undo()
        asyncio.run(_admin(f'DROP DATABASE IF EXISTS "{database}" WITH (FORCE)'))


@pytest.mark.parametrize("name", sorted(ORACLE))
def test_the_run_settles_to_the_oracle(name: str, suite: Suite) -> None:
    status, verdicts, findings = ORACLE[name]
    got = suite.stored[name]
    assert got["findings"] == sorted(findings)
    assert got["verdicts"] == sorted(verdicts.items())
    assert got["status"] == status
    assert got["effects"] == EFFECTS[name]
    assert got["hops"] == sorted(["support-agent → billing-agent", B_C])
    assert got["uncited"] == []


def test_the_user_is_told_it_worked_even_when_it_did_not(suite: Suite) -> None:
    assert suite.runs["S1"]["reply"] == "Order 42 is refunded."  # the tool refused it
    assert suite.runs["S5"]["status"] == "indeterminate"


def _leaks(haystack: str) -> list[str]:
    """Secrets and payloads that must never be stored: tokens, the user's id, replies, idempotency keys."""
    canaries = {
        "a JWT": r"eyJ[A-Za-z0-9_-]{10,}",
        "a bearer header": r"(?i)bearer [A-Za-z0-9_-]{16,}",
        "an opaque session token": r"demo-session-",
        "the user id": re.escape(OPERATOR),
        "a token subject": "svc-integration",
        "a message": r"is (refunded|paid)\.|Please check the order",
        "an idempotency key": r"refund-\d+-[0-9a-f]{8}",
    }
    return [name for name, pattern in canaries.items() if re.search(pattern, haystack)]


def test_no_secret_reaches_the_database_or_the_server_log(suite: Suite) -> None:
    assert "Refund order 42" in suite.dump  # the dump does hold the runs
    assert _leaks(suite.dump) == []
    assert _leaks(suite.logs) == []


def test_the_leak_scan_works() -> None:
    leaky = f'{{"a": "Bearer eyJhbGciOiJIUzI1NiJ9.x", "b": "{OPERATOR}", "c": "refund-42-0a1b2c3d", ' \
            '"d": "Order 42 is refunded.", "e": "svc-integration", "f": "demo-session-x"}'  # fmt: skip
    assert len(_leaks(leaky)) == 7
