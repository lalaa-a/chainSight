"""Job queue (WS2-07): dedupe, claim, retry with backoff, dead letters, lease recovery."""

import asyncio
import random
from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from chainsight_server.jobs import queue
from chainsight_server.jobs.runner import Runner

from .test_ingest_api import make_project

T0 = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)


async def _jobs(db: AsyncEngine) -> list:
    async with db.connect() as conn:
        return list(await conn.execute(text("SELECT * FROM jobs ORDER BY job_id")))


async def _enqueue(db: AsyncEngine, project_id, key: str = "k", at: datetime = T0, type_: str = "settle_run") -> None:
    async with db.begin() as conn:
        await queue.enqueue(conn, project_id, type_, key, {"trace_id": key}, at, max_attempts=3)


async def _claim(db: AsyncEngine, now: datetime = T0, worker: str = "w1") -> list[queue.Job]:
    async with db.begin() as conn:
        return await queue.claim(conn, worker, now, 10)


async def test_one_queued_job_per_key_at_the_earlier_time(db) -> None:
    project = await make_project(db)
    await _enqueue(db, project.id, at=T0 + timedelta(seconds=30))
    await _enqueue(db, project.id, at=T0 + timedelta(seconds=10))
    await _enqueue(db, project.id, at=T0 + timedelta(seconds=20))
    [job] = await _jobs(db)
    assert job.run_after == T0 + timedelta(seconds=10) and job.status == "queued"


async def test_claim_takes_only_due_jobs(db) -> None:
    project = await make_project(db)
    await _enqueue(db, project.id, "due", T0)
    await _enqueue(db, project.id, "later", T0 + timedelta(minutes=1))
    [job] = await _claim(db)
    assert job.dedupe_key == "due" and job.attempts == 1
    assert await _claim(db) == []


async def test_concurrent_claims_never_share_a_job(db) -> None:
    project = await make_project(db)
    for i in range(20):
        await _enqueue(db, project.id, f"k{i}")
    batches = await asyncio.gather(*(_claim(db, worker=f"w{i}") for i in range(4)))
    ids = [j.job_id for batch in batches for j in batch]
    assert len(ids) == len(set(ids)) == 20


async def test_failure_backs_off_then_goes_dead(db) -> None:
    project = await make_project(db)
    await _enqueue(db, project.id)
    now = T0
    for attempt in (1, 2):
        [job] = await _claim(db, now)
        async with db.begin() as conn:
            assert not await queue.fail(conn, job, "boom", now, random.Random(1))
        [row] = await _jobs(db)
        assert row.status == "queued" and row.attempts == attempt and row.last_error == "boom"
        delay = (row.run_after - now).total_seconds()
        assert 30 * 2 ** (attempt - 1) * 0.8 <= delay <= 30 * 2 ** (attempt - 1) * 1.2
        now = row.run_after
    [job] = await _claim(db, now)
    async with db.begin() as conn:
        assert await queue.fail(conn, job, "boom" * 500, now)
    [row] = await _jobs(db)
    assert row.status == "dead" and row.finished_at == now and len(row.last_error) == 1000


def test_backoff_is_capped() -> None:
    assert queue.backoff(50, random.Random(0)) <= timedelta(minutes=15) * 1.2


async def test_a_failed_job_merges_into_its_queued_twin(db) -> None:
    project = await make_project(db)
    await _enqueue(db, project.id)
    [job] = await _claim(db)
    await _enqueue(db, project.id, at=T0 + timedelta(hours=1))  # ingest queued a new one meanwhile
    async with db.begin() as conn:
        await queue.fail(conn, job, "boom", T0, random.Random(1))
    [row] = await _jobs(db)
    assert row.status == "queued" and row.attempts == 1 and row.last_error == "boom"
    assert row.run_after < T0 + timedelta(minutes=1)  # the earlier of the two times


async def test_expired_lease_is_requeued(db) -> None:
    project = await make_project(db)
    await _enqueue(db, project.id)
    await _claim(db, T0)
    async with db.begin() as conn:
        assert await queue.recover_expired(conn, T0 + timedelta(seconds=60), lease_s=120) == 0
    async with db.begin() as conn:
        assert await queue.recover_expired(conn, T0 + timedelta(seconds=121), lease_s=120) == 1
    [row] = await _jobs(db)
    assert row.status == "queued" and row.locked_by is None and "lease" in row.last_error


async def test_runner_dead_letters_an_unknown_job_type(db, settings, monkeypatch) -> None:
    from chainsight_server.jobs import runner as runner_module

    # Every type the schema allows has a handler now: take one away.
    monkeypatch.setattr(runner_module, "HANDLERS", {k: v for k, v in runner_module.HANDLERS.items()
                                                    if k != "recompute_ruleset"})  # fmt: skip
    project = await make_project(db)
    await _enqueue(db, project.id, type_="recompute_ruleset")
    clock = [T0]
    runner = Runner(db, settings, "w1", clock=lambda: clock[0], rng=random.Random(1))
    for _ in range(3):
        assert await runner.run_once() == 1
        [row] = await _jobs(db)
        clock[0] = max(clock[0], row.run_after)
    assert row.status == "dead" and "NotImplementedError" in row.last_error


async def test_a_worker_that_lost_its_lease_cannot_touch_the_job(db) -> None:
    project = await make_project(db)
    await _enqueue(db, project.id)
    [stale] = await _claim(db, T0, worker="slow")
    async with db.begin() as conn:
        await queue.recover_expired(conn, T0 + timedelta(seconds=121), lease_s=120)
    [fresh] = await _claim(db, T0 + timedelta(minutes=5), worker="fast")
    async with db.begin() as conn:
        await queue.succeed(conn, stale, T0)
        assert not await queue.fail(conn, stale, "late", T0)
        await queue.requeue(conn, stale, T0, keep_attempts=False)
    [row] = await _jobs(db)
    assert (row.status, row.locked_by, row.attempts) == ("running", "fast", fresh.attempts)
    async with db.begin() as conn:
        await queue.succeed(conn, fresh, T0)
    assert (await _jobs(db))[0].status == "succeeded"


async def test_run_later_with_a_queued_twin_gives_the_attempt_back(db) -> None:
    project = await make_project(db)
    await _enqueue(db, project.id)
    [job] = await _claim(db)
    await _enqueue(db, project.id, at=T0 + timedelta(minutes=10))
    async with db.begin() as conn:
        await queue.requeue(conn, job, T0 + timedelta(minutes=2), keep_attempts=False)
    [row] = await _jobs(db)
    assert (row.status, row.attempts, row.run_after) == ("queued", 0, T0 + timedelta(minutes=2))


async def test_lease_expiry_on_the_last_attempt_is_dead(db) -> None:
    project = await make_project(db)
    await _enqueue(db, project.id)  # max_attempts 3
    now = T0
    for _ in range(3):
        assert len(await _claim(db, now)) == 1
        now += timedelta(hours=1)
        async with db.begin() as conn:
            await queue.recover_expired(conn, now, lease_s=120)
        now = max(now, (await _jobs(db))[0].run_after)
    [row] = await _jobs(db)
    assert row.status == "dead" and row.attempts == 3


async def test_ingest_does_not_cut_a_retry_backoff_short(db) -> None:
    project = await make_project(db)
    async with db.begin() as conn:
        await conn.execute(text("INSERT INTO runs (project_id, trace_id, started_at) VALUES (:p, :t, :at)"),
                           {"p": project.id, "t": "a" * 32, "at": T0})  # fmt: skip
        await queue.enqueue_settle(conn, project.id, ["a" * 32], T0, 900)
    [job] = await _claim(db, T0 + timedelta(seconds=10))
    async with db.begin() as conn:
        await queue.fail(conn, job, "boom", T0 + timedelta(seconds=10), random.Random(1))
    backoff_until = (await _jobs(db))[0].run_after
    async with db.begin() as conn:
        await queue.enqueue_settle(conn, project.id, ["a" * 32], T0 + timedelta(seconds=11), 900)
    assert (await _jobs(db))[0].run_after == backoff_until


async def test_runner_claims_no_more_than_it_can_start(db, settings) -> None:
    project = await make_project(db)
    for i in range(10):
        await _enqueue(db, project.id, f"k{i}", type_="purge_retention")
    runner = Runner(db, settings, "w1", clock=lambda: T0, rng=random.Random(1))
    assert await runner.run_once() == settings.worker_concurrency
