"""The migrated schema enforces the rules in docs/backend/database-schema.md."""

import asyncio
import os

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from chainsight_server.db.migrations import alembic_config

TABLES = {
    "users", "sessions", "projects", "memberships", "api_keys", "raw_events", "agents", "tools",
    "tool_operations", "runs", "hops", "steps", "claims", "invocations", "evidence", "findings",
    "jobs", "emitter_stats", "permission_usage_daily", "agent_usage_daily",
}  # fmt: skip

TRACE = "4bf92f3577b34da6a3ce929d0e0e4736"


async def _project(conn, slug: str = "acme") -> str:
    return str(
        await conn.scalar(
            text("INSERT INTO projects (slug, name, fingerprint_salt) VALUES (:s, 'Acme', :salt) RETURNING project_id"),
            {"s": slug, "salt": os.urandom(32)},
        )
    )


async def _tables(engine: AsyncEngine) -> set[str]:
    async with engine.connect() as conn:
        rows = await conn.execute(text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'"))
        return {r[0] for r in rows} - {"alembic_version"}


async def test_every_table_exists(db: AsyncEngine) -> None:
    assert await _tables(db) == TABLES


async def test_project_defaults(db: AsyncEngine) -> None:
    async with db.begin() as conn:
        pid = await _project(conn)
        row = (
            await conn.execute(
                text("SELECT retention_days, settle_after_s, identity_scopes FROM projects WHERE project_id = :p"),
                {"p": pid},
            )
        ).one()
    assert row.retention_days == 14
    assert row.settle_after_s == 10
    assert row.identity_scopes == ["openid", "profile", "email", "offline_access"]


async def test_attention_rank_is_generated_from_status(db: AsyncEngine) -> None:
    async with db.begin() as conn:
        pid = await _project(conn)
        await conn.execute(
            text("INSERT INTO runs (project_id, trace_id, started_at, status, top_severity) "
                 "VALUES (:p, :t, now(), 'failed', 'high')"),
            {"p": pid, "t": TRACE},
        )  # fmt: skip
        row = (await conn.execute(text("SELECT attention_rank, severity_rank FROM runs"))).one()
    assert (row.attention_rank, row.severity_rank) == (0, 0)


@pytest.mark.parametrize(
    ("role", "bound_name"),
    [("tool", None), ("agent", "orders-tool")],
)
async def test_tool_keys_must_be_bound_and_agent_keys_must_not(db: AsyncEngine, role: str, bound_name) -> None:
    async with db.begin() as conn:
        pid = await _project(conn)
    with pytest.raises(IntegrityError):
        async with db.begin() as conn:
            await conn.execute(
                text("INSERT INTO api_keys (project_id, role, bound_name, label, prefix, key_hash) "
                     "VALUES (:p, :r, :b, 'k', :prefix, :h)"),
                {"p": pid, "r": role, "b": bound_name, "prefix": f"csk_{role}_abcdefgh", "h": os.urandom(32)},
            )  # fmt: skip


async def test_settled_state_requires_settled_at(db: AsyncEngine) -> None:
    async with db.begin() as conn:
        pid = await _project(conn)
    with pytest.raises(IntegrityError):
        async with db.begin() as conn:
            await conn.execute(
                text("INSERT INTO runs (project_id, trace_id, started_at, state) VALUES (:p, :t, now(), 'settled')"),
                {"p": pid, "t": TRACE},
            )


async def test_deleting_a_project_cascades(db: AsyncEngine) -> None:
    async with db.begin() as conn:
        pid = await _project(conn)
        await conn.execute(
            text("INSERT INTO runs (project_id, trace_id, started_at) VALUES (:p, :t, now())"), {"p": pid, "t": TRACE}
        )
        await conn.execute(text("DELETE FROM projects WHERE project_id = :p"), {"p": pid})
        assert await conn.scalar(text("SELECT count(*) FROM runs")) == 0


async def test_downgrade_and_upgrade_again(db: AsyncEngine, database: str) -> None:
    config = alembic_config(database)
    # The pool may hold connections; downgrade drops tables, so release them first.
    await db.dispose()
    await asyncio.to_thread(command.downgrade, config, "base")
    assert await _tables(db) == set()
    await asyncio.to_thread(command.upgrade, config, "head")
    assert await _tables(db) == TABLES


def test_initial_migration_matches_the_schema_document() -> None:
    """The first revision is the doc's DDL verbatim; edit both together (database-schema §10)."""
    import importlib.util
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    doc = (root / "docs/backend/database-schema.md").read_text().split("## 7. Sample queries")[0]
    doc_sql = "\n".join(b.strip() + "\n" for b in re.findall(r"```sql\n(.*?)```", doc, re.S))
    path = next((root / "server/migrations/versions").glob("*_initial_schema.py"))
    spec = importlib.util.spec_from_file_location("initial_schema", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.SCHEMA.strip() == doc_sql.strip()
