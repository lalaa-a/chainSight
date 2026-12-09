"""Event to row projection (backend-design §4). Filled in by WS2-05."""

import uuid
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncConnection

from ..ingest.schemas import Event


async def project_events(
    conn: AsyncConnection, project_id: uuid.UUID, events: Sequence[Event], received_at: datetime
) -> None:
    """Apply newly stored events to the read model, inside the ingest transaction."""
    return None
