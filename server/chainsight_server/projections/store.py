"""Load and write one run's rows (backend-design §4). All SQL of the projector lives here.

Column names in the generated statements come from the row templates in `model`, never
from input, so building the SQL text from them is safe.
"""

import json
import uuid
from collections.abc import Iterable, Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from ..ingest.schemas import Event, ToolReport
from .model import Row, RunRows, invocation_row, new_hop, new_run, new_step

_EPOCH = datetime.fromisoformat("1970-01-01T00:00:00+00:00")
RUN_COLUMNS = list(new_run("", _EPOCH, _EPOCH))
HOP_COLUMNS = list(new_hop("", ""))
STEP_COLUMNS = list(new_step("", ""))
CLAIM_COLUMNS = ["event_id", "trace_id", "subject_type", "subject_id", "agent", "status", "reason_code",
                 "claimed_effects", "reported_at", "emitter_instance", "seq"]  # fmt: skip
EVIDENCE_FIELDS = {"effect_kind": "effect_kind", "effect_resource_ref": "resource_ref",
                   "version_before": "version_before", "version_after": "version_after",
                   "digest_after": "digest_after"}  # fmt: skip
INVOCATION_COLUMNS = [
    "tool", "invocation_id", "event_id", "trace_id", "step_id", "attempt", "operation", "caller_agent",
    "caller_chain", "context", "credential", "received_at", "reported_at", "decision_result",
    "decision_reason_code", "required_scopes", "missing_scopes", "outcome", "idempotency_key_hash",
    "idempotency_replayed", "duration_ms",
]  # fmt: skip
JSON_COLUMNS = {"root_credential", "outbound_credential", "inbound_credential", "exchange", "agent_attempts",
                "claimed_effects", "credential"}  # fmt: skip


def _insert(table: str, columns: Sequence[str], key: Sequence[str] | None = None, returning: str = "") -> Any:
    """INSERT one row; with `key`, an upsert that overwrites every other column, else DO NOTHING."""
    values = ", ".join(f"CAST(:{c} AS jsonb)" if c in JSON_COLUMNS else f":{c}" for c in ["project_id", *columns])
    if key is None:
        conflict = "ON CONFLICT DO NOTHING"
    else:
        updates = ", ".join(f"{c} = EXCLUDED.{c}" for c in columns if c not in key)
        conflict = f"ON CONFLICT (project_id, {', '.join(key)}) DO UPDATE SET {updates}"
    return text(f"INSERT INTO {table} (project_id, {', '.join(columns)}) VALUES ({values}) {conflict} {returning}")


_RUN_UPSERT = _insert("runs", RUN_COLUMNS, ["trace_id"])
_HOP_UPSERT = _insert("hops", HOP_COLUMNS, ["trace_id", "hop_id"])
_STEP_UPSERT = _insert("steps", STEP_COLUMNS, ["trace_id", "step_id"])
_CLAIM_INSERT = _insert("claims", CLAIM_COLUMNS)  # claims are insert-only
_INVOCATION_INSERT = _insert("invocations", INVOCATION_COLUMNS, returning="RETURNING tool, invocation_id")
_EVIDENCE_INSERT = text(
    "INSERT INTO evidence (project_id, tool, invocation_id, effect_kind, resource_ref, version_before, "
    "version_after, digest_after) VALUES (:project_id, :tool, :invocation_id, :effect_kind, :effect_resource_ref, "
    ":version_before, :version_after, :digest_after) ON CONFLICT (project_id, tool, invocation_id) DO NOTHING"
)


def _params(project_id: uuid.UUID, row: Row, columns: Iterable[str]) -> dict[str, Any]:
    params: dict[str, Any] = {"project_id": project_id}
    for c in columns:
        value = row[c]
        params[c] = json.dumps(value, separators=(",", ":")) if c in JSON_COLUMNS and value is not None else value
    return params


def _row(mapping: Any) -> Row:
    row = dict(mapping)
    for c in JSON_COLUMNS & row.keys():
        if isinstance(row[c], str):
            row[c] = json.loads(row[c])
    for c, value in row.items():
        if isinstance(value, tuple):
            row[c] = list(value)
    return row


async def load_run(conn: AsyncConnection, project_id: uuid.UUID, trace_id: str, *, lock: bool = True) -> RunRows:
    """Everything stored for one run. The run row is locked so a settle job and the projector serialize;
    readers that change nothing pass `lock=False`."""
    rows = RunRows(trace_id)
    p = {"p": project_id, "t": trace_id}
    found = (await conn.execute(
        text(f"SELECT {', '.join(RUN_COLUMNS)} FROM runs WHERE project_id = :p AND trace_id = :t"
             + (" FOR UPDATE" if lock else "")), p
    )).mappings().first()  # fmt: skip
    if found is None:
        return rows
    rows.run = _row(found)
    for m in (await conn.execute(
        text(f"SELECT {', '.join(HOP_COLUMNS)} FROM hops WHERE project_id = :p AND trace_id = :t"), p
    )).mappings():  # fmt: skip
        rows.hops[m["hop_id"]] = _row(m)
    for m in (await conn.execute(
        text(f"SELECT {', '.join(STEP_COLUMNS)} FROM steps WHERE project_id = :p AND trace_id = :t"), p
    )).mappings():  # fmt: skip
        rows.steps[m["step_id"]] = _row(m)
    rows.claims = [_row(m) for m in (await conn.execute(
        text(f"SELECT {', '.join(CLAIM_COLUMNS)} FROM claims WHERE project_id = :p AND trace_id = :t "
             "ORDER BY event_id"),
        p,
    )).mappings()]  # fmt: skip
    evidence = ", ".join(f"e.{column} AS {field}" for field, column in EVIDENCE_FIELDS.items())
    rows.invocations = [_row(m) for m in (await conn.execute(
        text(f"SELECT {', '.join('i.' + c for c in INVOCATION_COLUMNS)}, {evidence} FROM invocations i "
             "JOIN evidence e USING (project_id, tool, invocation_id) WHERE i.project_id = :p AND i.trace_id = :t"),
        p,
    )).mappings()]  # fmt: skip
    return rows


async def load_manifest_scopes(conn: AsyncConnection, project_id: uuid.UUID, rows: RunRows) -> None:
    tools = sorted({s["tool"] for s in rows.steps.values() if s["tool"]})
    if not tools:
        return
    result = await conn.execute(
        text("SELECT tool, name, required_scopes FROM tool_operations WHERE project_id = :p AND tool = ANY(:tools)"),
        {"p": project_id, "tools": tools},
    )
    rows.manifest_scopes = {(r.tool, r.name): list(r.required_scopes) for r in result}


async def write_run(conn: AsyncConnection, project_id: uuid.UUID, rows: RunRows) -> None:
    """Upsert the run, its hops and its steps (parents first, for the foreign keys)."""
    assert rows.run is not None
    await conn.execute(_RUN_UPSERT, _params(project_id, rows.run, RUN_COLUMNS))
    if rows.hops:
        await conn.execute(_HOP_UPSERT, [_params(project_id, h, HOP_COLUMNS) for _, h in sorted(rows.hops.items())])
    if rows.steps:
        await conn.execute(_STEP_UPSERT, [_params(project_id, s, STEP_COLUMNS) for _, s in sorted(rows.steps.items())])


async def insert_claims(conn: AsyncConnection, project_id: uuid.UUID, claims: Sequence[Row]) -> None:
    if claims:
        await conn.execute(_CLAIM_INSERT, [_params(project_id, c, CLAIM_COLUMNS) for c in claims])


async def insert_invocations(conn: AsyncConnection, project_id: uuid.UUID, invocations: Sequence[Row]) -> set[tuple]:
    """Insert invocations with their evidence. Returns the keys of those already stored (not inserted)."""
    skipped: set[tuple] = set()
    # Sorted, so two batches inserting the same keys wait on each other in one order.
    for inv in sorted(invocations, key=lambda i: (i["tool"], i["invocation_id"])):
        inserted = (await conn.execute(_INVOCATION_INSERT, _params(project_id, inv, INVOCATION_COLUMNS))).first()
        if inserted is None:
            skipped.add((inv["tool"], inv["invocation_id"]))
            continue
        await conn.execute(_EVIDENCE_INSERT, {"project_id": project_id, "tool": inv["tool"],
                                              "invocation_id": inv["invocation_id"],
                                              **{f: inv[f] for f in EVIDENCE_FIELDS}})  # fmt: skip
    return skipped


async def insert_unlinked(conn: AsyncConnection, project_id: uuid.UUID, reports: Sequence[ToolReport]) -> None:
    """A `tool.report` without context: invocation and evidence only, no run (backend-design §4)."""
    await insert_invocations(conn, project_id, [invocation_row(e) for e in reports])


_CATALOG = {
    "agent": text(
        "INSERT INTO agents (project_id, name, first_seen, last_seen) VALUES (:p, :name, :at, :at) "
        "ON CONFLICT (project_id, name) DO UPDATE SET first_seen = least(agents.first_seen, EXCLUDED.first_seen), "
        "last_seen = greatest(agents.last_seen, EXCLUDED.last_seen)"
    ),
    "tool": text(
        "INSERT INTO tools (project_id, name, first_seen, last_seen) VALUES (:p, :name, :at, :at) "
        "ON CONFLICT (project_id, name) DO UPDATE SET first_seen = least(tools.first_seen, EXCLUDED.first_seen), "
        "last_seen = greatest(tools.last_seen, EXCLUDED.last_seen)"
    ),
}


async def touch_catalog(
    conn: AsyncConnection, project_id: uuid.UUID, events: Sequence[Event], received_at: datetime
) -> None:
    """Upsert `agents` and `tools` for the emitters of a batch, at server receive time."""
    for kind in ("agent", "tool"):  # fixed table order, sorted names: no deadlock between batches
        names = sorted({e.emitter.name for e in events if e.emitter.kind == kind})
        if names:
            await conn.execute(_CATALOG[kind], [{"p": project_id, "name": n, "at": received_at} for n in names])
