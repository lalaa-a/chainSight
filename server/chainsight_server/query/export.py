"""Evidence bundle for one run (query-api §8; backend-design §11, export bundle hashing).

Built from the same read models as the detail endpoints, from one snapshot of the run, and hashed
over its canonical JSON so a reader can check that it has not changed since it was exported.
"""

import hashlib
import json
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncConnection

from .detail import hop_detail_of, load, run_detail_of, step_detail_of
from .runs import iso

BUNDLE_VERSION = 1


def canonical(obj: Any) -> bytes:
    """UTF-8, keys sorted, no insignificant whitespace, no non-ASCII escaping. The schema has no floats."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def seal(bundle: dict[str, Any]) -> dict[str, Any]:
    """The bundle with `sha256` over the canonical JSON of everything else."""
    body = {k: v for k, v in bundle.items() if k != "sha256"}
    return {**body, "sha256": hashlib.sha256(canonical(body)).hexdigest()}


async def export_run(conn: AsyncConnection, project_id: uuid.UUID, slug: str, trace_id: str,
                     now: datetime) -> dict[str, Any] | None:  # fmt: skip
    loaded = await load(conn, project_id, trace_id)
    if loaded is None:
        return None
    run = await run_detail_of(conn, project_id, loaded)
    return seal({
        "bundle_version": BUNDLE_VERSION,
        "generated_at": iso(now),
        "project": slug,
        "run": run.model_dump(mode="json", by_alias=True),
        "hops": [hop_detail_of(loaded, h.hop_id).model_dump(mode="json", by_alias=True) for h in run.hops],
        "steps": [step_detail_of(loaded, s.step_id).model_dump(mode="json", by_alias=True) for s in run.steps],
    })  # fmt: skip
