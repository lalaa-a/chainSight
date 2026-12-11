"""Tool manifests: PUT /v1/tools/{tool}/manifest replaces a tool's declared operations (ingest-api §6)."""

import uuid
from datetime import datetime
from typing import Annotated

from pydantic import Field, StringConstraints, model_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from .schemas import EffectKind, Model, Name, Operation, Scope


class ManifestOperation(Model):
    name: Operation
    required_scopes: Annotated[list[Scope], Field(max_length=32)]
    effect: EffectKind
    idempotent: bool
    resource_pattern: Annotated[str, StringConstraints(min_length=1, max_length=128)] | None = None


class Manifest(Model):
    tool: Name
    version: Annotated[str, StringConstraints(min_length=1, max_length=32)]
    operations: Annotated[list[ManifestOperation], Field(min_length=1, max_length=200)]

    @model_validator(mode="after")
    def _unique_names(self) -> "Manifest":
        names = [op.name for op in self.operations]
        if len(names) != len(set(names)):
            raise ValueError("operation names must be unique")
        return self


def _normalized(ops: list[ManifestOperation]) -> list[tuple]:
    return sorted((o.name, tuple(sorted(set(o.required_scopes))), o.effect, o.idempotent, o.resource_pattern)
                  for o in ops)  # fmt: skip


async def store_manifest(conn: AsyncConnection, project_id: uuid.UUID, manifest: Manifest, now: datetime) -> bool:
    """Replace the tool's operations. Returns whether anything changed."""
    # Serialize publishers of one tool, including two first publications (no row to lock yet).
    await conn.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended('manifest|' || CAST(:p AS text) || '|' || :t, 0))"),
        {"p": str(project_id), "t": manifest.tool},
    )
    current = await conn.execute(
        text("SELECT manifest_version FROM tools WHERE project_id = :p AND name = :t"),
        {"p": project_id, "t": manifest.tool},
    )
    row = current.one_or_none()
    stored_ops = await conn.execute(
        text("SELECT name, required_scopes, effect, idempotent, resource_pattern FROM tool_operations "
             "WHERE project_id = :p AND tool = :t"),
        {"p": project_id, "t": manifest.tool},
    )  # fmt: skip
    before = sorted((r.name, tuple(r.required_scopes), r.effect, r.idempotent, r.resource_pattern) for r in stored_ops)
    if row is not None and row.manifest_version == manifest.version and before == _normalized(manifest.operations):
        return False

    await conn.execute(
        text("""
            INSERT INTO tools (project_id, name, manifest_version, manifest_updated_at, first_seen, last_seen)
            VALUES (:p, :t, :v, :now, :now, :now)
            ON CONFLICT (project_id, name) DO UPDATE SET
                manifest_version = EXCLUDED.manifest_version, manifest_updated_at = EXCLUDED.manifest_updated_at
        """),
        {"p": project_id, "t": manifest.tool, "v": manifest.version, "now": now},
    )
    await conn.execute(text("DELETE FROM tool_operations WHERE project_id = :p AND tool = :t"),
                       {"p": project_id, "t": manifest.tool})  # fmt: skip
    for op in manifest.operations:
        await conn.execute(
            text("INSERT INTO tool_operations (project_id, tool, name, required_scopes, effect, idempotent, "
                 "resource_pattern) VALUES (:p, :t, :n, :s, :e, :i, :r)"),
            {"p": project_id, "t": manifest.tool, "n": op.name, "s": sorted(set(op.required_scopes)), "e": op.effect,
             "i": op.idempotent, "r": op.resource_pattern},
        )  # fmt: skip
    return True
