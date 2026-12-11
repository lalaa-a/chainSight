"""The `jobs` table as a queue (backend-design §6, database-schema §6).

At most one *queued* job exists per `(project_id, type, dedupe_key)` (partial unique index).
A running job that has to go back in the queue therefore merges into a queued twin when
one exists: the twin keeps the earlier `run_after` and the higher attempt count, and the
running row is removed. Handlers rebuild derived state from stored rows, so running the
merged job once does the work of both.
"""

import json
import random
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

BACKOFF_BASE_S = 30
BACKOFF_MAX_S = 15 * 60
BACKOFF_JITTER = 0.2
MAX_ERROR_CHARS = 1000


@dataclass(frozen=True, slots=True)
class Job:
    job_id: int
    project_id: uuid.UUID
    type: str
    dedupe_key: str
    payload: dict[str, Any]
    attempts: int
    max_attempts: int
    locked_by: str | None = None  # with `attempts`, the claim this copy of the job holds


def _job(row: Any) -> Job:
    payload = row.payload if isinstance(row.payload, dict) else json.loads(row.payload)
    return Job(row.job_id, row.project_id, row.type, row.dedupe_key, payload, row.attempts, row.max_attempts,
               row.locked_by)  # fmt: skip


async def _still_ours(conn: AsyncConnection, job: Job) -> bool:
    """Lock the job row if this claim still holds it. False when the lease expired and the job was
    re-queued or claimed again: the caller then drops its result quietly."""
    owned = await conn.scalar(
        text("SELECT job_id FROM jobs WHERE job_id = :id AND status = 'running' AND locked_by IS NOT DISTINCT FROM :w "
             "AND attempts = :n FOR UPDATE"),
        {"id": job.job_id, "w": job.locked_by, "n": job.attempts},
    )  # fmt: skip
    return owned is not None


_ENQUEUE = text("""
INSERT INTO jobs (project_id, type, dedupe_key, payload, run_after, max_attempts)
VALUES (:p, :type, :key, CAST(:payload AS jsonb), :run_after, :max_attempts)
ON CONFLICT (project_id, type, dedupe_key) WHERE status = 'queued'
DO UPDATE SET run_after = least(jobs.run_after, EXCLUDED.run_after)
""")


async def enqueue(
    conn: AsyncConnection,
    project_id: uuid.UUID,
    type_: str,
    dedupe_key: str,
    payload: dict[str, Any],
    run_after: datetime,
    max_attempts: int = 5,
) -> None:
    """Queue a job; if a queued twin exists it runs at the earlier of the two times."""
    await conn.execute(_ENQUEUE, {"p": project_id, "type": type_, "key": dedupe_key, "payload": json.dumps(payload),
                                  "run_after": run_after, "max_attempts": max_attempts})  # fmt: skip


# One settle job per touched run, pushed back by every batch (debounce) but never past the
# run's maximum age, so a run that never goes quiet still settles (backend-design §5).
_ENQUEUE_SETTLE = text("""
INSERT INTO jobs (project_id, type, dedupe_key, payload, run_after, max_attempts)
SELECT r.project_id, 'settle_run', r.trace_id, jsonb_build_object('trace_id', r.trace_id),
       least(CAST(:now AS timestamptz) + make_interval(secs => p.settle_after_s),
             r.started_at + make_interval(secs => :max_age_s)),
       :max_attempts
FROM runs r JOIN projects p USING (project_id)
WHERE r.project_id = :p AND r.trace_id = ANY(CAST(:traces AS text[]))
ORDER BY r.trace_id
ON CONFLICT (project_id, type, dedupe_key) WHERE status = 'queued'
DO UPDATE SET run_after = CASE WHEN jobs.attempts > 0 THEN greatest(jobs.run_after, EXCLUDED.run_after)
                               ELSE EXCLUDED.run_after END  -- never cut a retry's backoff short
""")


async def enqueue_settle(
    conn: AsyncConnection,
    project_id: uuid.UUID,
    trace_ids: Sequence[str],
    now: datetime,
    max_age_s: int,
    max_attempts: int = 5,
) -> None:
    if trace_ids:
        await conn.execute(_ENQUEUE_SETTLE, {"p": project_id, "traces": sorted(set(trace_ids)), "now": now,
                                             "max_age_s": max_age_s, "max_attempts": max_attempts})  # fmt: skip


# MATERIALIZED: the subquery runs once, so the UPDATE can never claim more than :batch rows.
_CLAIM = text("""
WITH due AS MATERIALIZED (
    SELECT job_id FROM jobs
    WHERE status = 'queued' AND run_after <= :now
    ORDER BY run_after, job_id
    LIMIT :batch
    FOR UPDATE SKIP LOCKED)
UPDATE jobs SET status = 'running', locked_by = :worker, locked_at = :now, attempts = attempts + 1
FROM due WHERE jobs.job_id = due.job_id
RETURNING jobs.job_id, project_id, type, dedupe_key, payload, attempts, max_attempts, locked_by
""")


async def claim(conn: AsyncConnection, worker: str, now: datetime, batch: int) -> list[Job]:
    rows = await conn.execute(_CLAIM, {"worker": worker, "now": now, "batch": batch})
    return sorted((_job(r) for r in rows), key=lambda j: j.job_id)


async def succeed(conn: AsyncConnection, job: Job, now: datetime) -> None:
    if not await _still_ours(conn, job):
        return
    await conn.execute(
        text("UPDATE jobs SET status = 'succeeded', finished_at = :now, locked_by = NULL, locked_at = NULL "
             "WHERE job_id = :id"),
        {"id": job.job_id, "now": now},
    )  # fmt: skip


def backoff(attempts: int, rng: random.Random | None = None) -> timedelta:
    """`min(30 s * 2^(attempts - 1), 15 min)` with +/-20 % jitter."""
    base = min(BACKOFF_BASE_S * 2 ** max(attempts - 1, 0), BACKOFF_MAX_S)
    jitter = (rng or random).uniform(-BACKOFF_JITTER, BACKOFF_JITTER)
    return timedelta(seconds=base * (1 + jitter))


async def requeue(
    conn: AsyncConnection, job: Job, run_after: datetime, *, error: str | None = None, keep_attempts: bool = True
) -> None:
    """Put a running job back in the queue at `run_after`, merging into a queued twin if one exists.

    `keep_attempts=False` is for a handler asking to run again later (not a failure): the
    attempt it used is given back.
    """
    if not await _still_ours(conn, job):
        return
    attempts = job.attempts if keep_attempts else job.attempts - 1
    params = {"id": job.job_id, "run_after": run_after, "error": _trim(error), "attempts": attempts}
    try:
        async with conn.begin_nested():
            await conn.execute(
                text("UPDATE jobs SET status = 'queued', run_after = :run_after, attempts = :attempts, "
                     "last_error = coalesce(:error, last_error), locked_by = NULL, locked_at = NULL "
                     "WHERE job_id = :id"),
                params,
            )  # fmt: skip
    except IntegrityError:  # a queued twin exists: fold this job into it
        await conn.execute(
            text("UPDATE jobs SET run_after = least(run_after, :run_after), attempts = greatest(attempts, :attempts), "
                 "last_error = coalesce(:error, last_error) "
                 "WHERE project_id = :p AND type = :type AND dedupe_key = :key AND status = 'queued'"),
            {**params, "p": job.project_id, "type": job.type, "key": job.dedupe_key},
        )  # fmt: skip
        await conn.execute(text("DELETE FROM jobs WHERE job_id = :id"), {"id": job.job_id})


async def fail(conn: AsyncConnection, job: Job, error: str, now: datetime, rng: random.Random | None = None) -> bool:
    """Record a handler failure. Returns True when the job is now dead (no attempts left)."""
    if not await _still_ours(conn, job):
        return False
    if job.attempts >= job.max_attempts:
        await conn.execute(
            text("UPDATE jobs SET status = 'dead', finished_at = :now, last_error = :error, locked_by = NULL, "
                 "locked_at = NULL WHERE job_id = :id"),
            {"id": job.job_id, "now": now, "error": _trim(error)},
        )  # fmt: skip
        return True
    await requeue(conn, job, now + backoff(job.attempts, rng), error=error)
    return False


_EXPIRED = text("""
SELECT job_id, project_id, type, dedupe_key, payload, attempts, max_attempts, locked_by FROM jobs
WHERE status = 'running' AND locked_at < :cutoff
ORDER BY job_id
FOR UPDATE SKIP LOCKED
""")


async def recover_expired(conn: AsyncConnection, now: datetime, lease_s: int) -> int:
    """Re-queue jobs whose worker vanished (running past the lease). Returns how many."""
    jobs = [_job(r) for r in await conn.execute(_EXPIRED, {"cutoff": now - timedelta(seconds=lease_s)})]
    for job in jobs:
        await fail(conn, job, "lease expired: the worker stopped without finishing the job", now)
    return len(jobs)


async def purge_finished(conn: AsyncConnection, now: datetime, keep: timedelta = timedelta(days=7)) -> None:
    await conn.execute(
        text("DELETE FROM jobs WHERE status IN ('succeeded', 'dead') AND finished_at < :cutoff"), {"cutoff": now - keep}
    )


def _trim(error: str | None) -> str | None:
    return None if error is None else error[:MAX_ERROR_CHARS]
