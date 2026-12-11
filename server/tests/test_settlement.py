"""Settlement (WS2-07, WS2-08): debounced settle jobs, settle conditions, final status, re-opening."""

import random
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from chainsight_server.jobs.runner import Runner
from chainsight_server.jobs.settle import SettleWindow, link_exchanges, mark_shared, next_settle_time
from chainsight_server.projections.model import RunRows, new_hop, new_run, new_step

from . import events as ev
from .test_ingest_api import make_project
from .test_projector import scenario, send


async def _run(db: AsyncEngine, project_id) -> Any:
    async with db.connect() as conn:
        return (await conn.execute(text("SELECT * FROM runs WHERE project_id = :p"), {"p": project_id})).one()


async def _queued(db: AsyncEngine, project_id) -> list:
    async with db.connect() as conn:
        return list(await conn.execute(
            text("SELECT * FROM jobs WHERE project_id = :p AND status = 'queued' AND type = 'settle_run'"),
            {"p": project_id}))  # fmt: skip


def _runner(db: AsyncEngine, settings, at: datetime) -> Runner:
    return Runner(db, settings, "w1", clock=lambda: at, rng=random.Random(1))


async def test_ingest_queues_one_debounced_settle_job(client, db) -> None:
    project = await make_project(db)
    events = scenario()
    await send(client, project, events[:5])
    first = (await _queued(db, project.id))[0].run_after
    await send(client, project, events[5:])
    [job] = await _queued(db, project.id)
    assert job.type == "settle_run" and job.dedupe_key == ev.TRACE and job.payload == {"trace_id": ev.TRACE}
    assert job.run_after >= first
    run = await _run(db, project.id)
    assert job.run_after == run.last_ingest_at + timedelta(seconds=10)


async def test_terminal_root_claim_settles_after_the_quiet_window(client, db, settings) -> None:
    project = await make_project(db)
    await send(client, project, scenario())
    last = (await _run(db, project.id)).last_ingest_at
    assert await _runner(db, settings, last + timedelta(seconds=9)).run_once() == 0
    assert await _runner(db, settings, last + timedelta(seconds=10)).run_once() == 1
    run = await _run(db, project.id)
    assert (run.state, run.status, run.ruleset_version) == ("settled", "verified", "1.0.0")
    assert run.settled_at == last + timedelta(seconds=10)
    assert await _queued(db, project.id) == []


async def test_without_a_root_claim_the_job_waits_for_the_long_quiet(client, db, settings) -> None:
    project = await make_project(db)
    await send(client, project, scenario()[:-1])  # no run claim
    last = (await _run(db, project.id)).last_ingest_at
    assert await _runner(db, settings, last + timedelta(seconds=10)).run_once() == 1
    [job] = await _queued(db, project.id)
    assert job.run_after == last + timedelta(seconds=settings.settle_quiet_s)
    assert job.attempts == 0  # asking to run later is not a failed attempt
    assert (await _run(db, project.id)).state == "open"
    await _runner(db, settings, job.run_after).run_once()
    assert (await _run(db, project.id)).state == "settled"


async def test_a_run_older_than_the_maximum_age_settles_at_once(client, db, settings) -> None:
    project = await make_project(db)
    old = scenario()[:-1]
    for e in old:
        shifted = datetime.fromisoformat(e["occurred_at"].replace("Z", "+00:00")) - timedelta(minutes=20)
        e["occurred_at"] = shifted.isoformat(timespec="milliseconds").replace("+00:00", "Z")
    await send(client, project, old)
    [job] = await _queued(db, project.id)
    assert job.run_after < datetime.now(UTC)
    await _runner(db, settings, datetime.now(UTC)).run_once()
    assert (await _run(db, project.id)).state == "settled"


async def test_a_denied_step_fails_the_run(client, db, settings) -> None:
    project = await make_project(db)
    events = [e for i, e in enumerate(scenario()) if i not in (9, 10, 11)]  # no retry
    await send(client, project, events)
    last = (await _run(db, project.id)).last_ingest_at
    await _runner(db, settings, last + timedelta(seconds=10)).run_once()
    run = await _run(db, project.id)
    assert (run.state, run.status, run.steps_contradicted) == ("settled", "failed", 1)


async def test_a_late_event_reopens_the_run_and_queues_a_new_job(client, db, settings) -> None:
    project = await make_project(db)
    events = scenario()
    await send(client, project, events)
    last = (await _run(db, project.id)).last_ingest_at
    await _runner(db, settings, last + timedelta(seconds=10)).run_once()
    late = ev.clone(events[-1], event_id=ev.uuid7(), seq=50)
    await send(client, project, [late])
    run = await _run(db, project.id)
    assert (run.state, run.status, run.settled_at) == ("open", "running", None)
    [job] = await _queued(db, project.id)
    await _runner(db, settings, job.run_after).run_once()
    assert (await _run(db, project.id)).state == "settled"


async def test_an_exchange_sent_without_hop_id_is_linked_at_settlement(client, db, settings) -> None:
    project = await make_project(db)
    events = scenario()
    unlinked = events[4]
    unlinked["data"]["hop_id"] = None
    unlinked["span_id"] = "d1e2f3a4b5c6d7e8"
    await send(client, project, events)
    async with db.connect() as conn:
        before = await conn.scalar(text("SELECT exchange FROM hops WHERE hop_id = :h"), {"h": ev.HOP2})
    assert before is None
    last = (await _run(db, project.id)).last_ingest_at
    await _runner(db, settings, last + timedelta(seconds=10)).run_once()
    async with db.connect() as conn:
        after = await conn.scalar(text("SELECT exchange FROM hops WHERE hop_id = :h"), {"h": ev.HOP2})
    assert after["result_fp"] == "fp_3f9a1c07b2e4d5a6c8e1" and after["method"] == "rfc8693"


# --- pure -----------------------------------------------------------------------------------

T0 = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
WINDOW = SettleWindow(settle_after_s=10, quiet_s=120, max_age_s=900)


def _open_run(claim: str | None, last: datetime, started: datetime = T0) -> dict[str, Any]:
    run = new_run(ev.TRACE, started, last)
    run["root_claim"] = claim
    return run


def test_settle_conditions() -> None:
    last = T0 + timedelta(seconds=30)
    for claim in ("completed", "failed", "indeterminate"):
        assert next_settle_time(_open_run(claim, last), WINDOW, last + timedelta(seconds=10)) is None
        assert next_settle_time(_open_run(claim, last), WINDOW, last) == last + timedelta(seconds=10)
    for claim in (None, "running"):
        assert next_settle_time(_open_run(claim, last), WINDOW, last + timedelta(seconds=10)) == last + timedelta(
            seconds=120
        )
        assert next_settle_time(_open_run(claim, last), WINDOW, last + timedelta(seconds=120)) is None
    busy = _open_run("running", T0 + timedelta(seconds=899))
    assert next_settle_time(busy, WINDOW, T0 + timedelta(seconds=899)) == T0 + timedelta(seconds=900)
    assert next_settle_time(busy, WINDOW, T0 + timedelta(seconds=900)) is None
    # never in the past and at least a second ahead
    assert next_settle_time(_open_run(None, last), WINDOW, last + timedelta(seconds=119.5)) == last + timedelta(
        seconds=120.5
    )


def test_one_own_credential_used_by_two_agents_is_shared() -> None:
    rows = RunRows(ev.TRACE)
    own = {**ev.credential("fp_5555aaaa6666bbbb7777", "own"), "reported_kind": "own"}
    hop = rows.hops[ev.HOP1] = {**new_hop(ev.TRACE, ev.HOP1), "from_agent": "billing-agent",
                                "outbound_credential": dict(own)}  # fmt: skip
    step = rows.steps[ev.STEP_REFUND] = {**new_step(ev.TRACE, ev.STEP_REFUND), "agent": "orders-agent",
                                         "outbound_credential": dict(own)}  # fmt: skip
    other_cred = {**own, "fp": "fp_0000111122223333aaaa"}
    other = rows.steps["aaaabbbbccccdddd"] = {**new_step(ev.TRACE, "aaaabbbbccccdddd"), "agent": "orders-agent",
                                              "outbound_credential": other_cred}  # fmt: skip
    mark_shared(rows)
    assert hop["outbound_credential"]["kind"] == step["outbound_credential"]["kind"] == "shared"
    assert other["outbound_credential"]["kind"] == "own"


async def test_shared_survives_a_second_settlement(client, db, settings) -> None:
    project = await make_project(db)
    events = scenario()
    svc = ev.credential("fp_5555aaaa6666bbbb7777", "own")
    events[3]["data"]["credential"] = svc  # billing-agent calls orders-agent with its service key
    events[6]["data"]["credential"] = svc  # orders-agent calls the tool with the same key
    await send(client, project, events)
    last = (await _run(db, project.id)).last_ingest_at
    await _runner(db, settings, last + timedelta(seconds=10)).run_once()

    async def kinds() -> tuple[str, str]:
        async with db.connect() as conn:
            hop = await conn.scalar(text("SELECT outbound_credential FROM hops WHERE hop_id = :h"), {"h": ev.HOP2})
            step = await conn.scalar(text("SELECT outbound_credential FROM steps WHERE step_id = :s"),
                                     {"s": ev.STEP_REFUND})  # fmt: skip
        return hop["kind"], step["kind"]

    assert await kinds() == ("shared", "shared")
    await send(client, project, [ev.clone(events[-1], event_id=ev.uuid7(), seq=60)])
    [job] = await _queued(db, project.id)
    await _runner(db, settings, job.run_after).run_once()
    assert await kinds() == ("shared", "shared")


async def test_settling_s1_stores_the_oracle_findings(client, db, settings) -> None:
    """S1 through the API and the worker: authority lost at billing → orders, and a contradicted claim."""
    project = await make_project(db)
    events = [e for i, e in enumerate(scenario()) if i not in (9, 10, 11)]
    await send(client, project, events)
    last = (await _run(db, project.id)).last_ingest_at
    await _runner(db, settings, last + timedelta(seconds=10)).run_once()
    async with db.connect() as conn:
        rows = list(await conn.execute(text("SELECT * FROM findings WHERE project_id = :p ORDER BY finding_row_id"),
                                       {"p": project.id}))  # fmt: skip
    assert [(f.code, f.severity, f.subject_type, f.subject_id) for f in rows] == [
        ("authority_lost", "high", "hop", ev.HOP2),
        ("claim_contradicted", "high", "step", ev.STEP_REFUND),
    ]
    assert rows[0].title == "orders:write was removed at billing-agent → orders-agent"
    assert all(len(f.evidence_event_ids) >= 2 for f in rows)
    run = await _run(db, project.id)
    assert (run.status, run.findings_high, run.top_finding_code) == ("failed", 2, "authority_lost")
    assert run.summary.startswith("orders:write was removed at billing-agent → orders-agent, and ")

    # Re-settling after a late event gives the same findings with the same ids.
    await send(client, project, [ev.clone(events[-1], event_id=ev.uuid7(), seq=70)])
    [job] = await _queued(db, project.id)
    await _runner(db, settings, job.run_after).run_once()
    async with db.connect() as conn:
        again = list(await conn.scalars(text("SELECT finding_id FROM findings WHERE project_id = :p "
                                             "ORDER BY finding_row_id"), {"p": project.id}))  # fmt: skip
    assert again == [f.finding_id for f in rows]


def test_link_exchanges_reports_what_it_linked() -> None:
    rows = RunRows(ev.TRACE)
    rows.hops[ev.HOP2] = {**new_hop(ev.TRACE, ev.HOP2), "from_agent": "billing-agent",
                          "outbound_credential": {"fp": "fp_x", "kind": "exchanged"}}  # fmt: skip
    exchange = {"agent": "billing-agent", "event_id": "e1", "method": "rfc8693", "audience": "orders-agent",
                "subject_fp": "fp_s", "requested_scopes": [], "granted_scopes": [], "result_fp": "fp_x",
                "at": "2026-12-09T00:00:00.000Z"}  # fmt: skip
    other = {**exchange, "event_id": "e2", "agent": "orders-agent"}
    assert link_exchanges(rows, [exchange, other]) == [(ev.HOP2, "e1")]
    assert rows.hops[ev.HOP2]["exchange"]["result_fp"] == "fp_x" and "event_id" not in rows.hops[ev.HOP2]["exchange"]
