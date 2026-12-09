"""The `purge_retention` handler and its daily scheduling (database-schema §9).

Each run of the job deletes at most one batch per table in its own transaction, so it never holds
long locks against ingest, and re-queues itself while any batch came back full.
"""

import uuid
from datetime import date, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

JOB_TYPE = "purge_retention"
RUN_BATCH = 500
ROW_BATCH = 10_000
USAGE_MIN_DAYS = 35  # aggregates outlive runs so a 30-day permissions window stays whole

# (statement, batch size); :cutoff is now - retention_days, :usage_before the first day kept.
_BATCHES: list[tuple[str, int]] = [
    # Settled runs only; the cascade removes hops, steps, claims, invocations, evidence and run findings.
    # SKIP LOCKED passes over runs ingest is updating, and the outer predicate re-checks a run that a late
    # event re-opened after the inner scan read it (READ COMMITTED re-checks only the outer quals).
    (f"""DELETE FROM runs WHERE project_id = :p AND state = 'settled' AND last_ingest_at < :cutoff AND trace_id IN (
            SELECT trace_id FROM runs WHERE project_id = :p AND state = 'settled' AND last_ingest_at < :cutoff
            LIMIT {RUN_BATCH} FOR UPDATE SKIP LOCKED)""", RUN_BATCH),
    # Events of a run that is still kept stay with it: re-settling and exports read them.
    (f"""DELETE FROM raw_events WHERE project_id = :p AND event_id IN (
            SELECT e.event_id FROM raw_events e
            WHERE e.project_id = :p AND e.received_at < :cutoff
              AND (e.trace_id IS NULL OR NOT EXISTS (
                  SELECT 1 FROM runs r WHERE r.project_id = e.project_id AND r.trace_id = e.trace_id))
            LIMIT {ROW_BATCH})""", ROW_BATCH),
    # Tool reports that never joined a run (their evidence goes with them).
    (f"""DELETE FROM invocations WHERE project_id = :p AND trace_id IS NULL AND (tool, invocation_id) IN (
            SELECT tool, invocation_id FROM invocations
            WHERE project_id = :p AND trace_id IS NULL AND ingested_at < :cutoff
            LIMIT {RUN_BATCH} FOR UPDATE SKIP LOCKED)""", RUN_BATCH),
    (f"""DELETE FROM emitter_stats WHERE (project_id, emitter_name, instance_id, bucket) IN (
            SELECT project_id, emitter_name, instance_id, bucket FROM emitter_stats
            WHERE project_id = :p AND bucket < :cutoff LIMIT {ROW_BATCH})""", ROW_BATCH),
    ("DELETE FROM permission_usage_daily WHERE project_id = :p AND day < :usage_before", 0),
    ("DELETE FROM agent_usage_daily WHERE project_id = :p AND day < :usage_before", 0),
]  # fmt: skip

_SCHEDULE = text("""
INSERT INTO jobs (project_id, type, dedupe_key, payload, run_after)
SELECT p.project_id, :type, :key, '{}'::jsonb, :now FROM projects p
WHERE NOT EXISTS (SELECT 1 FROM jobs j WHERE j.project_id = p.project_id AND j.type = :type AND j.dedupe_key = :key)
ON CONFLICT (project_id, type, dedupe_key) WHERE status = 'queued' DO NOTHING
""")


async def schedule_daily(conn: AsyncConnection, today: date, now: datetime) -> int:
    """Queue today's purge for every project that has none yet (any status). Returns how many were queued."""
    result = await conn.execute(_SCHEDULE, {"type": JOB_TYPE, "key": today.isoformat(), "now": now})
    return result.rowcount


async def purge_batch(conn: AsyncConnection, project_id: uuid.UUID, now: datetime) -> bool:
    """Delete one batch from each table. Returns True when a batch was full (more may remain)."""
    retention = await conn.scalar(text("SELECT retention_days FROM projects WHERE project_id = :p"),
                                  {"p": project_id})  # fmt: skip
    if retention is None:
        return False  # the project was deleted; the cascade did the work
    # One purge per project at a time (yesterday's may still be looping when today's is due).
    await conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
                       {"k": f"{JOB_TYPE}:{project_id}"})  # fmt: skip
    params = {"p": project_id, "cutoff": now - timedelta(days=retention),
              "usage_before": now.date() - timedelta(days=max(retention, USAGE_MIN_DAYS))}  # fmt: skip
    more = False
    for statement, batch in _BATCHES:
        deleted = (await conn.execute(text(statement), params)).rowcount
        more = more or (batch > 0 and deleted >= batch)
    return more
