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

from ..findings import RULESET_VERSION, Finding, ProjectRules, evaluate, summary
from ..projections import store
from ..projections.model import Row, RunRows, derive_run, iso
from ..verdicts import StepView, run_status
from .graph_loader import build_graph
from .permissions import day_of, enqueue_aggregate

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


def link_exchanges(rows: RunRows, exchanges: list[dict[str, Any]]) -> list[tuple[str, str]]:
    """Attach `credential.exchanged` events sent without `hop_id` to the hop whose outbound credential
    they produced: same `result_fp`, same agent. An exact match, never a guess (backend-design §4).
    Returns (hop_id, event_id) for each link, so findings can cite the exchange."""
    linked = []
    for ex in sorted(exchanges, key=lambda x: (x["at"], x["result_fp"])):
        agent, event_id = ex.pop("agent"), ex.pop("event_id")
        for hop in rows.hops.values():
            outbound = hop["outbound_credential"]
            # A hop this very event linked at an earlier settle matches again, so re-settling still cites it.
            done = hop["exchange"] == ex
            if ((hop["exchange"] is None or done) and outbound is not None and outbound["fp"] == ex["result_fp"]
                    and hop["from_agent"] == agent):  # fmt: skip
                hop["exchange"] = dict(ex)
                linked.append((hop["hop_id"], event_id))
    return linked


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


def finalize(
    rows: RunRows,
    now: datetime,
    event_ids: dict[tuple[str, str], list[str]] | None = None,
    telemetry_gap: bool = False,
    rules: ProjectRules | None = None,
) -> list[Finding]:
    """Final verdicts, findings and status for a run being settled (pure). Returns the findings."""
    run = rows.run
    assert run is not None
    derive_run(rows)
    mark_shared(rows)  # after derive_run, which re-derives kinds from the SDK's report
    visible = [s for s in rows.steps.values() if s["tool"] is not None]
    findings = evaluate(build_graph(rows, event_ids or {}, telemetry_gap), rules)
    status = run_status(
        True, [StepView(s["verdict"], s["outcome"]) for s in visible], run["root_claim"], [f.code for f in findings],
        bool(rows.invocations),
    )  # fmt: skip
    top = findings[0] if findings else None
    run.update(state="settled", settled_at=now, ruleset_version=RULESET_VERSION, status=status,
               summary=summary(findings, status, len(visible)),
               findings_high=sum(f.severity == "high" for f in findings),
               findings_medium=sum(f.severity == "medium" for f in findings),
               findings_low=sum(f.severity == "low" for f in findings),
               top_severity=top.severity if top else None, top_finding_code=top.code if top else None,
               top_finding_title=top.title if top else None)  # fmt: skip
    return findings


_EVENT_IDS = text("""
SELECT event_id, type, coalesce(payload -> 'data' ->> 'hop_id', span_id) AS span FROM raw_events
WHERE project_id = :p AND trace_id = :t AND type <> 'tool.report' AND type <> 'claim.reported'
""")

# Drops reported by an emitter of this run while it ran (findings-rules §1, principle 5).
_TELEMETRY_GAP = text("""
SELECT EXISTS (SELECT 1 FROM emitter_stats
               WHERE project_id = :p AND dropped > 0 AND emitter_name = ANY(CAST(:names AS text[]))
                 AND bucket >= date_trunc('minute', CAST(:since AS timestamptz)) AND bucket <= :until)
""")

_INSERT_FINDING = text("""
INSERT INTO findings (project_id, scope, trace_id, finding_id, rule, code, severity, subject_type, subject_id, title,
                      explanation, suggested_fix, scopes, agents, evidence_event_ids, ruleset_version)
VALUES (:p, 'run', :t, :finding_id, :rule, :code, :severity, :subject_type, :subject_id, :title, :explanation,
        :suggested_fix, :scopes, :agents, CAST(:evidence AS uuid[]), :ruleset_version)
""")


async def _event_ids(conn: AsyncConnection, project_id: uuid.UUID, trace_id: str) -> dict[tuple[str, str], list[str]]:
    out: dict[tuple[str, str], list[str]] = defaultdict(list)
    for r in await conn.execute(_EVENT_IDS, {"p": project_id, "t": trace_id}):
        out[(r.type, r.span)].append(str(r.event_id))
    return out


async def project_rules(conn: AsyncConnection, project_id: uuid.UUID) -> ProjectRules:
    p = (await conn.execute(
        # FOR SHARE: a settings PATCH waits for settles that read the old rules, and later ones read the new.
        text("SELECT sensitive_scope_patterns, identity_scopes FROM projects WHERE project_id = :p FOR SHARE"),
        {"p": project_id}
    )).one()  # fmt: skip
    needs = await conn.execute(
        text("SELECT name, declared_needs FROM agents WHERE project_id = :p AND cardinality(declared_needs) > 0"),
        {"p": project_id},
    )
    return ProjectRules(tuple(p.identity_scopes), tuple(p.sensitive_scope_patterns),
                        {r.name: tuple(r.declared_needs) for r in needs})  # fmt: skip


_UNLINKED_EXCHANGES = text("""
SELECT event_id, emitter_name, payload FROM raw_events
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
            "agent": r.emitter_name, "event_id": str(r.event_id), "method": d["method"], "audience": d["audience"],
            "subject_fp": d["subject_fp"],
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
    await _evaluate(conn, project_id, trace_id, rows, now)
    await enqueue_aggregate(conn, project_id, day_of(rows.run["started_at"]), now)
    return None


async def recompute_run(conn: AsyncConnection, project_id: uuid.UUID, trace_id: str) -> None:
    """Re-evaluate a settled run with the current rules and settings (backend-design §6, `recompute_run`).

    Verdicts, findings, status and summary are rebuilt; `state` and `settled_at` stay. An open run is
    left alone: its settle will use the current rules.
    """
    rows = await store.load_run(conn, project_id, trace_id)
    if rows.run is None or rows.run["state"] != "settled":
        return
    settled_at = rows.run["settled_at"]
    await _evaluate(conn, project_id, trace_id, rows, settled_at)  # telemetry gaps as of the settle
    # A new ruleset may derive kinds or scopes differently, and the permissions aggregates read them.
    await enqueue_aggregate(conn, project_id, day_of(rows.run["started_at"]), settled_at)


async def _evaluate(conn: AsyncConnection, project_id: uuid.UUID, trace_id: str, rows: RunRows,
                    now: datetime) -> None:  # fmt: skip
    """Link exchanges, evaluate the rules and write the run, its rows and its findings, settled at `now`."""
    linked = link_exchanges(rows, await _unlinked_exchanges(conn, project_id, trace_id))
    await store.load_manifest_scopes(conn, project_id, rows)
    run = rows.run
    emitters = sorted({run["root_agent"], *run["agents"], *run["tools"]} - {None})
    gap = bool(await conn.scalar(_TELEMETRY_GAP, {"p": project_id, "names": emitters, "since": run["started_at"],
                                                  "until": now}))  # fmt: skip
    event_ids = await _event_ids(conn, project_id, trace_id)
    for hop_id, event_id in linked:
        event_ids[("credential.exchanged", hop_id)].append(event_id)
    findings = finalize(rows, now, event_ids, gap,
                        await project_rules(conn, project_id))  # fmt: skip
    # Replaced atomically: readers see the old set or the new one (backend-design §5).
    await conn.execute(text("DELETE FROM findings WHERE project_id = :p AND trace_id = :t"),
                       {"p": project_id, "t": trace_id})  # fmt: skip
    await store.write_run(conn, project_id, rows)
    if findings:
        await conn.execute(_INSERT_FINDING, [{
            "p": project_id, "t": trace_id, "finding_id": f.finding_id, "rule": f.rule, "code": f.code,
            "severity": f.severity, "subject_type": f.subject_type, "subject_id": f.subject_id, "title": f.title,
            "explanation": f.explanation, "suggested_fix": f.suggested_fix, "evidence": list(f.evidence_event_ids),
            "scopes": list(f.scopes), "agents": list(f.agents),
            "ruleset_version": RULESET_VERSION,
        } for f in findings])  # fmt: skip


async def settle_window(conn: AsyncConnection, project_id: uuid.UUID, quiet_s: int, max_age_s: int) -> SettleWindow:
    after = await conn.scalar(text("SELECT settle_after_s FROM projects WHERE project_id = :p"), {"p": project_id})
    return SettleWindow(after or 10, quiet_s, max_age_s)
