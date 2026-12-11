"""FastAPI app factory: `uvicorn chainsight_server.main:app` (backend-design §2)."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from . import problems
from .admin import bootstrap_admin
from .api.admin.auth import router as auth_router
from .api.admin.projects import router as admin_router
from .api.ingest.routes import IngestLimits
from .api.ingest.routes import router as ingest_router
from .api.query.routes import router as query_router
from .auth.keys import KeyResolver
from .auth.passwords import WeakPassword, warm_up
from .auth.sessions import LoginThrottle
from .db import create_engine
from .db.migrations import current_revision, head_revision
from .request_id import RequestIdMiddleware
from .settings import Settings, get_settings

log = logging.getLogger("chainsight.api")


def create_app(settings: Settings | None = None, engine: AsyncEngine | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        own_engine = engine is None
        app.state.engine = engine or create_engine(settings)
        app.state.key_resolver = KeyResolver(app.state.engine, settings.key_cache_ttl_s)
        app.state.ingest_limits = IngestLimits(settings)
        app.state.login_throttle = LoginThrottle()
        await warm_up()
        if not settings.trusted_proxy_ips and settings.cookie_secure:
            log.warning("CHAINSIGHT_TRUSTED_PROXY_IPS is empty: if sign-ins come through the dashboard BFF they all "
                        "share one IP, and five failures anywhere block every sign-in for 15 minutes")  # fmt: skip
        try:
            async with app.state.engine.begin() as conn:
                if await bootstrap_admin(conn, settings):
                    log.info("created the bootstrap admin user")
        except WeakPassword as exc:
            log.error("bootstrap admin not created: %s", exc)
        except Exception:  # an unmigrated database must not stop the API; /readyz reports it
            log.warning("bootstrap admin: skipped", exc_info=True)
        try:
            yield
        finally:
            if own_engine:
                await app.state.engine.dispose()

    app = FastAPI(title="ChainSight", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.add_middleware(RequestIdMiddleware)
    problems.install(app)
    app.include_router(ingest_router)
    app.include_router(auth_router)
    app.include_router(query_router)
    app.include_router(admin_router)

    @app.get("/healthz", include_in_schema=False)
    async def healthz() -> dict[str, str]:
        """Liveness: the process is up. No database call."""
        return {"status": "ok"}

    @app.get("/readyz", include_in_schema=False)
    async def readyz(request: Request) -> JSONResponse:
        """Readiness: the database answers and its schema is at the expected head."""
        expected = head_revision()
        try:
            async with request.app.state.engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
                current = await current_revision(conn)
        except Exception:
            log.warning("readiness check: database unavailable", exc_info=True)
            return problems.problem_response(request, 503, "The database is unavailable.", headers={"Retry-After": "2"})
        if current != expected:
            return problems.problem_response(
                request, 503, f"Database schema is at {current or 'no revision'}; expected {expected}."
            )
        return JSONResponse({"status": "ready", "revision": current})

    return app


def __getattr__(name: str) -> FastAPI:
    # `chainsight_server.main:app` builds the app lazily, so importing this module
    # (tests, tooling) does not require the environment variables.
    if name == "app":
        return create_app()
    raise AttributeError(name)
