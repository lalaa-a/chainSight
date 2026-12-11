"""Request dependencies shared by the dashboard API (`/api/v1`): session, CSRF, project access."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from ipaddress import ip_address, ip_network
from urllib.parse import urlsplit

from fastapi import Path, Request

from ..auth.sessions import COOKIE, User, project_for_user, resolve_session
from ..problems import Problem

UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}


def _origin(value: str) -> str | None:
    parts = urlsplit(value)
    return f"{parts.scheme}://{parts.netloc}" if parts.scheme and parts.netloc else None


def check_csrf(request: Request) -> None:
    """Unsafe methods need an allowed `Origin` (or `Referer` origin) (backend-design §14)."""
    if request.method not in UNSAFE:
        return
    # A present Origin is authoritative (even "null"); Referer is used only when Origin is absent.
    header = request.headers.get("origin")
    origin = _origin(header) if header is not None else _origin(request.headers.get("referer", ""))
    if origin is None or origin not in request.app.state.settings.allowed_origins:
        raise Problem(403, "The request did not come from an allowed origin.", slug="csrf",
                      title="Cross-site request refused")  # fmt: skip


def require_json(request: Request) -> None:
    """A cross-site HTML form cannot send `application/json`."""
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if content_type != "application/json":
        raise Problem(415, "Send the body as application/json.")


def _trusted(peer: str, proxies: list[str]) -> bool:
    """Whether the direct peer is one of the configured proxy addresses or inside one of their ranges."""
    try:
        address = ip_address(peer)
    except ValueError:  # no peer, or a test client's name
        return False
    return any(address in ip_network(entry, strict=False) for entry in proxies)


def client_ip(request: Request) -> str:
    """The client address; from `X-Forwarded-For` only when the direct peer is a trusted proxy (the BFF)."""
    peer = request.client.host if request.client else ""
    if _trusted(peer, request.app.state.settings.trusted_proxy_ips):
        forwarded = request.headers.get("x-forwarded-for", "").split(",")[-1].strip()
        try:
            return str(ip_address(forwarded))
        except ValueError:
            pass
    return peer


async def current_user(request: Request) -> User:
    token = request.cookies.get(COOKIE)
    if token:
        settings = request.app.state.settings
        async with request.app.state.engine.begin() as conn:
            user = await resolve_session(conn, token, datetime.now(UTC), settings.session_idle_ttl_s)
        if user is not None:
            return user
    raise Problem(401, "Sign in to continue.", slug="unauthenticated")


@dataclass(frozen=True, slots=True)
class ProjectAccess:
    project_id: uuid.UUID
    slug: str
    role: str
    user: User


async def project_access(request: Request, project: str = Path(max_length=40)) -> ProjectAccess:
    """The project named in the path, if the signed-in user is a member; else 404 so slugs do not leak."""
    user = await current_user(request)
    async with request.app.state.engine.connect() as conn:
        found = await project_for_user(conn, user.user_id, project)
    if found is None:
        raise Problem(404, "No such project.")
    return ProjectAccess(found[0], project, found[1], user)
