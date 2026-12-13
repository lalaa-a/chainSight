"""`POST /api/v1/auth/login`, `POST /api/v1/auth/logout`, `GET /api/v1/auth/me` (query-api §13)."""

import math
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from ...auth.passwords import verify_password
from ...auth.sessions import COOKIE, User, create_session, delete_session, find_login, memberships
from ...problems import Problem
from ..deps import check_csrf, client_ip, current_user, require_json

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


class LoginBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: Annotated[str, Field(min_length=3, max_length=254)]
    password: Annotated[str, Field(min_length=1, max_length=1024)]


class Membership(BaseModel):
    project: str
    role: Literal["owner", "member"]  # memberships.role CHECK constraint


class Me(BaseModel):
    user_id: str
    email: str
    display_name: str
    memberships: list[Membership]


async def _me(request: Request, user: User) -> Me:
    async with request.app.state.engine.connect() as conn:
        rows = await memberships(conn, user.user_id)
    return Me(user_id=str(user.user_id), email=user.email, display_name=user.display_name,
              memberships=[Membership(project=p, role=r) for p, r in rows])  # fmt: skip


@router.post("/login", dependencies=[Depends(check_csrf), Depends(require_json)])
async def login(body: LoginBody, request: Request, response: Response) -> Me:
    settings = request.app.state.settings
    throttle = request.app.state.login_throttle
    email = body.email.strip().lower()
    keys = [f"email:{email}", f"ip:{client_ip(request)}"]
    wait = throttle.reserve(keys)  # counted now; given back on success
    if wait is not None:
        raise Problem(429, "Too many failed sign-ins. Try again later.",
                      headers={"Retry-After": str(max(1, math.ceil(wait)))})  # fmt: skip
    async with request.app.state.engine.connect() as conn:
        found = await find_login(conn, email)
    # Same answer and the same hashing work for an unknown email and a wrong password.
    if not await verify_password(found[1] if found else None, body.password) or found is None:
        raise Problem(401, "The email or password is incorrect.", slug="invalid-credentials",
                      title="Sign-in failed")  # fmt: skip
    user = found[0]
    throttle.succeed(keys[0], keys[1])
    async with request.app.state.engine.begin() as conn:
        token = await create_session(conn, user.user_id, datetime.now(UTC), settings.session_absolute_ttl_s)
    response.set_cookie(COOKIE, token, max_age=settings.session_absolute_ttl_s, path="/", httponly=True,
                        secure=settings.cookie_secure, samesite="lax")  # fmt: skip
    return await _me(request, user)


@router.post("/logout", status_code=204, dependencies=[Depends(check_csrf)])
async def logout(request: Request) -> Response:
    token = request.cookies.get(COOKIE)
    if token:
        async with request.app.state.engine.begin() as conn:
            await delete_session(conn, token)
    response = Response(status_code=204)
    response.delete_cookie(COOKIE, path="/", httponly=True, secure=request.app.state.settings.cookie_secure,
                           samesite="lax")  # fmt: skip
    return response


@router.get("/me")
async def me(request: Request, user: Annotated[User, Depends(current_user)]) -> Me:
    response = await _me(request, user)
    return response
