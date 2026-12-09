"""Project rows. Creation is used by admin (WS2-14) and tests."""

import os
import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection


async def create_project(
    conn: AsyncConnection,
    slug: str,
    name: str,
    *,
    retention_days: int = 14,
    settle_after_s: int = 10,
    created_by: uuid.UUID | None = None,
) -> uuid.UUID:
    """Insert a project with a fresh 32-byte fingerprint salt and return its id."""
    return await conn.scalar(
        text(
            "INSERT INTO projects (slug, name, fingerprint_salt, retention_days, settle_after_s, created_by) "
            "VALUES (:slug, :name, :salt, :retention, :settle, :by) RETURNING project_id"
        ),
        {"slug": slug, "name": name, "salt": os.urandom(32), "retention": retention_days, "settle": settle_after_s,
         "by": created_by},
    )  # fmt: skip
