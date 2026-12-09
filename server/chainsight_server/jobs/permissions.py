"""The `aggregate_permissions` handler (backend-design §6 and §11, permissions report aggregation).

Recomputes one UTC day of `permission_usage_daily` and `agent_usage_daily` from the settled runs
that started that day. Every settle queues it for its run's day (deduplicated per day), so the
report stays current without a separate live merge.
"""

import json
import uuid
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from ..findings.usage import run_usage
from ..projections import store
from . import queue
from .graph_loader import build_graph

JOB_TYPE = "aggregate_permissions"
# Gathers the settles of a busy period into one recompute: each job rereads the whole day (backend-design §11).
DELAY = timedelta(minutes=2)

_DAY_RUNS = text("""
SELECT trace_id FROM runs
WHERE project_id = :p AND state = 'settled' AND started_at >= :start AND started_at < :end
ORDER BY trace_id
""")

_INSERT_SCOPES = text("""
INSERT INTO permission_usage_daily (project_id, agent, scope, day, held_runs, used_runs, requested_runs)
VALUES (:p, :agent, :scope, :day, :held, :used, :requested)
""")

_INSERT_AGENTS = text("""
INSERT INTO agent_usage_daily (project_id, agent, day, runs_observed, credential_kind_calls)
VALUES (:p, :agent, :day, :runs, CAST(:kinds AS jsonb))
""")


def day_of(started_at: datetime) -> date:
    """The UTC day a run belongs to."""
    return started_at.astimezone(UTC).date()


async def enqueue_aggregate(conn: AsyncConnection, project_id: uuid.UUID, day: date, now: datetime) -> None:
    await queue.enqueue(conn, project_id, JOB_TYPE, day.isoformat(), {"day": day.isoformat()}, now + DELAY)


async def aggregate_day(conn: AsyncConnection, project_id: uuid.UUID, day: date, now: datetime) -> int | None:
    """Replace the day's aggregates. Returns the number of runs counted, or None when the day is skipped.

    A day that retention may already have purged runs from is left alone: its aggregates outlive the
    runs (database-schema §9), and rebuilding it from the survivors would lose counts for good.
    """
    start = datetime.combine(day, time(), tzinfo=UTC)
    retention = await conn.scalar(text("SELECT retention_days FROM projects WHERE project_id = :p"),
                                  {"p": project_id})  # fmt: skip
    if retention is None or start < now - timedelta(days=retention):
        return None
    # Two jobs for one day (one running, its queued twin due) must not interleave their writes.
    await conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
                       {"k": f"{JOB_TYPE}:{project_id}:{day.isoformat()}"})  # fmt: skip
    traces = [r.trace_id for r in await conn.execute(_DAY_RUNS, {"p": project_id, "start": start,
                                                                 "end": start + timedelta(days=1)})]  # fmt: skip
    scopes: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0, 0])
    runs: Counter[str] = Counter()
    kinds: dict[str, Counter[str]] = defaultdict(Counter)
    counted = 0
    for trace_id in traces:
        rows = await store.load_run(conn, project_id, trace_id, lock=False)
        if rows.run is None or rows.run["state"] != "settled":
            continue  # purged or re-opened since the list was read; its next settle queues this day again
        counted += 1
        for agent, usage in run_usage(build_graph(rows, {}, False)).items():
            runs[agent] += 1
            kinds[agent].update(usage.kinds)
            for i, group in enumerate((usage.held, usage.used, usage.requested)):
                for scope in group:
                    scopes[(agent, scope)][i] += 1
    p = {"p": project_id, "day": day}
    await conn.execute(text("DELETE FROM permission_usage_daily WHERE project_id = :p AND day = :day"), p)
    await conn.execute(text("DELETE FROM agent_usage_daily WHERE project_id = :p AND day = :day"), p)
    if scopes:
        await conn.execute(_INSERT_SCOPES, [
            {**p, "agent": a, "scope": s, "held": n[0], "used": n[1], "requested": n[2]}
            for (a, s), n in sorted(scopes.items())
        ])  # fmt: skip
    if runs:
        await conn.execute(_INSERT_AGENTS, [
            {**p, "agent": a, "runs": n, "kinds": json.dumps(dict(sorted(kinds[a].items())))}
            for a, n in sorted(runs.items())
        ])  # fmt: skip
    return counted
