"""Permissions aggregation and report (WS2-13)."""

import random
from datetime import timedelta

from sqlalchemy import text

from chainsight_server.findings.graph import ProjectRules
from chainsight_server.findings.usage import report_sets, run_usage
from chainsight_server.jobs.runner import Runner

from . import events as ev
from .test_findings import A, B, C, R, W, s1, s3, s7
from .test_projector import send
from .test_query import API, s1_denied, settle


def test_s1_usage_counts_the_dropped_request_as_requested() -> None:
    usage = run_usage(s1()[0])
    assert (usage[C].held, usage[C].used, usage[C].requested) == ({"openid", R}, {R}, set())
    assert dict(usage[C].kinds) == {"exchanged": 2}
    # B asked for orders:write for C's refund; the exchange dropped it and the refund was denied.
    assert (usage[B].held, usage[B].used, usage[B].requested) == ({R, W}, {R}, {R, W})
    assert usage[A].held == set()  # the user's credential is not the root agent's to narrow (as in F3)
    sets = report_sets(usage[B].held, usage[B].used, usage[B].requested, ProjectRules())
    assert (sets.requested_only, sets.unused) == ([W], [])


def test_s3_forwarded_token_leaves_broad_scopes_unused() -> None:
    usage = run_usage(s3()[0])
    sets = report_sets(usage[C].held, usage[C].used, usage[C].requested, ProjectRules())
    assert sets.unused == ["customers:read", "hr:read"]
    assert sets.sensitive_unused == ["customers:read", "hr:read"]
    assert sets.suggested == [R, W]
    assert usage[B].kinds["forwarded"] == 1


def test_s7_shared_own_credential_counts_as_held_by_each_agent() -> None:
    usage = run_usage(s7()[0])
    assert usage[B].held == usage[C].held == {R, W, "customers:read"}
    assert (usage[B].used, usage[C].used) == ({R}, {W})
    assert dict(usage[B].kinds) == {"own": 1}
    assert usage[A].used == set()


def test_report_sets_wildcards_identity_and_declared_needs() -> None:
    sets = report_sets(["orders:*", "openid", "hr:read"], ["orders:read"], [], ProjectRules(),
                       declared_needs=["reports:read"])  # fmt: skip
    assert sets.unused == ["hr:read"]  # orders:* covers a used scope; openid is an identity scope
    assert sets.suggested == ["orders:read", "reports:read"]
    assert sets.sensitive_unused == ["hr:read"]


async def _aggregate(db, settings) -> None:
    """Run the aggregation jobs that settling queued (they wait DELAY after the settle)."""
    async with db.connect() as conn:
        due = await conn.scalar(text("SELECT max(run_after) FROM jobs WHERE type = 'aggregate_permissions'"))
    runner = Runner(db, settings, "w1", clock=lambda: due + timedelta(seconds=1), rng=random.Random(1))
    while await runner.run_once():
        pass


async def test_settle_queues_aggregation_and_report_reads_it(client, db, settings, signed_in) -> None:
    await send(client, signed_in, s1_denied())
    await settle(db, settings, signed_in.id)
    async with db.connect() as conn:
        assert await conn.scalar(text("SELECT count(*) FROM jobs WHERE type = 'aggregate_permissions' "
                                      "AND status = 'queued'")) == 1  # fmt: skip
    await _aggregate(db, settings)
    async with db.connect() as conn:
        rows = {(r.agent, r.scope): (r.held_runs, r.used_runs, r.requested_runs) for r in await conn.execute(
            text("SELECT * FROM permission_usage_daily WHERE project_id = :p"), {"p": signed_in.id})}  # fmt: skip
    # s1_denied has no orders.get step: only the refund, which the tool denied.
    assert rows[("orders-agent", "orders:read")] == (1, 0, 0)
    assert rows[("billing-agent", "orders:write")] == (1, 0, 1)

    response = await client.get(f"{API}/permissions", params={"window": "7d"})
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "private, no-cache"
    body = response.json()
    assert body["window"]["label"] == "7d" and set(body["window"]) == {"label", "from", "to"}
    agents = {a["agent"]: a for a in body["agents"]}
    assert list(agents) == sorted(agents)
    orders = agents["orders-agent"]
    assert (orders["granted"], orders["used"], orders["unused"]) == (["openid", "orders:read"], [], ["orders:read"])
    assert (orders["runs_observed"], orders["confidence"]) == (1, "low")
    assert orders["last_seen"].endswith("Z")
    billing = agents["billing-agent"]
    assert billing["requested_only"] == ["orders:write"]
    assert billing["credential_kinds"] == {"exchanged": 1}
    assert "orders:write" in body["scopes"] and body["scopes"] == sorted(body["scopes"])


async def test_aggregation_replaces_the_day_and_is_idempotent(client, db, settings, signed_in) -> None:
    await send(client, signed_in, s1_denied())
    await settle(db, settings, signed_in.id)
    await _aggregate(db, settings)
    from chainsight_server.jobs.permissions import aggregate_day, day_of

    async with db.connect() as conn:
        started = await conn.scalar(text("SELECT started_at FROM runs WHERE trace_id = :t"), {"t": ev.TRACE})
        before = list(await conn.execute(text("SELECT * FROM permission_usage_daily ORDER BY agent, scope")))
    async with db.begin() as conn:
        assert await aggregate_day(conn, signed_in.id, day_of(started), started + timedelta(hours=1)) == 1
    async with db.connect() as conn:
        assert list(await conn.execute(text("SELECT * FROM permission_usage_daily ORDER BY agent, scope"))) == before
    async with db.begin() as conn:  # the run is gone: the day is rewritten empty
        await conn.execute(text("DELETE FROM runs WHERE trace_id = :t"), {"t": ev.TRACE})
        assert await aggregate_day(conn, signed_in.id, day_of(started), started + timedelta(hours=1)) == 0
        assert await conn.scalar(text("SELECT count(*) FROM agent_usage_daily")) == 0


async def test_report_window_validation_and_empty_project(client, db, signed_in) -> None:
    assert (await client.get(f"{API}/permissions", params={"window": "90d"})).status_code == 422
    body = (await client.get(f"{API}/permissions")).json()
    assert (body["window"]["label"], body["agents"], body["scopes"]) == ("30d", [], [])
    assert body["ruleset_version"] == "1.0.0"


async def test_report_needs_membership(client, db) -> None:
    assert (await client.get(f"{API}/permissions")).status_code == 401


async def test_a_day_retention_may_have_purged_is_never_rebuilt(client, db, settings, signed_in) -> None:
    from chainsight_server.jobs.permissions import aggregate_day, day_of

    await send(client, signed_in, s1_denied())
    await settle(db, settings, signed_in.id)
    await _aggregate(db, settings)
    async with db.begin() as conn:
        started = await conn.scalar(text("SELECT started_at FROM runs WHERE trace_id = :t"), {"t": ev.TRACE})
        await conn.execute(text("DELETE FROM runs WHERE trace_id = :t"), {"t": ev.TRACE})  # as a purge would
        assert await aggregate_day(conn, signed_in.id, day_of(started), started + timedelta(days=15)) is None
        assert await conn.scalar(text("SELECT count(*) FROM agent_usage_daily")) > 0


async def test_a_run_moved_to_an_earlier_day_requeues_its_old_day(client, db, settings, signed_in) -> None:
    from chainsight_server.jobs.permissions import day_of

    events = s1_denied()
    await send(client, signed_in, events)
    async with db.connect() as conn:
        started = await conn.scalar(text("SELECT started_at FROM runs WHERE trace_id = :t"), {"t": ev.TRACE})
    earlier = (started - timedelta(days=1)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    await send(client, signed_in, [ev.clone(events[-1], event_id=ev.uuid7(), occurred_at=earlier)])
    async with db.connect() as conn:
        keys = {
            r.dedupe_key
            for r in await conn.execute(
                text("SELECT dedupe_key FROM jobs WHERE type = 'aggregate_permissions' AND status = 'queued'")
            )
        }
    assert day_of(started).isoformat() in keys


async def test_report_lists_run_findings_that_name_the_agent(client, db, settings, signed_in) -> None:
    await send(client, signed_in, s1_denied())
    await settle(db, settings, signed_in.id)
    await _aggregate(db, settings)
    async with db.begin() as conn:
        await conn.execute(text("""
            INSERT INTO findings (project_id, scope, trace_id, finding_id, rule, code, severity, subject_type,
                                  subject_id, title, explanation, suggested_fix, scopes, agents, evidence_event_ids,
                                  ruleset_version)
            VALUES (:p, 'run', :t, 'fnd_000000000001', 'F3', 'excess_privilege', 'low', 'agent', 'orders-agent',
                    'orders-agent holds x', '', '', '{}', '{orders-agent}', ARRAY[CAST(:e AS uuid)], '1.0.0')"""),
                           {"p": signed_in.id, "t": ev.TRACE, "e": ev.uuid7()})  # fmt: skip
    agents = {a["agent"]: a for a in (await client.get(f"{API}/permissions")).json()["agents"]}
    assert agents["orders-agent"]["findings"] == [{"finding_id": "fnd_000000000001", "trace_id": ev.TRACE,
                                                   "code": "excess_privilege", "severity": "low",
                                                   "title": "orders-agent holds x"}]  # fmt: skip
    assert agents["billing-agent"]["findings"] == []  # authority_lost is not a permissions finding


async def test_report_is_404_for_a_project_the_user_is_not_in(client, db, signed_in) -> None:
    from .test_ingest_api import make_project

    await make_project(db, "other-team")
    assert (await client.get("/api/v1/projects/other-team/permissions")).status_code == 404
