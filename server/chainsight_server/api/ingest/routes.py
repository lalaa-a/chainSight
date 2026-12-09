"""Ingest endpoints under /v1 (ingest-api §1): events, tool manifests, SDK config."""

import base64
import json
import logging
import zlib
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import InterfaceError, OperationalError

from ...auth.keys import KeyResolver, LookupsExhausted, ResolvedKey
from ...ingest.manifest import Manifest, store_manifest
from ...ingest.ratelimit import TokenBuckets, retry_after
from ...ingest.schemas import ACCEPTED_SCHEMA_VERSIONS, CHAIN_MAX, MAX_EVENT_BYTES, MAX_EVENTS_PER_BATCH, SCHEMA_VERSION
from ...ingest.service import AllEventsForbidden, ingest_batch
from ...problems import Problem
from ...settings import Settings

log = logging.getLogger("chainsight.ingest")
router = APIRouter(prefix="/v1")

# Transient database failures: the SDK may retry the whole batch.
_UNAVAILABLE = (OperationalError, InterfaceError, OSError, TimeoutError)


class IngestLimits:
    """Per-replica rate limits (ingest-api §10)."""

    def __init__(self, settings: Settings) -> None:
        self.requests = TokenBuckets(settings.ingest_rps_per_key, 2 * settings.ingest_rps_per_key)
        self.key_events = TokenBuckets(settings.ingest_events_per_s_per_key, settings.ingest_events_per_s_per_key)
        self.project_events = TokenBuckets(
            settings.ingest_events_per_s_per_project, settings.ingest_events_per_s_per_project
        )
        self.slow = TokenBuckets(6 / 60, 6)  # manifest and sdk/config: 6 a minute per key

    @staticmethod
    def check(wait: float) -> None:
        if wait > 0:
            seconds = retry_after(wait)
            raise Problem(429, "Rate limit exceeded; retry later.", headers={"Retry-After": str(seconds)},
                          retry_after_s=seconds)  # fmt: skip


def _unauthorized(detail: str) -> Problem:
    return Problem(401, detail, headers={"WWW-Authenticate": "Bearer"})


async def authenticate(request: Request) -> ResolvedKey:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise _unauthorized("Send an ingest key as 'Authorization: Bearer csk_...'.")
    resolver: KeyResolver = request.app.state.key_resolver
    try:
        key = await resolver.resolve(token.strip())
    except _UNAVAILABLE as exc:
        raise Problem(503, "The database is unavailable.", headers={"Retry-After": "2"}) from exc
    except LookupsExhausted as exc:
        IngestLimits.check(exc.wait_s)
        raise  # unreachable: check raises for any positive wait
    if key is None:
        raise _unauthorized("The key is unknown or revoked.")
    return key


Key = Annotated[ResolvedKey, Depends(authenticate)]


def _limits(request: Request) -> IngestLimits:
    return request.app.state.ingest_limits


async def _read_body(request: Request, settings: Settings) -> bytes:
    media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media_type != "application/json":
        raise Problem(415, "Send the body as Content-Type: application/json.")
    encoding = request.headers.get("content-encoding", "identity").strip().lower()
    if encoding not in ("identity", "gzip"):
        raise Problem(415, "Content-Encoding must be gzip or absent.")

    # The wire size cap applies to the bytes as sent, compressed or not.
    too_large = Problem(413, f"The body is larger than {settings.max_batch_bytes_gzip} bytes as sent.")
    declared = request.headers.get("content-length")
    if declared and declared.isascii() and declared.isdigit() and int(declared) > settings.max_batch_bytes_gzip:
        raise too_large
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > settings.max_batch_bytes_gzip:
            raise too_large
        chunks.append(chunk)
    body = b"".join(chunks)
    if encoding == "identity":
        return body

    # Streamed decompression with a hard cap (zip-bomb guard).
    inflater = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        raw = inflater.decompress(body, settings.max_batch_bytes_raw + 1)
    except zlib.error as exc:
        raise Problem(422, "The body is not valid gzip.", errors=[]) from exc
    if len(raw) > settings.max_batch_bytes_raw or inflater.unconsumed_tail:
        raise Problem(413, f"The body is larger than {settings.max_batch_bytes_raw} bytes after decompression.")
    if not inflater.eof:
        raise Problem(422, "The gzip stream is truncated.", errors=[])
    if inflater.unused_data:
        raise Problem(422, "Send exactly one gzip member with no trailing data.", errors=[])
    return raw


def _parse_batch(body: bytes) -> list[Any]:
    try:
        doc = json.loads(body)
    except (ValueError, RecursionError) as exc:  # UnicodeDecodeError is a ValueError
        raise Problem(422, "The body is not valid JSON.", errors=[{"loc": [], "msg": "invalid JSON"}]) from exc
    if not isinstance(doc, dict) or set(doc) != {"events"} or not isinstance(doc["events"], list):
        raise Problem(422, 'The body must be {"events": [...]}.', errors=[{"loc": [], "msg": "expected {events: []}"}])
    events = doc["events"]
    if not 1 <= len(events) <= MAX_EVENTS_PER_BATCH:
        raise Problem(422, f"Send 1 to {MAX_EVENTS_PER_BATCH} events per batch.",
                      errors=[{"loc": ["events"], "msg": f"{len(events)} events"}])  # fmt: skip
    return events


def _dropped(request: Request) -> int:
    # Optional telemetry hint: an unreadable value is ignored rather than failing the batch (fail-open).
    value = request.headers.get("x-chainsight-dropped", "0").strip()
    return int(value) if value.isascii() and value.isdigit() and len(value) <= 12 else 0


@router.post("/events", status_code=202)
async def post_events(request: Request, key: Key) -> JSONResponse:
    settings: Settings = request.app.state.settings
    limits = _limits(request)
    limits.check(limits.requests.take(key.key_id))
    events = _parse_batch(await _read_body(request, settings))
    limits.check(limits.key_events.take(key.key_id, len(events)))
    limits.check(limits.project_events.take(key.project_id, len(events)))
    try:
        result = await ingest_batch(request.app.state.engine, key, events, _dropped(request), datetime.now(UTC),
                                    settle_max_age_s=settings.settle_max_age_s,
                                    job_max_attempts=settings.job_max_attempts)  # fmt: skip
    except AllEventsForbidden as exc:
        raise Problem(
            403, exc.rejected[0].reason.split(": ", 1)[-1], title="Key role cannot send these events"
        ) from exc
    except _UNAVAILABLE as exc:
        log.warning("ingest: database unavailable", exc_info=True)
        raise Problem(503, "The database is unavailable; retry the whole batch.", headers={"Retry-After": "2"}) from exc
    return JSONResponse(
        {
            "accepted": result.accepted,
            "duplicates": result.duplicates,
            "rejected": [{"index": r.index, "event_id": r.event_id, "reason": r.reason} for r in result.rejected],
        },
        status_code=202,
    )


@router.put("/tools/{tool}/manifest")
async def put_manifest(tool: str, request: Request, key: Key) -> dict[str, Any]:
    limits = _limits(request)
    limits.check(limits.slow.take(("manifest", key.key_id)))
    if key.role != "tool" or key.bound_name != tool:
        raise Problem(403, "Only the tool key bound to this tool may publish its manifest.")
    body = await _read_body(request, request.app.state.settings)
    try:
        manifest = Manifest.model_validate_json(body)
    except ValidationError as exc:
        errors = [{"loc": [str(p) for p in e["loc"]], "msg": e["msg"]} for e in exc.errors(include_input=False)]
        raise Problem(422, "The manifest does not match the schema.", errors=errors) from exc
    if manifest.tool != tool:
        raise Problem(403, "The manifest's tool must equal the tool in the path.")
    try:
        async with request.app.state.engine.begin() as conn:
            changed = await store_manifest(conn, key.project_id, manifest, datetime.now(UTC))
    except _UNAVAILABLE as exc:
        raise Problem(503, "The database is unavailable.", headers={"Retry-After": "2"}) from exc
    return {"tool": tool, "version": manifest.version, "operations": len(manifest.operations), "changed": changed}


@router.get("/sdk/config")
async def sdk_config(request: Request, key: Key) -> JSONResponse:
    limits = _limits(request)
    limits.check(limits.slow.take(("config", key.key_id)))
    settings: Settings = request.app.state.settings
    async with request.app.state.engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT slug, fingerprint_salt, salt_epoch FROM projects WHERE project_id = :p"),
                {"p": key.project_id},
            )
        ).one()
    body = {
        "project": row.slug,
        "fingerprint_salt": base64.b64encode(bytes(row.fingerprint_salt)).decode(),
        "salt_epoch": row.salt_epoch,
        "schema": {"current": SCHEMA_VERSION, "accepted": list(ACCEPTED_SCHEMA_VERSIONS)},
        "limits": {
            "max_batch_events": MAX_EVENTS_PER_BATCH,
            "max_batch_bytes_gzip": settings.max_batch_bytes_gzip,
            "max_event_bytes": MAX_EVENT_BYTES,
            "label_max": 80,
            "alias_max": 64,
            "chain_max": CHAIN_MAX,
        },
        "flush": {
            "interval_ms": 1000,
            "max_events": 200,
            "max_queue_events": 10000,
            "backoff_initial_ms": 500,
            "backoff_max_ms": 30000,
        },
        "server_time": datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
    }
    # The salt is a secret: never cached by any intermediary.
    return JSONResponse(body, headers={"Cache-Control": "no-store"})
