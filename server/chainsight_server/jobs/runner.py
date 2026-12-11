"""Claim jobs and run their handlers (backend-design §6).

Each job runs in its own transaction together with marking it done, so a crash leaves it
`running` until the lease expires and another worker re-queues it.
"""

import asyncio
import contextlib
import logging
import random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime

from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from ..auth.sessions import purge_expired_sessions
from ..settings import Settings
from . import queue
from .permissions import JOB_TYPE as AGGREGATE
from .permissions import aggregate_day
from .queue import Job
from .recompute import RULESET_JOB, RUN_JOB, queue_runs, queue_stale_projects
from .retention import JOB_TYPE as PURGE
from .retention import purge_batch, schedule_daily
from .settle import recompute_run, settle_run, settle_window

log = logging.getLogger(__name__)

Clock = Callable[[], datetime]
# A handler returns None when done, or a time to run again (not a failure).
Handler = Callable[[AsyncConnection, Job, Settings, datetime], Awaitable[datetime | None]]


async def _settle(conn: AsyncConnection, job: Job, settings: Settings, now: datetime) -> datetime | None:
    window = await settle_window(conn, job.project_id, settings.settle_quiet_s, settings.settle_max_age_s)
    return await settle_run(conn, job.project_id, job.payload["trace_id"], window, now)


async def _aggregate(conn: AsyncConnection, job: Job, settings: Settings, now: datetime) -> datetime | None:
    await aggregate_day(conn, job.project_id, date.fromisoformat(job.payload["day"]), now)
    return None


async def _purge(conn: AsyncConnection, job: Job, settings: Settings, now: datetime) -> datetime | None:
    return now if await purge_batch(conn, job.project_id, now) else None


async def _recompute_run(conn: AsyncConnection, job: Job, settings: Settings, now: datetime) -> datetime | None:
    await recompute_run(conn, job.project_id, job.payload["trace_id"])
    return None


async def _recompute_ruleset(conn: AsyncConnection, job: Job, settings: Settings, now: datetime) -> datetime | None:
    await queue_runs(conn, job.project_id, now, stale_only=bool(job.payload.get("stale_only")))
    return None


HANDLERS: dict[str, Handler] = {
    "settle_run": _settle, AGGREGATE: _aggregate, PURGE: _purge, RUN_JOB: _recompute_run,
    RULESET_JOB: _recompute_ruleset,
}  # fmt: skip


def utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass
class Runner:
    engine: AsyncEngine
    settings: Settings
    worker_id: str
    clock: Clock = utcnow
    rng: random.Random | None = None

    async def run_once(self) -> int:
        """Recover expired leases, claim one batch and run it. Returns the number of jobs claimed."""
        async with self.engine.begin() as conn:
            recovered = await queue.recover_expired(conn, self.clock(), self.settings.job_lease_s)
        if recovered:
            log.warning("jobs: re-queued %d job(s) with an expired lease", recovered)
        async with self.engine.begin() as conn:
            # No more than can start at once: a claimed job's lease runs while it waits for a slot.
            batch = min(self.settings.worker_batch_size, self.settings.worker_concurrency)
            jobs = await queue.claim(conn, self.worker_id, self.clock(), batch)
        limit = asyncio.Semaphore(self.settings.worker_concurrency)

        async def run(job: Job) -> None:
            async with limit:
                await self.process(job)

        await asyncio.gather(*(run(j) for j in jobs))
        return len(jobs)

    async def process(self, job: Job) -> None:
        handler = HANDLERS.get(job.type)
        try:
            if handler is None:
                raise NotImplementedError(f"no handler for job type {job.type!r}")
            async with self.engine.begin() as conn:
                retry_at = await handler(conn, job, self.settings, self.clock())
                if retry_at is None:
                    await queue.succeed(conn, job, self.clock())
                else:
                    await queue.requeue(conn, job, retry_at, keep_attempts=False)
        except Exception as exc:
            log.exception("jobs: %s %d failed (attempt %d of %d)", job.type, job.job_id, job.attempts,
                          job.max_attempts)  # fmt: skip
            async with self.engine.begin() as conn:
                dead = await queue.fail(conn, job, f"{type(exc).__name__}: {exc}", self.clock(), self.rng)
            if dead:
                log.error("jobs: %s %d is dead after %d attempts", job.type, job.job_id, job.attempts)

    async def run_forever(self, stop: asyncio.Event) -> None:
        poll = self.settings.worker_poll_interval_ms / 1000
        last_purge: datetime | None = None
        try:
            async with self.engine.begin() as conn:
                if queued := await queue_stale_projects(conn, self.clock()):
                    log.info("jobs: queued a ruleset recompute for %d project(s)", queued)
        except Exception:  # not fatal: the next start tries again
            log.exception("jobs: could not check for runs settled under another ruleset")
        while not stop.is_set():
            try:
                claimed = await self.run_once()
                now = self.clock()
                if last_purge is None or (now - last_purge).total_seconds() > 3600:
                    async with self.engine.begin() as conn:
                        await queue.purge_finished(conn, now)
                        await purge_expired_sessions(conn, now, self.settings.session_idle_ttl_s)
                        await schedule_daily(conn, now.astimezone(UTC).date(), now)
                    last_purge = now
            except Exception:  # the database may be briefly unavailable: keep polling
                log.exception("jobs: poll failed")
                claimed = 0
            if claimed < min(self.settings.worker_batch_size, self.settings.worker_concurrency):
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), timeout=poll)
