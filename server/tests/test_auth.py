"""Dashboard sign-in (WS2-14): sessions, cookies, CSRF, throttling, project access."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Annotated

import pytest
from fastapi import Depends
from sqlalchemy import text

from chainsight_server.api.deps import ProjectAccess, project_access
from chainsight_server.auth.passwords import WeakPassword, verify_password
from chainsight_server.auth.sessions import COOKIE, LoginThrottle, add_member, create_user, resolve_session

from .test_ingest_api import make_project

ORIGIN = {"Origin": "http://dashboard.test"}
PASSWORD = "correct horse battery"


async def _user(db, email: str = "dev@example.test") -> object:
    async with db.begin() as conn:
        return await create_user(conn, email, "Dev", PASSWORD)


async def _login(client, email: str = "dev@example.test", password: str = PASSWORD, headers=None):
    return await client.post("/api/v1/auth/login", json={"email": email, "password": password},
                             headers=ORIGIN if headers is None else headers)  # fmt: skip


async def test_login_sets_a_session_cookie_and_me_works(client, db) -> None:
    user_id = await _user(db)
    project = await make_project(db)
    async with db.begin() as conn:
        await add_member(conn, project.id, user_id, "owner")
    response = await _login(client, email="  Dev@Example.TEST ")
    assert response.status_code == 200, response.text
    assert response.json()["memberships"] == [{"project": "acme-support", "role": "owner"}]
    cookie = response.headers["set-cookie"]
    assert cookie.startswith(f"{COOKIE}=") and "HttpOnly" in cookie and "Secure" in cookie and "SameSite=lax" in cookie
    me = await client.get("/api/v1/auth/me")
    assert me.status_code == 200 and me.json()["email"] == "dev@example.test"
    async with db.connect() as conn:  # only the token's hash is stored
        stored = await conn.scalar(text("SELECT session_id FROM sessions"))
    assert client.cookies[COOKIE].encode() not in stored and len(stored) == 32


async def test_wrong_password_and_unknown_email_look_the_same(client, db) -> None:
    await _user(db)
    wrong, unknown = await _login(client, password="not the password"), await _login(client, email="who@x.test")
    for response in (wrong, unknown):
        assert response.status_code == 401
        assert response.json()["type"] == "urn:chainsight:problem:invalid-credentials"
    assert wrong.json()["detail"] == unknown.json()["detail"]


async def test_me_without_a_session_is_401(client, db) -> None:
    response = await client.get("/api/v1/auth/me")
    assert response.status_code == 401 and response.json()["type"] == "urn:chainsight:problem:unauthenticated"
    client.cookies.set(COOKIE, "forged")
    assert (await client.get("/api/v1/auth/me")).status_code == 401


async def test_logout_ends_the_session(client, db) -> None:
    await _user(db)
    await _login(client)
    assert (await client.post("/api/v1/auth/logout", headers=ORIGIN)).status_code == 204
    assert (await client.get("/api/v1/auth/me")).status_code == 401
    async with db.connect() as conn:
        assert await conn.scalar(text("SELECT count(*) FROM sessions")) == 0


@pytest.mark.parametrize("headers", [{}, {"Origin": "http://evil.test"}, {"Origin": "null"},
                                     {"Referer": "http://evil.test/login"},
                                     {"Origin": "null", "Referer": "http://dashboard.test/login"},
                                     {"Origin": "", "Referer": "http://dashboard.test/login"}])  # fmt: skip
async def test_login_from_another_origin_is_refused(client, db, headers) -> None:
    await _user(db)
    response = await _login(client, headers=headers)
    assert response.status_code == 403 and response.json()["type"] == "urn:chainsight:problem:csrf"


async def test_referer_from_an_allowed_origin_is_accepted(client, db) -> None:
    await _user(db)
    assert (await _login(client, headers={"Referer": "http://dashboard.test/login"})).status_code == 200


async def test_login_body_must_be_json(client, db) -> None:
    await _user(db)
    response = await client.post("/api/v1/auth/login", content=f"email=dev@example.test&password={PASSWORD}",
                                 headers={**ORIGIN, "Content-Type": "application/x-www-form-urlencoded"})  # fmt: skip
    assert response.status_code == 415


async def test_five_failures_block_further_tries(client, db) -> None:
    await _user(db)
    for _ in range(5):
        assert (await _login(client, password="wrong password!")).status_code == 401
    blocked = await _login(client)  # even the right password
    assert blocked.status_code == 429 and int(blocked.headers["retry-after"]) > 0


def test_throttle_window_and_success_reset() -> None:
    throttle = LoginThrottle(limit=2, window_s=10)
    throttle.fail(["email:a", "ip:1"], now=0)
    throttle.fail(["email:a", "ip:1"], now=1)
    assert throttle.blocked(["email:a"], now=2) == pytest.approx(8)
    assert throttle.blocked(["email:a"], now=11) is None
    throttle.fail(["email:b", "ip:1"], now=12)
    throttle.fail(["email:b", "ip:1"], now=13)
    throttle.succeed("email:b")
    assert throttle.blocked(["email:b"], now=14) is None
    assert throttle.blocked(["ip:1"], now=14) is not None  # the IP's failures still count


async def test_sessions_expire_when_idle_or_too_old(db) -> None:
    user_id = await _user(db)
    t0 = datetime(2026, 12, 9, 12, tzinfo=UTC)
    from chainsight_server.auth.sessions import create_session

    async with db.begin() as conn:
        token = await create_session(conn, user_id, t0, absolute_ttl_s=3600)
        assert await resolve_session(conn, token, t0 + timedelta(minutes=50), idle_ttl_s=1800) is None  # idle
        token = await create_session(conn, user_id, t0, absolute_ttl_s=3600)
        for minutes in (20, 40, 59):  # kept alive by use
            assert await resolve_session(conn, token, t0 + timedelta(minutes=minutes), idle_ttl_s=1800)
        assert await resolve_session(conn, token, t0 + timedelta(minutes=61), idle_ttl_s=1800) is None  # absolute
        await conn.execute(text("UPDATE users SET disabled_at = now()"))
        token = await create_session(conn, user_id, t0, absolute_ttl_s=3600)
        assert await resolve_session(conn, token, t0, idle_ttl_s=1800) is None  # disabled user


async def test_short_passwords_are_refused(db) -> None:
    with pytest.raises(WeakPassword):
        async with db.begin() as conn:
            await create_user(conn, "x@example.test", "X", "short")


async def test_password_check() -> None:
    from chainsight_server.auth.passwords import hash_password

    stored = hash_password(PASSWORD)
    assert await verify_password(stored, PASSWORD)
    assert not await verify_password(stored, PASSWORD + "!")
    assert not await verify_password(None, PASSWORD)
    assert not await verify_password("not-a-hash", PASSWORD)


async def test_non_members_get_404_for_a_project(client, db) -> None:
    @client._transport.app.get("/api/v1/projects/{project}/whoami")  # type: ignore[attr-defined]
    async def whoami(access: Annotated[ProjectAccess, Depends(project_access)]) -> dict:
        return {"role": access.role}

    member, stranger = await _user(db), await _user(db, "other@example.test")
    project = await make_project(db)
    async with db.begin() as conn:
        await add_member(conn, project.id, member)
    await _login(client, email="other@example.test")
    assert (await client.get("/api/v1/projects/acme-support/whoami")).status_code == 404
    assert (await client.get("/api/v1/projects/no-such/whoami")).status_code == 404
    await _login(client)
    assert (await client.get("/api/v1/projects/acme-support/whoami")).json() == {"role": "member"}
    assert stranger


async def test_bootstrap_admin_only_on_an_empty_database(db, settings) -> None:
    from chainsight_server.admin import bootstrap_admin

    configured = settings.model_copy(update={"bootstrap_admin_email": "Admin@Example.TEST",
                                             "bootstrap_admin_password": PASSWORD})  # fmt: skip
    async with db.begin() as conn:
        assert await bootstrap_admin(conn, configured)
    async with db.begin() as conn:
        assert not await bootstrap_admin(conn, configured)
        assert await conn.scalar(text("SELECT email FROM users")) == "admin@example.test"
    async with db.begin() as conn:
        assert not await bootstrap_admin(conn, settings)  # not configured


async def test_admin_commands(db, settings, monkeypatch) -> None:
    from chainsight_server import admin

    monkeypatch.setattr(admin, "_password", lambda: PASSWORD)
    monkeypatch.setattr(admin, "create_engine", lambda _settings: db)
    monkeypatch.setattr(type(db), "dispose", lambda self: asyncio.sleep(0))
    parse = admin.parser().parse_args
    assert "Created user" in await admin.run(parse(["create-user", "--email", "ops@example.test", "--name", "Ops"]),
                                             settings)  # fmt: skip
    await admin.run(parse(["create-project", "--slug", "demo-shop", "--name", "Demo", "--owner", "ops@example.test"]),
                    settings)  # fmt: skip
    out = await admin.run(parse(["create-key", "--project", "demo-shop", "--role", "tool", "--name", "db",
                                 "--tool", "orders-db"]), settings)  # fmt: skip
    assert "Copy it now" in out
    async with db.connect() as conn:
        assert await conn.scalar(text("SELECT role FROM memberships")) == "owner"
        assert await conn.scalar(text("SELECT bound_name FROM api_keys")) == "orders-db"


async def test_a_parallel_burst_gets_no_more_than_five_guesses(client, db) -> None:
    await _user(db)
    responses = await asyncio.gather(*(_login(client, password=f"wrong password {i}") for i in range(20)))
    codes = sorted(r.status_code for r in responses)
    assert codes.count(401) == 5 and codes.count(429) == 15


def test_a_successful_sign_in_gives_back_the_ip_attempt() -> None:
    throttle = LoginThrottle(limit=2, window_s=10)
    for i in range(5):  # five good sign-ins from one IP (the BFF) never block it
        assert throttle.reserve([f"email:u{i}", "ip:bff"], now=i) is None
        throttle.succeed(f"email:u{i}", "ip:bff")
    assert throttle.blocked(["ip:bff"], now=6) is None


async def test_expired_sessions_are_purged(db) -> None:
    from chainsight_server.auth.sessions import create_session, purge_expired_sessions

    user_id = await _user(db)
    t0 = datetime(2026, 12, 9, 12, tzinfo=UTC)
    async with db.begin() as conn:
        await create_session(conn, user_id, t0, absolute_ttl_s=3600)
        await create_session(conn, user_id, t0 + timedelta(hours=2), absolute_ttl_s=3600)
        await purge_expired_sessions(conn, t0 + timedelta(hours=2), idle_ttl_s=1800)
        assert await conn.scalar(text("SELECT count(*) FROM sessions")) == 1
