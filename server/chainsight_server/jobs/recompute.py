"""`recompute_ruleset`: queue `recompute_run` for a project's settled runs (backend-design §6).

Queued by a settings change that affects the rules (every settled run), and at worker start for
projects with runs settled under an older ruleset (only those runs).
"""

import uuid
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from ..findings import RULESET_VERSION
from . import queue

RUN_JOB = "recompute_run"
RULESET_JOB = "recompute_ruleset"
DELAY_S = 30
RATE = 20  # recomputes a second

# Older than the deployed ruleset, compared as numbers ("1.10.0" > "1.9.0"); a rollback recomputes nothing.
_OLDER = "string_to_array({col}, '.')::int[] < string_to_array(:version, '.')::int[]"

# Spread out (RATE a second, starting after DELAY) so settles, due within seconds, are not starved.
_QUEUE_RUNS = text(f"""
INSERT INTO jobs (project_id, type, dedupe_key, payload, run_after)
SELECT project_id, 'recompute_run', trace_id, jsonb_build_object('trace_id', trace_id),
       CAST(:now AS timestamptz)
           + make_interval(secs => CAST(:delay + (row_number() OVER (ORDER BY trace_id) - 1) / :rate AS float8))
FROM runs
WHERE project_id = :p AND state = 'settled' AND (NOT :stale_only OR {_OLDER.format(col="ruleset_version")})
ON CONFLICT (project_id, type, dedupe_key) WHERE status = 'queued' DO NOTHING
""")

_STALE_PROJECTS = text(f"""
INSERT INTO jobs (project_id, type, dedupe_key, payload, run_after)
SELECT p.project_id, 'recompute_ruleset', :version, '{{"stale_only": true}}'::jsonb, :now FROM projects p
WHERE EXISTS (SELECT 1 FROM runs r WHERE r.project_id = p.project_id AND r.state = 'settled'
              AND {_OLDER.format(col="r.ruleset_version")})
ON CONFLICT (project_id, type, dedupe_key) WHERE status = 'queued' DO NOTHING
""")


async def queue_runs(conn: AsyncConnection, project_id: uuid.UUID, now: datetime, *, stale_only: bool) -> int:
    """Queue a recompute for each settled run (or each one settled under another ruleset)."""
    result = await conn.execute(_QUEUE_RUNS, {"p": project_id, "now": now, "stale_only": stale_only,
                                              "version": RULESET_VERSION, "delay": DELAY_S, "rate": RATE})  # fmt: skip
    return result.rowcount


async def after_settings_change(conn: AsyncConnection, project_id: uuid.UUID, now: datetime) -> None:
    await queue.enqueue(conn, project_id, RULESET_JOB, "settings", {"stale_only": False}, now)


async def queue_stale_projects(conn: AsyncConnection, now: datetime) -> int:
    """At worker start: a deploy may have changed the ruleset. Returns the number of projects queued."""
    return (await conn.execute(_STALE_PROJECTS, {"version": RULESET_VERSION, "now": now})).rowcount
