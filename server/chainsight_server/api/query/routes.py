"""Dashboard read API under `/api/v1` (query-api §3 to §7). Every route needs a session."""

import re
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import text

from ...auth.sessions import User
from ...problems import Problem
from ...query.detail import hop_detail, run_detail, step_detail
from ...query.export import export_run
from ...query.models import (
    FindingCode,
    HopDetail,
    PermissionsReport,
    ProjectSummary,
    RunDetail,
    RunsPage,
    RunStatus,
    StatusCounts,
    StepDetail,
)
from ...query.permissions import Window, permissions_report
from ...query.runs import BadCursor, iso, list_runs
from ..deps import ProjectAccess, current_user, project_access

router = APIRouter(prefix="/api/v1", tags=["query"])

Access = Annotated[ProjectAccess, Depends(project_access)]
TraceId = Annotated[str, Path(max_length=32)]
SpanId = Annotated[str, Path(max_length=16)]

_PROJECTS = text("""
SELECT p.slug, p.name, p.created_at, r.status, count(r.trace_id) AS n
FROM projects p JOIN memberships m USING (project_id)
LEFT JOIN runs r ON r.project_id = p.project_id AND r.started_at >= :since
WHERE m.user_id = :u AND (CAST(:slug AS text) IS NULL OR p.slug = :slug)
GROUP BY p.project_id, p.slug, p.name, p.created_at, r.status
ORDER BY p.created_at DESC, p.slug
""")


async def project_summaries(request: Request, user: User, slug: str | None = None) -> list[ProjectSummary]:
    out: dict[str, ProjectSummary] = {}
    async with request.app.state.engine.connect() as conn:
        rows = await conn.execute(_PROJECTS, {"u": user.user_id, "slug": slug,
                                              "since": datetime.now(UTC) - timedelta(days=7)})  # fmt: skip
        for r in rows:
            p = out.setdefault(r.slug, ProjectSummary(slug=r.slug, name=r.name, created_at=iso(r.created_at) or "",
                                                      runs_7d=0, status_counts=StatusCounts.zero()))  # fmt: skip
            if r.status is not None:
                setattr(p.status_counts, r.status, r.n)
                p.runs_7d += r.n
    return list(out.values())


@router.get("/projects")
async def projects(request: Request, user: Annotated[User, Depends(current_user)]) -> list[ProjectSummary]:
    """Projects the user belongs to, newest first."""
    found = await project_summaries(request, user)
    return found


@router.get("/projects/{project}")
async def project(request: Request, access: Access) -> ProjectSummary:
    [found] = await project_summaries(request, access.user, access.slug)
    return found


def _clean(value: str | None) -> str | None:
    """Trimmed, without NUL characters (PostgreSQL text cannot hold them); empty means no filter."""
    value = (value or "").replace("\x00", "").strip()
    return value or None


@router.get("/projects/{project}/runs")
async def runs(
    request: Request,
    access: Access,
    status: RunStatus | None = None,
    finding: FindingCode | None = None,
    agent: Annotated[str | None, Query(max_length=63)] = None,
    q: Annotated[str | None, Query(max_length=80)] = None,
    sort: Annotated[str, Query(pattern="^(attention|newest)$")] = "attention",
    cursor: Annotated[str | None, Query(max_length=512)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> RunsPage:
    async with request.app.state.engine.connect() as conn:
        try:
            return await list_runs(conn, access.project_id, status=status, finding=finding,
                                   q=_clean(q), sort=sort, agent=_clean(agent),  # type: ignore[arg-type]
                                   cursor=cursor, limit=limit)  # fmt: skip
        except BadCursor as exc:
            raise Problem(422, str(exc), errors=[{"loc": ["query", "cursor"], "msg": str(exc)}]) from None


def _not_found(what: str) -> Problem:
    return Problem(404, f"No such {what}.")


def _ids(trace_id: str, span_id: str | None = None) -> None:
    """Malformed ids cannot name anything: 404, and never sent to the database."""
    if not re.fullmatch(r"[0-9a-f]{32}", trace_id) or (span_id is not None and not re.fullmatch(r"[0-9a-f]{16}",
                                                                                              span_id)):  # fmt: skip
        raise _not_found("run" if span_id is None else "hop or step")


@router.get("/projects/{project}/runs/{trace_id}")
async def run(request: Request, access: Access, trace_id: TraceId) -> RunDetail:
    _ids(trace_id)
    async with request.app.state.engine.connect() as conn:
        found = await run_detail(conn, access.project_id, trace_id)
    if found is None:
        raise _not_found("run")
    return found


@router.get("/projects/{project}/runs/{trace_id}/hops/{hop_id}")
async def hop(request: Request, access: Access, trace_id: TraceId, hop_id: SpanId) -> HopDetail:
    _ids(trace_id, hop_id)
    async with request.app.state.engine.connect() as conn:
        found = await hop_detail(conn, access.project_id, trace_id, hop_id)
    if found is None:
        raise _not_found("hop")
    return found


@router.get("/projects/{project}/runs/{trace_id}/steps/{step_id}")
async def step(request: Request, access: Access, trace_id: TraceId, step_id: SpanId) -> StepDetail:
    _ids(trace_id, step_id)
    async with request.app.state.engine.connect() as conn:
        found = await step_detail(conn, access.project_id, trace_id, step_id)
    if found is None:
        raise _not_found("step")
    return found


@router.get("/projects/{project}/permissions")
async def permissions(
    request: Request, response: Response, access: Access, window: Window = "30d"
) -> PermissionsReport:
    """Held, used and unused scopes per agent over the window (query-api §9)."""
    response.headers["Cache-Control"] = "private, no-cache"
    async with request.app.state.engine.connect() as conn:
        # One snapshot for the usage, agent and findings reads (an aggregation may commit in between).
        await conn.execution_options(isolation_level="REPEATABLE READ")
        return await permissions_report(conn, access.project_id, window, datetime.now(UTC))


@router.get("/projects/{project}/runs/{trace_id}/export")
async def export(request: Request, access: Access, trace_id: TraceId) -> JSONResponse:
    """The run, its hops and steps, with a SHA-256 over their canonical JSON (query-api §8)."""
    _ids(trace_id)
    async with request.app.state.engine.connect() as conn:
        await conn.execution_options(isolation_level="REPEATABLE READ")  # one snapshot of the run
        bundle = await export_run(conn, access.project_id, access.slug, trace_id, datetime.now(UTC))
    if bundle is None:
        raise _not_found("run")
    return JSONResponse(
        bundle,
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": f'attachment; filename="chainsight-{trace_id}.json"',
        },
    )
