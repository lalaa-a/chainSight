"""Retention purge and the evidence export (WS2-15)."""

import hashlib
import json
import random
from datetime import timedelta

from sqlalchemy import text

from chainsight_server.jobs import queue
from chainsight_server.jobs.retention import purge_batch, schedule_daily
from chainsight_server.jobs.runner import Runner

from . import events as ev
from .test_projector import send
from .test_query import API, s1_denied, settle


async def _count(db, table: str, where: str = "true") -> int:
    async with db.connect() as conn:
        return await conn.scalar(text(f"SELECT count(*) FROM {table} WHERE {where}"))


async def _last_ingest(db):
    async with db.connect() as conn:
        return await conn.scalar(text("SELECT max(last_ingest_at) FROM runs"))


async def test_purge_removes_settled_runs_and_their_rows_after_retention(client, db, settings, signed_in) -> None:
    await send(client, signed_in, s1_denied())
    await settle(db, settings, signed_in.id)
    last = await _last_ingest(db)
    assert await _count(db, "hops") > 0 and await _count(db, "raw_events") > 0
    async with db.begin() as conn:  # still inside retention: nothing goes
        assert await purge_batch(conn, signed_in.id, last + timedelta(days=13)) is False
    assert await _count(db, "runs") == 1
    async with db.begin() as conn:
        await purge_batch(conn, signed_in.id, last + timedelta(days=15))
    for table in ("runs", "hops", "steps", "claims", "invocations", "evidence", "findings", "raw_events",
                  "emitter_stats"):  # fmt: skip
        assert await _count(db, table) == 0, table
    assert (await client.get(f"{API}/runs/{ev.TRACE}")).status_code == 404


async def test_open_runs_are_never_purged(client, db, signed_in) -> None:
    await send(client, signed_in, s1_denied())
    last = await _last_ingest(db)
    async with db.begin() as conn:
        await purge_batch(conn, signed_in.id, last + timedelta(days=30))
    assert await _count(db, "runs") == 1


async def test_usage_aggregates_outlive_runs_for_35_days(db, signed_in) -> None:
    async with db.connect() as conn:
        today = await conn.scalar(text("SELECT (now() AT TIME ZONE 'UTC')::date"))
    async with db.begin() as conn:
        for age in (34, 36):
            day = today - timedelta(days=age)
            await conn.execute(text("INSERT INTO agent_usage_daily (project_id, agent, day, runs_observed) "
                                    "VALUES (:p, 'a', :d, 1)"), {"p": signed_in.id, "d": day})  # fmt: skip
            await conn.execute(text("INSERT INTO permission_usage_daily (project_id, agent, scope, day, held_runs) "
                                    "VALUES (:p, 'a', 's', :d, 1)"), {"p": signed_in.id, "d": day})  # fmt: skip
        now = await conn.scalar(text("SELECT now()"))
        await purge_batch(conn, signed_in.id, now)
    for table in ("agent_usage_daily", "permission_usage_daily"):
        async with db.connect() as conn:
            days = [r.day for r in await conn.execute(text(f"SELECT day FROM {table}"))]
        assert days == [today - timedelta(days=34)], table


async def test_purge_is_scheduled_once_a_day_per_project(db, settings, signed_in) -> None:
    async with db.connect() as conn:
        now = await conn.scalar(text("SELECT now()"))
    async with db.begin() as conn:
        assert await schedule_daily(conn, now.date(), now) == 1
        assert await schedule_daily(conn, now.date(), now) == 0
    runner = Runner(db, settings, "w1", clock=lambda: now, rng=random.Random(1))
    assert await runner.run_once() == 1
    assert await _count(db, "jobs", "type = 'purge_retention' AND status = 'succeeded'") == 1
    async with db.begin() as conn:  # a finished purge still counts for the day
        assert await schedule_daily(conn, now.date(), now) == 0
        assert await schedule_daily(conn, now.date() + timedelta(days=1), now) == 1


async def test_a_full_batch_requeues_the_purge(db, settings, signed_in, monkeypatch) -> None:
    from chainsight_server.jobs import retention

    async with db.connect() as conn:
        now = await conn.scalar(text("SELECT now()"))
    async with db.begin() as conn:
        for i in range(3):
            await conn.execute(text("INSERT INTO emitter_stats (project_id, emitter_kind, emitter_name, instance_id, "
                                    "bucket, events_accepted) VALUES (:p, 'agent', 'a', :i, :b, 1)"),
                               {"p": signed_in.id, "i": str(i), "b": now - timedelta(days=30)})  # fmt: skip
        await queue.enqueue(conn, signed_in.id, retention.JOB_TYPE, "x", {}, now)
    small = [(s.replace("LIMIT 10000", "LIMIT 2"), 2 if n == retention.ROW_BATCH else n) for s, n in retention._BATCHES]
    monkeypatch.setattr(retention, "_BATCHES", small)
    runner = Runner(db, settings, "w1", clock=lambda: now, rng=random.Random(1))
    assert await runner.run_once() == 1
    assert await _count(db, "emitter_stats") == 1
    assert await _count(db, "jobs", "type = 'purge_retention' AND status = 'queued'") == 1  # more may remain
    assert await runner.run_once() == 1
    assert await _count(db, "emitter_stats") == 0
    assert await _count(db, "jobs", "type = 'purge_retention' AND status = 'succeeded'") == 1


def _canonical(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


async def test_export_bundle_is_complete_and_its_hash_verifies(client, db, settings, signed_in) -> None:
    await send(client, signed_in, s1_denied())
    await settle(db, settings, signed_in.id)
    response = await client.get(f"{API}/runs/{ev.TRACE}/export")
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["content-disposition"] == f'attachment; filename="chainsight-{ev.TRACE}.json"'
    bundle = response.json()
    assert set(bundle) == {"bundle_version", "generated_at", "project", "run", "hops", "steps", "sha256"}
    assert (bundle["bundle_version"], bundle["project"]) == (1, "acme-support")
    detail = (await client.get(f"{API}/runs/{ev.TRACE}")).json()
    assert bundle["run"] == detail
    assert [h["hop_id"] for h in bundle["hops"]] == [h["hop_id"] for h in detail["hops"]]
    for h in bundle["hops"]:
        assert h == (await client.get(f"{API}/runs/{ev.TRACE}/hops/{h['hop_id']}")).json()
    for s in bundle["steps"]:
        assert s == (await client.get(f"{API}/runs/{ev.TRACE}/steps/{s['step_id']}")).json()
    # Cited events: every finding's evidence ids are in the bundle.
    assert all(f["evidence_event_ids"] for f in bundle["run"]["findings"])
    claimed = bundle.pop("sha256")
    assert hashlib.sha256(_canonical(bundle)).hexdigest() == claimed
    bundle["project"] = "tampered"
    assert hashlib.sha256(_canonical(bundle)).hexdigest() != claimed


async def test_export_of_an_open_run_says_it_is_not_settled(client, db, signed_in) -> None:
    await send(client, signed_in, s1_denied())
    bundle = (await client.get(f"{API}/runs/{ev.TRACE}/export")).json()
    assert bundle["run"]["run"]["settled"] is False


async def test_export_unknown_or_foreign_runs_are_404(client, db, signed_in) -> None:
    from .test_ingest_api import make_project

    assert (await client.get(f"{API}/runs/{'0' * 32}/export")).status_code == 404
    assert (await client.get(f"{API}/runs/nothex/export")).status_code == 404
    await make_project(db, "other-team")
    assert (await client.get(f"/api/v1/projects/other-team/runs/{ev.TRACE}/export")).status_code == 404


async def test_purge_keeps_other_projects_and_the_events_of_kept_runs(client, db, settings, signed_in) -> None:
    from .test_ingest_api import make_project

    other = await make_project(db, "other-team")
    await send(client, signed_in, s1_denied())
    await send(client, other, s1_denied())
    await settle(db, settings, signed_in.id)
    last = await _last_ingest(db)
    async with db.begin() as conn:  # the other project's run is open, so it and its events stay
        await purge_batch(conn, other.id, last + timedelta(days=15))
        await purge_batch(conn, signed_in.id, last + timedelta(days=15))
    assert await _count(db, "runs", f"project_id = '{signed_in.id}'") == 0
    assert await _count(db, "runs", f"project_id = '{other.id}'") == 1
    assert await _count(db, "raw_events", f"project_id = '{other.id}'") == len(s1_denied())


async def test_purge_removes_old_unlinked_tool_reports(db, signed_in) -> None:
    async with db.connect() as conn:
        now = await conn.scalar(text("SELECT now()"))
    async with db.begin() as conn:
        for age, inv in ((20, "a" * 16), (1, "b" * 16)):
            await conn.execute(
                text("""
                INSERT INTO invocations (project_id, tool, invocation_id, attempt, event_id, operation, context,
                                         credential, decision_result, outcome, received_at, reported_at, duration_ms,
                                         ingested_at)
                VALUES (:p, 'orders-db', :i, 1, :e, 'orders.get', 'missing', '{}'::jsonb, 'allowed', 'succeeded',
                        :t, :t, 1, :t)"""),
                {"p": signed_in.id, "i": inv, "e": ev.uuid7(), "t": now - timedelta(days=age)},
            )
        await purge_batch(conn, signed_in.id, now)
    async with db.connect() as conn:
        assert [r.invocation_id for r in await conn.execute(text("SELECT invocation_id FROM invocations"))] == [
            "b" * 16
        ]


def test_seal_known_answer() -> None:
    from chainsight_server.query.export import canonical, seal

    body = {"b": None, "a": [1, "é"], "c": {"z": True, "y": "x"}}
    assert canonical(body) == '{"a":[1,"é"],"b":null,"c":{"y":"x","z":true}}'.encode()
    sealed = seal(body)
    assert sealed["sha256"] == hashlib.sha256('{"a":[1,"é"],"b":null,"c":{"y":"x","z":true}}'.encode()).hexdigest()
    assert seal(sealed) == sealed  # sha256 itself is not hashed
