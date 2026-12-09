"""The `settle_run` handler (backend-design §5, domain-model §5).

The run row is locked (`load_run` takes `FOR UPDATE`), so the projector and the settler never
interleave on one run: a late event waits, then re-opens the settled run and queues a new job.
"""

import json
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from ..findings import RULESET_VERSION
from ..projections import store
from ..projections.model import Row, RunRows, derive_run, iso
from ..verdicts import StepView, run_status

MIN_DELAY = timedelta(seconds=1)


@dataclass(frozen=True, slots=True)
class SettleWindow:
    settle_after_s: int  # per project
    quiet_s: int
    max_age_s: int


def next_settle_time(run: Row, window: SettleWindow, now: datetime) -> datetime | None:
    """None if a settle condition holds at `now`, else the earliest time one will (at least 1 s ahead)."""
    times = [run["last_ingest_at"] + timedelta(seconds=window.quiet_s),
             run["started_at"] + timedelta(seconds=window.max_age_s)]  # fmt: skip
    if run["root_claim"] not in (None, "running"):  # terminal: completed, failed or indeterminate
        times.append(run["last_ingest_at"] + timedelta(seconds=window.settle_after_s))
    earliest = min(times)
    return None if earliest <= now else max(earliest, now + MIN_DELAY)


def link_exchanges(rows: RunRows, exchanges: list[dict[str, Any]]) -> None:
    """Attach `credential.exchanged` events sent without `hop_id` to the hop whose outbound credential
    they produced: same `result_fp`, same agent. An exact match, never a guess (backend-design §4)."""
    for ex in sorted(exchanges, key=lambda x: (x["at"], x["result_fp"])):
        agent = ex.pop("agent")
        for hop in rows.hops.values():
            outbound = hop["outbound_credential"]
            if (hop["exchange"] is None and outbound is not None and outbound["fp"] == ex["result_fp"]
                    and hop["from_agent"] == agent):  # fmt: skip
                hop["exchange"] = dict(ex)


def mark_shared(rows: RunRows) -> None:
    """Kind `shared`: one `own` fingerprint used as their own by two or more agents in the run."""
    users: dict[str, set[str]] = defaultdict(set)
    holders: list[tuple[Row, str]] = [(h, h["from_agent"]) for h in rows.hops.values()]
    holders += [(s, s["agent"]) for s in rows.steps.values()]
    for row, agent in holders:
        cred = row["outbound_credential"]
        if cred is not None and cred["kind"] == "own" and agent:
            users[cred["fp"]].add(agent)
    shared = {fp for fp, agents in users.items() if len(agents) > 1}
    for row, _ in holders:
        cred = row["outbound_credential"]
        if cred is not None and cred["kind"] == "own" and cred["fp"] in shared:
            row["outbound_credential"] = {**cred, "kind": "shared"}


def finalize(rows: RunRows, now: datetime) -> None:
    """Final verdicts and status for a run being settled (pure)."""
    run = rows.run
    assert run is not None
    derive_run(rows)
    mark_shared(rows)  # after derive_run, which re-derives kinds from the SDK's report
    visible = [s for s in rows.steps.values() if s["tool"] is not None]
    findings: list[str] = []  # the rules engine is wired in WS2-09
    status = run_status(
        True, [StepView(s["verdict"], s["outcome"]) for s in visible], run["root_claim"], findings,
        bool(rows.invocations),
    )  # fmt: skip
    run.update(state="settled", settled_at=now, ruleset_version=RULESET_VERSION, status=status)
    run.update(findings_high=0, findings_medium=0, findings_low=0, top_severity=None, top_finding_code=None,
               top_finding_title=None)  # fmt: skip


_UNLINKED_EXCHANGES = text("""
SELECT emitter_name, payload FROM raw_events
WHERE project_id = :p AND trace_id = :t AND type = 'credential.exchanged'
  AND payload -> 'data' ->> 'hop_id' IS NULL
ORDER BY event_id
""")


async def _unlinked_exchanges(conn: AsyncConnection, project_id: uuid.UUID, trace_id: str) -> list[dict[str, Any]]:
    out = []
    for r in await conn.execute(_UNLINKED_EXCHANGES, {"p": project_id, "t": trace_id}):
        event = r.payload if isinstance(r.payload, dict) else json.loads(r.payload)
        d = event["data"]
        out.append({
            "agent": r.emitter_name, "method": d["method"], "audience": d["audience"], "subject_fp": d["subject_fp"],
            "requested_scopes": sorted(set(d["requested_scopes"])), "granted_scopes": sorted(set(d["granted_scopes"])),
            "result_fp": d["result_fp"],
            "at": iso(datetime.fromisoformat(event["occurred_at"].replace("Z", "+00:00"))),
        })  # fmt: skip
    return out


async def settle_run(
    conn: AsyncConnection, project_id: uuid.UUID, trace_id: str, window: SettleWindow, now: datetime
) -> datetime | None:
    """Settle the run if a condition holds. Returns when to try again, or None when done."""
    rows = await store.load_run(conn, project_id, trace_id)
    if rows.run is None or rows.run["state"] == "settled":
        return None  # purged, or settled by an earlier job; a late event queues a new one
    retry_at = next_settle_time(rows.run, window, now)
    if retry_at is not None:
        return retry_at
    link_exchanges(rows, await _unlinked_exchanges(conn, project_id, trace_id))
    await store.load_manifest_scopes(conn, project_id, rows)
    finalize(rows, now)
    await conn.execute(text("DELETE FROM findings WHERE project_id = :p AND trace_id = :t"),
                       {"p": project_id, "t": trace_id})  # fmt: skip
    await store.write_run(conn, project_id, rows)
    return None


async def settle_window(conn: AsyncConnection, project_id: uuid.UUID, quiet_s: int, max_age_s: int) -> SettleWindow:
    after = await conn.scalar(text("SELECT settle_after_s FROM projects WHERE project_id = :p"), {"p": project_id})
    return SettleWindow(after or 10, quiet_s, max_age_s)
