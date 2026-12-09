from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from ..settings import Settings


def create_engine(settings: Settings) -> AsyncEngine:
    """Async engine with every connection pinned to UTC.

    Queries such as `current_date` in the permissions report assume a UTC session
    (database-schema §7.3).
    """
    return create_async_engine(
        settings.database_url,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_pre_ping=True,
        connect_args={"server_settings": {"timezone": "UTC"}},
    )
