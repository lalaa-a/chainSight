"""Recomputing settled runs after a rules or settings change."""

import random
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from chainsight_server.jobs.recompute import queue_stale_projects
from chainsight_server.jobs.runner import Runner
from chainsight_server.jobs.settle import recompute_run

from . import events as ev
from .test_auth import ORIGIN
from .test_projector import send
from .test_query import API, s1_denied, settle


async def _drain(db, settings) -> None:
    """Run every queued job, moving the clock to the next due one (recomputes are spread out)."""
    clock = [datetime.now(UTC)]
    runner = Runner(db, settings, "w1", clock=lambda: clock[0], rng=random.Random(1))
    for _ in range(50):
        async with db.connect() as conn:
            due = await conn.scalar(text("SELECT min(run_after) FROM jobs WHERE status = 'queued'"))
        if due is None:
            return
        clock[0] = max(clock[0], due)
        await runner.run_once()
    raise AssertionError("jobs did not drain")


async def _findings(db) -> list[tuple]:
    async with db.connect() as conn:
        return [tuple(r) for r in await conn.execute(text(
            "SELECT finding_id, code, severity, evidence_event_ids FROM findings ORDER BY finding_id"))]  # fmt: skip


async def _run(db):
    async with db.connect() as conn:
        return (await conn.execute(text("SELECT * FROM runs"))).one()


async def test_a_sensitive_scope_change_recomputes_settled_runs(client, db, settings, signed_in) -> None:
    await send(client, signed_in, s1_denied())
    await settle(db, settings, signed_in.id)
    before = await _run(db)
    assert "excess_privilege" not in {f[1] for f in await _findings(db)}
    response = await client.patch(f"{API}/settings", json={"sensitive_scope_patterns": ["orders:*"]}, headers=ORIGIN)
    assert response.status_code == 200
    await _drain(db, settings)
    # orders-agent held orders:read and never used it (its refund was denied): now sensitive, so F3 fires.
    assert ("excess_privilege", "medium") in {(f[1], f[2]) for f in await _findings(db)}
    after = await _run(db)
    assert (after.state, after.settled_at) == ("settled", before.settled_at)
    assert after.findings_medium == before.findings_medium + 1
    async with db.connect() as conn:
        assert await conn.scalar(text("SELECT count(*) FROM jobs WHERE status = 'dead'")) == 0


async def test_a_change_that_does_not_touch_the_rules_queues_nothing(client, db, settings, signed_in) -> None:
    await client.patch(f"{API}/settings", json={"retention_days": 30}, headers=ORIGIN)
    await client.patch(
        f"{API}/settings", json={"identity_scopes": ["email", "offline_access", "openid", "profile"]}, headers=ORIGIN
    )  # fmt: skip  (the same set, in another order)
    async with db.connect() as conn:
        assert await conn.scalar(text("SELECT count(*) FROM jobs WHERE type LIKE 'recompute%'")) == 0


async def test_runs_settled_under_an_older_ruleset_are_recomputed(client, db, settings, signed_in) -> None:
    await send(client, signed_in, s1_denied())
    await settle(db, settings, signed_in.id)
    async with db.begin() as conn:
        assert await queue_stale_projects(conn, datetime.now(UTC)) == 0
        await conn.execute(text("UPDATE runs SET ruleset_version = '0.9.0'"))
        assert await queue_stale_projects(conn, datetime.now(UTC)) == 1
    await _drain(db, settings)
    assert (await _run(db)).ruleset_version == "1.0.0"


async def test_recompute_reproduces_the_settled_findings_including_exchange_evidence(client, db, settings,
                                                                                    signed_in) -> None:  # fmt: skip
    events = s1_denied()
    events[4]["data"]["hop_id"] = None  # an exchange linked only at settlement
    events[4]["span_id"] = "d1e2f3a4b5c6d7e8"
    await send(client, signed_in, events)
    await settle(db, settings, signed_in.id)
    settled = await _findings(db)
    assert any(events[4]["event_id"] in {str(e) for e in f[3]} for f in settled)
    async with db.begin() as conn:
        await recompute_run(conn, signed_in.id, ev.TRACE)
    assert await _findings(db) == settled


async def test_an_open_run_is_left_to_its_settle(client, db, signed_in) -> None:
    await send(client, signed_in, s1_denied())
    async with db.begin() as conn:
        await recompute_run(conn, signed_in.id, ev.TRACE)
    run = await _run(db)
    assert (run.state, run.settled_at) == ("open", None)


async def _jobs(db, type_: str) -> list:
    async with db.connect() as conn:
        return list(await conn.execute(text("SELECT * FROM jobs WHERE type = :t AND status = 'queued' "
                                            "ORDER BY run_after"), {"t": type_}))  # fmt: skip


async def test_an_identity_scope_change_queues_a_recompute(client, db, signed_in) -> None:
    await client.patch(f"{API}/settings", json={"identity_scopes": ["openid"]}, headers=ORIGIN)
    [job] = await _jobs(db, "recompute_ruleset")
    assert job.payload == {"stale_only": False}


async def test_recomputes_start_later_than_settles_and_are_spread_out(db, signed_in) -> None:
    from chainsight_server.jobs.recompute import DELAY_S, RATE, queue_runs

    async with db.begin() as conn:
        now = await conn.scalar(text("SELECT now()"))
        for i in range(RATE + 1):
            await conn.execute(text("""
                INSERT INTO runs (project_id, trace_id, root_span_id, started_at, ended_at, last_ingest_at, state,
                                  settled_at, status, ruleset_version)
                VALUES (:p, :t, :s, :n, :n, :n, 'settled', :n, 'verified', '1.0.0')"""),
                               {"p": signed_in.id, "t": f"{i:032x}", "s": f"{i:016x}", "n": now})  # fmt: skip
        assert await queue_runs(conn, signed_in.id, now, stale_only=True) == 0  # all on the current ruleset
        assert await queue_runs(conn, signed_in.id, now, stale_only=False) == RATE + 1
        assert await queue_runs(conn, signed_in.id, now, stale_only=False) == 0  # already queued
    jobs = await _jobs(db, "recompute_run")
    assert jobs[0].run_after == now + timedelta(seconds=DELAY_S)
    assert jobs[-1].run_after == now + timedelta(seconds=DELAY_S + 1)


async def test_only_older_rulesets_are_stale(client, db, settings, signed_in) -> None:
    await send(client, signed_in, s1_denied())
    await settle(db, settings, signed_in.id)
    for version, stale in (("1.10.0", False), ("0.10.0", True), ("1.0.0", False)):
        async with db.begin() as conn:
            await conn.execute(text("DELETE FROM jobs"))
            await conn.execute(text("UPDATE runs SET ruleset_version = :v"), {"v": version})
            assert await queue_stale_projects(conn, datetime.now(UTC)) == int(stale), version


def test_an_exchange_links_once_and_an_already_linked_hop_only_to_the_same_event() -> None:
    from chainsight_server.jobs.settle import link_exchanges
    from chainsight_server.projections.model import RunRows

    def ex(event_id: str, at: str) -> dict:
        return {"agent": "billing-agent", "event_id": event_id, "method": "rfc8693", "audience": "orders-agent",
                "subject_fp": "fp_s", "requested_scopes": ["a"], "granted_scopes": ["a"], "result_fp": "fp_r",
                "at": at}  # fmt: skip

    rows = RunRows(ev.TRACE)
    rows.hops["h1"] = {"hop_id": "h1", "from_agent": "billing-agent", "exchange": None,
                       "outbound_credential": {"fp": "fp_r", "kind": "exchanged"}}  # fmt: skip
    first = link_exchanges(rows, [ex("e1", "2026-12-09T00:00:00.000Z")])
    assert first == [("h1", "e1")]
    # Settled again: the same event matches (still cited); a different one with the same token does not.
    again = link_exchanges(rows, [ex("e1", "2026-12-09T00:00:00.000Z"), ex("e2", "2026-12-09T00:00:01.000Z")])
    assert again == [("h1", "e1")]
