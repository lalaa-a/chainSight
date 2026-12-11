"""Project creation, API keys, settings and setup status (query-api §4, §10 to §12).

Changes need a session, a same-origin request (`check_csrf`) and, except creating a project,
the `owner` role. Reading needs any membership.
"""

import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from ...auth.keys import create_api_key
from ...auth.sessions import User, add_member
from ...db.projects import create_project
from ...findings import RULESET_VERSION
from ...jobs.recompute import after_settings_change
from ...problems import Problem
from ...query.models import AgentSeen, ApiKey, CreatedApiKey, ProjectSettings, ProjectSummary, SetupStatus, ToolSeen
from ...query.runs import iso
from ..deps import ProjectAccess, check_csrf, current_user, project_access, require_json
from ..query.routes import project_summaries

router = APIRouter(prefix="/api/v1", tags=["admin"])

Access = Annotated[ProjectAccess, Depends(project_access)]
Changes = [Depends(check_csrf), Depends(require_json)]
NAME = r"^[a-z0-9][a-z0-9._-]{0,62}$"
PRINTABLE = r"^[^\x00-\x1f\x7f]+$"  # PostgreSQL text cannot hold NUL; no control characters
SLUG = r"^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$"
_UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


def _owner(access: ProjectAccess) -> None:
    if access.role != "owner":
        raise Problem(403, "Only a project owner can change this.")


def _violated(exc: IntegrityError) -> str | None:
    """The unique constraint a write violated (asyncpg's error is the DBAPI error's cause)."""
    for err in (exc.orig, getattr(exc.orig, "__cause__", None)):
        if getattr(err, "sqlstate", None) == "23505" and getattr(err, "constraint_name", None):
            return err.constraint_name
    return None


# --- projects ---------------------------------------------------------------------------------


class NewProject(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80, pattern=PRINTABLE)]
    slug: Annotated[str, Field(pattern=SLUG)]


@router.post("/projects", status_code=201, dependencies=Changes)
async def new_project(
    body: NewProject, request: Request, user: Annotated[User, Depends(current_user)]
) -> ProjectSummary:
    """Create a project; the creator becomes its owner (query-api §4)."""
    try:
        async with request.app.state.engine.begin() as conn:
            project_id = await create_project(conn, body.slug, body.name, created_by=user.user_id)
            await add_member(conn, project_id, user.user_id, "owner")
    except IntegrityError as exc:
        if _violated(exc) == "projects_slug_key":
            raise Problem(409, f"The slug {body.slug!r} is taken.") from None
        raise
    [found] = await project_summaries(request, user, body.slug)
    return found


# --- API keys ---------------------------------------------------------------------------------

_KEY_COLUMNS = "key_id, role, bound_name, label, prefix, created_at, last_used_at, revoked_at"


_ONE_KEY = text(f"SELECT {_KEY_COLUMNS} FROM api_keys WHERE project_id = :p AND key_id = :k")


def _key(r) -> ApiKey:
    return ApiKey(key_id=str(r.key_id), role=r.role, bound_name=r.bound_name, label=r.label, prefix=r.prefix,
                  created_at=iso(r.created_at) or "", last_used_at=iso(r.last_used_at),
                  revoked_at=iso(r.revoked_at))  # fmt: skip


async def _keys(conn, project_id: uuid.UUID) -> list[ApiKey]:
    rows = await conn.execute(text(f"SELECT {_KEY_COLUMNS} FROM api_keys WHERE project_id = :p "
                                   "ORDER BY created_at DESC, key_id"), {"p": project_id})  # fmt: skip
    return [_key(r) for r in rows]


class NewKey(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["agent", "tool"]
    label: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80, pattern=PRINTABLE)]
    bound_name: Annotated[str, Field(pattern=NAME)] | None = None

    @model_validator(mode="after")
    def _bound(self) -> "NewKey":
        if (self.role == "tool") != (self.bound_name is not None):
            raise ValueError("a tool key needs bound_name; an agent key must not have one")
        return self


@router.get("/projects/{project}/keys")
async def keys(request: Request, access: Access) -> list[ApiKey]:
    async with request.app.state.engine.connect() as conn:
        return await _keys(conn, access.project_id)


@router.post("/projects/{project}/keys", status_code=201, dependencies=Changes)
async def new_key(body: NewKey, request: Request, response: Response, access: Access) -> CreatedApiKey:
    """The secret is in this response only; it is never stored or shown again."""
    _owner(access)
    response.headers["Cache-Control"] = "no-store"
    async with request.app.state.engine.begin() as conn:
        made = await create_api_key(conn, access.project_id, body.role, body.label, body.bound_name,
                                    created_by=access.user.user_id)  # fmt: skip
        row = (await conn.execute(text(f"SELECT {_KEY_COLUMNS} FROM api_keys WHERE key_id = :k"),
                                  {"k": made.key_id})).one()  # fmt: skip
    return CreatedApiKey(**_key(row).model_dump(), secret=made.key)


@router.post("/projects/{project}/keys/{key_id}/revoke", dependencies=[Depends(check_csrf)])
async def revoke_key(request: Request, access: Access, key_id: str) -> ApiKey:
    """Idempotent: a revoked key keeps its first `revoked_at`."""
    _owner(access)
    if not _UUID.fullmatch(key_id):
        raise Problem(404, "No such key.")
    async with request.app.state.engine.begin() as conn:
        p = {"p": access.project_id, "k": key_id}
        row = (
            await conn.execute(
                text(f"""
            UPDATE api_keys SET revoked_at = now()
            WHERE project_id = :p AND key_id = :k AND revoked_at IS NULL RETURNING {_KEY_COLUMNS}"""),
                p,
            )
        ).first()
        if row is None:  # already revoked (kept as it was), or not this project's key
            row = (await conn.execute(_ONE_KEY, p)).first()
    if row is None:
        raise Problem(404, "No such key.")
    # This process stops accepting the key now; other processes within the key-cache TTL.
    request.app.state.key_resolver.forget()
    return _key(row)


# --- settings ---------------------------------------------------------------------------------

Pattern = Annotated[str, Field(pattern=r"^[A-Za-z0-9._:*-]{1,64}$")]
Scope = Annotated[str, Field(pattern=r"^[\x21-\x7e]{1,128}$")]


class SettingsPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    retention_days: Annotated[int, Field(ge=1, le=365, strict=True)] | None = None
    settle_after_s: Annotated[int, Field(ge=2, le=300, strict=True)] | None = None
    sensitive_scope_patterns: Annotated[list[Pattern], Field(max_length=50)] | None = None
    identity_scopes: Annotated[list[Scope], Field(max_length=50)] | None = None

    @model_validator(mode="before")
    @classmethod
    def _no_nulls(cls, data: Any) -> Any:
        if isinstance(data, dict) and any(v is None for v in data.values()):
            raise ValueError("omit a field to leave it unchanged; null is not a value")
        return data


_SETTINGS = text("""
SELECT retention_days, settle_after_s, sensitive_scope_patterns, identity_scopes FROM projects WHERE project_id = :p
""")


async def _settings(conn, project_id: uuid.UUID) -> ProjectSettings:
    r = (await conn.execute(_SETTINGS, {"p": project_id})).one()
    return ProjectSettings(ruleset_version=RULESET_VERSION, retention_days=r.retention_days,
                           settle_after_s=r.settle_after_s, sensitive_scope_patterns=list(r.sensitive_scope_patterns),
                           identity_scopes=list(r.identity_scopes))  # fmt: skip


@router.get("/projects/{project}/settings")
async def get_settings(request: Request, access: Access) -> ProjectSettings:
    async with request.app.state.engine.connect() as conn:
        return await _settings(conn, access.project_id)


@router.patch("/projects/{project}/settings", dependencies=Changes)
async def patch_settings(body: SettingsPatch, request: Request, access: Access) -> ProjectSettings:
    """Change any subset of the editable fields; returns the whole object. Last write wins."""
    _owner(access)
    changes = {k: (sorted(set(v)) if isinstance(v, list) else v)
               for k, v in body.model_dump(exclude_none=True).items()}  # fmt: skip
    async with request.app.state.engine.begin() as conn:
        # Locked, so two PATCHes compare against each other's result rather than a stale read.
        await conn.execute(text("SELECT 1 FROM projects WHERE project_id = :p FOR UPDATE"), {"p": access.project_id})
        before = await _settings(conn, access.project_id)
        if changes:
            assignments = ", ".join(f"{k} = :{k}" for k in changes)  # keys come from the model, not the client
            await conn.execute(text(f"UPDATE projects SET {assignments} WHERE project_id = :p"),
                               {**changes, "p": access.project_id})  # fmt: skip
        after = await _settings(conn, access.project_id)

        def rules(x: ProjectSettings) -> tuple[set[str], set[str]]:
            return set(x.sensitive_scope_patterns), set(x.identity_scopes)

        if rules(after) != rules(before):
            await after_settings_change(conn, access.project_id, datetime.now(UTC))  # findings follow the rules
        return after


# --- setup ------------------------------------------------------------------------------------

_AGENTS_SEEN = text("""
SELECT a.name, a.last_seen, coalesce(e.n, 0) AS events_24h
FROM agents a
LEFT JOIN (SELECT emitter_name, CAST(sum(events_accepted) AS bigint) AS n FROM emitter_stats
           WHERE project_id = :p AND emitter_kind = 'agent' AND bucket > :since
           GROUP BY emitter_name) e ON e.emitter_name = a.name
WHERE a.project_id = :p
ORDER BY a.last_seen DESC, a.name
""")

_TOOLS_SEEN = text("""
SELECT t.name, t.last_seen, coalesce(array_agg(o.name ORDER BY o.name) FILTER (WHERE o.name IS NOT NULL), '{}') AS ops
FROM tools t LEFT JOIN tool_operations o ON o.project_id = t.project_id AND o.tool = t.name
WHERE t.project_id = :p
GROUP BY t.name, t.last_seen
ORDER BY t.last_seen DESC, t.name
""")

_COUNTS = text("""
SELECT (SELECT least(min(a.first_seen), (SELECT min(first_seen) FROM tools WHERE project_id = :p))
        FROM agents a WHERE a.project_id = :p) AS first_event_at,
       (SELECT count(*) FROM hops WHERE project_id = :p AND context = 'missing') AS context_missing,
       (SELECT count(*) FROM invocations WHERE project_id = :p AND trace_id IS NULL) AS unlinked
""")


@router.get("/projects/{project}/setup")
async def setup(request: Request, access: Access) -> SetupStatus:
    """What the Setup screen polls while waiting for the first events (query-api §10)."""
    [project] = await project_summaries(request, access.user, access.slug)
    p = {"p": access.project_id}
    async with request.app.state.engine.connect() as conn:
        key_list = await _keys(conn, access.project_id)
        agents = [
            AgentSeen(name=r.name, last_seen=iso(r.last_seen) or "", events_24h=r.events_24h)
            for r in await conn.execute(_AGENTS_SEEN, {**p, "since": datetime.now(UTC) - timedelta(hours=24)})
        ]
        tools = [ToolSeen(name=r.name, last_seen=iso(r.last_seen) or "", operations=list(r.ops))
                 for r in await conn.execute(_TOOLS_SEEN, p)]  # fmt: skip
        counts = (await conn.execute(_COUNTS, p)).one()
    return SetupStatus(project=project, keys=key_list, ingest_url=request.app.state.settings.public_ingest_url,
                       first_event_at=iso(counts.first_event_at), agents_seen=agents, tools_seen=tools,
                       context_missing_calls=counts.context_missing, unlinked_tool_reports=counts.unlinked)  # fmt: skip
