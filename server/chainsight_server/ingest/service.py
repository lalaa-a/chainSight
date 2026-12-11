"""Batch ingest: validate, append idempotently, project, record emitter stats (backend-design §3)."""

import json
import logging
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from ..auth.keys import ResolvedKey
from ..jobs.queue import enqueue_settle
from ..projections import project_events
from .schemas import Event, uuid7_time
from .validate import ROLE_REASONS, KeyScope, Rejection, validate_event

log = logging.getLogger("chainsight.ingest")


@dataclass
class BatchResult:
    accepted: int = 0
    duplicates: int = 0
    rejected: list[Rejection] = field(default_factory=list)


class AllEventsForbidden(Exception):
    """Every event in the batch was refused for the key's role: the API answers 403."""

    def __init__(self, rejected: list[Rejection]) -> None:
        self.rejected = rejected
        super().__init__(rejected[0].reason)


_APPEND = text("""
INSERT INTO raw_events (project_id, event_id, event_ts, received_at, key_id, type, schema_version, trace_id,
                        span_id, parent_span_id, emitter_kind, emitter_name, emitter_instance, occurred_at, seq,
                        payload)
SELECT :project_id, u.event_id, u.event_ts, :received_at, :key_id, u.type, u.schema_version, u.trace_id,
       u.span_id, u.parent_span_id, u.emitter_kind, u.emitter_name, u.emitter_instance, u.occurred_at, u.seq,
       u.payload::jsonb
FROM unnest(CAST(:event_ids AS uuid[]), CAST(:event_ts AS timestamptz[]), CAST(:types AS text[]),
            CAST(:versions AS smallint[]), CAST(:trace_ids AS text[]), CAST(:span_ids AS text[]),
            CAST(:parent_span_ids AS text[]), CAST(:emitter_kinds AS text[]), CAST(:emitter_names AS text[]),
            CAST(:emitter_instances AS text[]), CAST(:occurred_ats AS timestamptz[]), CAST(:seqs AS bigint[]),
            CAST(:payloads AS text[]))
     AS u(event_id, event_ts, type, schema_version, trace_id, span_id, parent_span_id, emitter_kind, emitter_name,
          emitter_instance, occurred_at, seq, payload)
ON CONFLICT (project_id, event_id) DO NOTHING
RETURNING event_id
""")

_STATS = text("""
INSERT INTO emitter_stats (project_id, emitter_kind, emitter_name, instance_id, bucket, events_accepted, dropped,
                           max_seq)
VALUES (:project_id, :kind, :name, :instance, date_trunc('minute', CAST(:at AS timestamptz)), :accepted, :dropped,
        :max_seq)
ON CONFLICT (project_id, emitter_name, instance_id, bucket) DO UPDATE SET
    events_accepted = emitter_stats.events_accepted + EXCLUDED.events_accepted,
    dropped = emitter_stats.dropped + EXCLUDED.dropped,
    max_seq = greatest(emitter_stats.max_seq, EXCLUDED.max_seq)
""")


def _columns(events: list[Event]) -> dict[str, list[Any]]:
    return {
        "event_ids": [e.event_id for e in events],
        "event_ts": [uuid7_time(e.event_id) for e in events],
        "types": [e.type for e in events],
        "versions": [e.schema_version for e in events],
        "trace_ids": [e.trace_id for e in events],
        "span_ids": [e.span_id for e in events],
        "parent_span_ids": [e.parent_span_id for e in events],
        "emitter_kinds": [e.emitter.kind for e in events],
        "emitter_names": [e.emitter.name for e in events],
        "emitter_instances": [e.emitter.instance_id for e in events],
        "occurred_ats": [e.occurred_at for e in events],
        "seqs": [e.seq for e in events],
        # The validated event, never the raw request body (backend-design §9).
        "payloads": [json.dumps(e.model_dump(mode="json"), separators=(",", ":")) for e in events],
    }


async def _lock_traces(conn: AsyncConnection, project_id: uuid.UUID, events: list[Event]) -> None:
    # Sorted order: concurrent batches for the same runs serialize without deadlock.
    for trace_id in sorted({e.trace_id for e in events if e.trace_id}):
        await conn.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(CAST(:p AS text) || :t, 0))"),
            {"p": str(project_id), "t": trace_id},
        )


async def _record_stats(
    conn: AsyncConnection, project_id: uuid.UUID, stored: list[Event], first: Event, dropped: int, at: datetime
) -> None:
    groups: dict[tuple[str, str, str], list[Event]] = defaultdict(list)
    for e in stored:
        groups[(e.emitter.kind, e.emitter.name, e.emitter.instance_id)].append(e)
    # The SDK's drop counter belongs to the batch's emitter: its first event (ingest-api §5).
    batch_emitter = (first.emitter.kind, first.emitter.name, first.emitter.instance_id)
    if dropped and batch_emitter not in groups:
        groups[batch_emitter] = []
    # Sorted, like the trace locks, so two batches upserting the same rows cannot deadlock.
    for (kind, name, instance), events in sorted(groups.items()):
        await conn.execute(
            _STATS,
            {
                "project_id": project_id, "kind": kind, "name": name, "instance": instance, "at": at,
                "accepted": len(events), "dropped": dropped if (kind, name, instance) == batch_emitter else 0,
                "max_seq": max((e.seq for e in events), default=None),
            },
        )  # fmt: skip


async def ingest_batch(
    engine: AsyncEngine,
    key: ResolvedKey,
    raw_events: list[Any],
    dropped: int,
    now: datetime,
    *,
    settle_max_age_s: int = 900,
    job_max_attempts: int = 5,
) -> BatchResult:
    scope = KeyScope(role=key.role, bound_name=key.bound_name, retention_days=key.retention_days)
    result = BatchResult()
    valid: list[Event] = []
    for index, raw in enumerate(raw_events):
        try:
            outcome = validate_event(raw, index, scope, now)
        except Exception:  # a validator bug must cost one event, never the batch
            log.exception("ingest: unexpected validation error")
            outcome = Rejection(index, None, "schema_invalid: event could not be validated")
        if isinstance(outcome, Rejection):
            result.rejected.append(outcome)
        else:
            valid.append(outcome)

    if not valid:
        if result.rejected and all(r.prefix in ROLE_REASONS for r in result.rejected):
            raise AllEventsForbidden(result.rejected)
        return result

    async with engine.begin() as conn:
        await _lock_traces(conn, key.project_id, valid)
        rows = await conn.execute(_APPEND, {"project_id": key.project_id, "received_at": now, "key_id": key.key_id,
                                            **_columns(valid)})  # fmt: skip
        inserted = {row.event_id for row in rows}
        # The same event_id twice in one batch: the first copy is the one stored.
        stored: list[Event] = []
        for e in valid:
            if e.event_id in inserted:
                stored.append(e)
                inserted.discard(e.event_id)
        await project_events(conn, key.project_id, stored, now)
        # Debounced settle job per touched run (backend-design §5).
        await enqueue_settle(conn, key.project_id, [e.trace_id for e in stored if e.trace_id], now,
                             settle_max_age_s, job_max_attempts)  # fmt: skip
        # A batch of only duplicates is a retry of one already committed: its drop count is
        # already recorded, so it is not added twice.
        await _record_stats(conn, key.project_id, stored, valid[0], dropped if stored else 0, now)

    result.accepted = len(stored)
    result.duplicates = len(valid) - len(stored)
    return result
