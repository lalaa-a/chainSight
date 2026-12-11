"""Runs list and run summaries (query-api §4, backend-design §11)."""

import base64
import binascii
import json
import re
import uuid
from datetime import datetime
from typing import Any, Literal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from .models import FindingCounts, FlaggedHop, Principal, RunListItem, RunsPage, RunSummary, StepCounts, TopFinding
from .order import causal_order

STATUSES = ("running", "failed", "unverified", "flagged", "verified")
Sort = Literal["attention", "newest"]
_HEX = re.compile(r"^[0-9a-f]{4,32}$")


class BadCursor(ValueError):
    pass


def iso(t: datetime | None) -> str | None:
    return None if t is None else t.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def encode_cursor(sort: Sort, row: Any) -> str:
    # Full microsecond precision: a truncated time would skip runs on the next page.
    key: dict[str, Any] = {"s": sort, "t": row.started_at.isoformat(), "i": row.trace_id}
    if sort == "attention":
        key.update(r=row.attention_rank, v=row.severity_rank)
    return base64.urlsafe_b64encode(json.dumps(key, separators=(",", ":")).encode()).decode().rstrip("=")


def decode_cursor(cursor: str, sort: Sort) -> dict[str, Any]:
    try:
        key = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        if not isinstance(key, dict) or key.get("s") != sort:
            raise BadCursor("The cursor belongs to another sort order.")
        key["t"] = datetime.fromisoformat(key["t"].replace("Z", "+00:00"))
        valid = (
            key["t"].tzinfo is not None and 2000 <= key["t"].year <= 9000
            and isinstance(key["i"], str) and re.fullmatch(r"[0-9a-f]{32}", key["i"]) is not None
            and (sort == "newest" or (type(key.get("r")) is int and 0 <= key["r"] <= 4
                                      and type(key.get("v")) is int and 0 <= key["v"] <= 3))
        )  # fmt: skip
        if not valid:
            raise BadCursor("The cursor is malformed.")
        return key
    except (ValueError, KeyError, TypeError, AttributeError, binascii.Error, json.JSONDecodeError) as exc:
        if isinstance(exc, BadCursor):
            raise
        raise BadCursor("The cursor is malformed.") from None


def _filters(project_id: uuid.UUID, finding: str | None, agent: str | None, q: str | None) -> tuple[str, dict]:
    where = ["r.project_id = :p"]
    params: dict[str, Any] = {"p": project_id}
    if finding:
        where.append("EXISTS (SELECT 1 FROM findings f WHERE f.project_id = r.project_id AND f.trace_id = r.trace_id "
                     "AND f.code = :finding)")  # fmt: skip
        params["finding"] = finding
    if agent:
        where.append("(:agent = ANY(r.agents) OR r.root_agent = :agent)")
        params["agent"] = agent
    if q:
        if _HEX.match(q):
            where.append("r.trace_id LIKE :q_prefix")
            params["q_prefix"] = q + "%"
        else:
            escaped = q[:80].replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            where.append("r.label ILIKE :q_like ESCAPE '\\'")
            params["q_like"] = f"%{escaped}%"
    return " AND ".join(where), params


_COLUMNS = """r.trace_id, r.label, r.entry_operation, r.principal_ref, r.principal_alias, r.root_agent, r.chain,
r.tools, r.status, r.root_claim, r.steps_total, r.steps_verified, r.steps_contradicted, r.steps_unverified,
r.steps_indeterminate, r.findings_high, r.findings_medium, r.findings_low, r.top_severity, r.top_finding_code,
r.top_finding_title, r.started_at, r.ended_at, r.state, r.orphan, r.attention_rank, r.severity_rank"""


async def list_runs(
    conn: AsyncConnection,
    project_id: uuid.UUID,
    *,
    status: str | None = None,
    finding: str | None = None,
    agent: str | None = None,
    q: str | None = None,
    sort: Sort = "attention",
    cursor: str | None = None,
    limit: int = 50,
) -> RunsPage:
    where, params = _filters(project_id, finding, agent, q)
    counts = dict.fromkeys(STATUSES, 0)
    for r in await conn.execute(text(f"SELECT r.status, count(*) AS n FROM runs r WHERE {where} GROUP BY r.status"),
                                params):  # fmt: skip
        counts[r.status] = r.n
    page_where = [where]
    if status:
        page_where.append("r.status = :status")
        params["status"] = status
    if sort == "attention":
        order = "r.attention_rank, r.severity_rank, r.started_at DESC, r.trace_id DESC"
    else:
        order = "r.started_at DESC, r.trace_id DESC"
    if cursor:
        key = decode_cursor(cursor, sort)
        params.update(c_t=key["t"], c_i=key["i"])
        newer = "(r.started_at < :c_t OR (r.started_at = :c_t AND r.trace_id < :c_i))"
        if sort == "attention":
            # Mixed directions: the expanded OR form of the row comparison (database-schema §7).
            params.update(c_r=key["r"], c_v=key["v"])
            page_where.append(f"(r.attention_rank > :c_r OR (r.attention_rank = :c_r AND (r.severity_rank > :c_v "
                              f"OR (r.severity_rank = :c_v AND {newer}))))")  # fmt: skip
        else:
            page_where.append(newer)
    params["limit"] = limit + 1
    rows = list(await conn.execute(
        text(f"SELECT {_COLUMNS} FROM runs r WHERE {' AND '.join(page_where)} ORDER BY {order} LIMIT :limit"), params
    ))  # fmt: skip
    more = len(rows) > limit
    rows = rows[:limit]
    trace_ids = [r.trace_id for r in rows]
    flagged = await flagged_hops(conn, project_id, trace_ids)
    findings = await list_run_findings(conn, project_id, trace_ids)
    items = [
        RunListItem(**run_summary(r, flagged.get(r.trace_id)).model_dump(), finding_items=findings.get(r.trace_id, []))
        for r in rows
    ]
    return RunsPage(items=items, counts=counts, next_cursor=encode_cursor(sort, rows[-1]) if more else None)


_LIST_FINDINGS = text("""
SELECT trace_id, code, severity, title
FROM findings
WHERE project_id = :p AND scope = 'run' AND trace_id = ANY(CAST(:traces AS text[]))
ORDER BY finding_row_id
""")


async def list_run_findings(
    conn: AsyncConnection, project_id: uuid.UUID, trace_ids: list[str]
) -> dict[str, list[TopFinding]]:
    by_trace: dict[str, list[TopFinding]] = {}
    if trace_ids:
        for row in await conn.execute(_LIST_FINDINGS, {"p": project_id, "traces": trace_ids}):
            by_trace.setdefault(row.trace_id, []).append(
                TopFinding(code=row.code, severity=row.severity, title=row.title)
            )
    return by_trace


_FLAGGED = text("""
SELECT h.trace_id, h.hop_id, h.parent_span_id, h.from_agent, h.to_agent, coalesce(h.sent_at, h.received_at) AS at,
       (SELECT r.root_span_id FROM runs r WHERE r.project_id = h.project_id AND r.trace_id = h.trace_id) AS root,
       h.received_at IS NULL AS broken,
       (SELECT f.code FROM findings f WHERE f.project_id = h.project_id AND f.trace_id = h.trace_id
          AND f.subject_type = 'hop' AND f.subject_id = h.hop_id
          AND f.code IN ('authority_lost', 'credential_forwarded')
        ORDER BY CASE f.code WHEN 'authority_lost' THEN 0 ELSE 1 END LIMIT 1) AS code
FROM hops h
WHERE h.project_id = :p AND h.trace_id = ANY(CAST(:traces AS text[]))
  AND (h.sent_at IS NOT NULL OR h.received_at IS NOT NULL)
ORDER BY h.trace_id, at, h.hop_id
""")


async def flagged_hops(conn: AsyncConnection, project_id: uuid.UUID, traces: list[str]) -> dict[str, FlaggedHop]:
    """The hop the runs-list mini chain marks: the first broken hop, else the first with lost authority or
    forwarding (query-api §4)."""
    if not traces:
        return {}
    by_trace: dict[str, list[Any]] = {}
    for h in await conn.execute(_FLAGGED, {"p": project_id, "traces": traces}):
        by_trace.setdefault(h.trace_id, []).append(h)
    out: dict[str, FlaggedHop] = {}
    for trace_id, hops in by_trace.items():
        rows = {h.hop_id: h for h in hops}
        ordered = [rows[i] for _, i in causal_order([(h.hop_id, h.parent_span_id, h.at, "hop") for h in hops],
                                                    hops[0].root)]  # fmt: skip
        pick = next((h for h in ordered if h.broken), None)
        reason = "chain_broken"
        if pick is None:
            pick = next((h for h in ordered if h.code), None)
            reason = pick.code if pick else reason
        if pick is not None:
            out[trace_id] = FlaggedHop(from_agent=pick.from_agent or "unknown", to_agent=pick.to_agent or "unknown",
                                       reason=reason)  # fmt: skip
    return out


def run_summary(r: Any, flagged: FlaggedHop | None) -> RunSummary:
    settled = r.state == "settled"
    ended = r.ended_at if settled else None
    top = None
    if r.top_finding_code and r.top_severity:
        top = TopFinding(code=r.top_finding_code, severity=r.top_severity, title=r.top_finding_title or "")
    return RunSummary(
        trace_id=r.trace_id,
        label=r.label or r.entry_operation,
        entry_operation=r.entry_operation,
        principal=Principal(ref=r.principal_ref, alias=r.principal_alias) if r.principal_ref else None,
        root_agent=r.root_agent or (r.chain[0] if r.chain else "unknown"),
        chain=list(r.chain),
        tools=list(r.tools),
        status=r.status,
        root_claim=r.root_claim,
        steps=StepCounts(
            total=r.steps_total,
            verified=r.steps_verified,
            contradicted=r.steps_contradicted,
            unverified=r.steps_unverified,
            indeterminate=r.steps_indeterminate,
        ),
        findings=FindingCounts(high=r.findings_high, medium=r.findings_medium, low=r.findings_low),
        top_finding=top,
        flagged_hop=flagged,
        started_at=iso(r.started_at) or "",
        ended_at=iso(ended),
        duration_ms=int((ended - r.started_at).total_seconds() * 1000) if ended else None,
        settled=settled,
        orphan=r.orphan,
    )


async def get_run_row(conn: AsyncConnection, project_id: uuid.UUID, trace_id: str) -> Any:
    return (await conn.execute(text(f"SELECT {_COLUMNS}, r.ruleset_version, r.summary, r.root_span_id FROM runs r "
                                    "WHERE r.project_id = :p AND r.trace_id = :t"),
                               {"p": project_id, "t": trace_id})).first()  # fmt: skip
