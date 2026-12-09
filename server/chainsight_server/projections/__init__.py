"""Event to row projection (backend-design §4).

`project_events` runs inside the ingest transaction, after the events are appended and while
the per-trace advisory locks are held. For each run it loads the stored rows, folds the new
events in with the pure reducers in `model`, recomputes every derived field and writes back.
"""

import uuid
from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncConnection

from ..ingest.schemas import Event, ToolReport
from . import store
from .model import apply_event, derive_run


async def project_events(
    conn: AsyncConnection, project_id: uuid.UUID, events: Sequence[Event], received_at: datetime
) -> None:
    """Apply newly stored events to the read model, inside the ingest transaction."""
    if not events:
        return
    await store.touch_catalog(conn, project_id, events, received_at)
    by_trace: dict[str, list[Event]] = defaultdict(list)
    unlinked: list[ToolReport] = []
    for e in events:
        if e.trace_id is None:
            assert isinstance(e, ToolReport)  # the only event type allowed without a trace
            unlinked.append(e)
        else:
            by_trace[e.trace_id].append(e)
    for trace_id in sorted(by_trace):  # the order the ingest locks were taken in
        await _project_run(conn, project_id, trace_id, by_trace[trace_id], received_at)
    if unlinked:
        await store.insert_unlinked(conn, project_id, unlinked)


async def _project_run(
    conn: AsyncConnection, project_id: uuid.UUID, trace_id: str, events: list[Event], received_at: datetime
) -> None:
    rows = await store.load_run(conn, project_id, trace_id)
    before = rows.run["started_at"] if rows.run is not None else None
    for e in events:
        apply_event(rows, e, received_at)
    await store.load_manifest_scopes(conn, project_id, rows)
    derive_run(rows)
    await store.write_run(conn, project_id, rows)
    skipped = await store.insert_invocations(conn, project_id, rows.new_invocations)
    if skipped:
        # Already stored under another run (a tool reporting one invocation id in two traces):
        # the stored row wins, so derive again without the copies this batch added.
        new = {id(i) for i in rows.new_invocations}
        rows.invocations = [
            i for i in rows.invocations if id(i) not in new or (i["tool"], i["invocation_id"]) not in skipped
        ]
        # A step known only from a skipped copy has no source left: hide it (tool NULL).
        with_invocations = {i["step_id"] for i in rows.invocations}
        for step in rows.steps.values():
            if not step["agent_seen"] and step["step_id"] not in with_invocations:
                step.update(tool=None, operation=None)
        derive_run(rows)
        await store.write_run(conn, project_id, rows)
    await store.insert_claims(conn, project_id, rows.new_claims)
    if before is not None and rows.run is not None:
        from ..jobs.permissions import day_of, enqueue_aggregate  # jobs depends on projections

        if day_of(rows.run["started_at"]) != day_of(before):
            # A late event moved the run to an earlier UTC day: rebuild the day it was counted on.
            await enqueue_aggregate(conn, project_id, day_of(before), received_at)
