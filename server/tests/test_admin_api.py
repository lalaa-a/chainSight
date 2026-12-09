"""Projects, API keys, settings and setup status (WS2-14)."""

import pytest
from sqlalchemy import text

from chainsight_server.auth.sessions import add_member, create_user

from .test_auth import ORIGIN, PASSWORD
from .test_projector import send
from .test_query import API, s1_denied


async def _sign_in_as_member(client, db, project_id) -> None:
    async with db.begin() as conn:
        user_id = await create_user(conn, "viewer@example.test", "Viewer", PASSWORD)
        await add_member(conn, project_id, user_id, "member")
    client.cookies.clear()
    response = await client.post("/api/v1/auth/login", json={"email": "viewer@example.test", "password": PASSWORD},
                                 headers=ORIGIN)  # fmt: skip
    assert response.status_code == 200


async def test_create_project_makes_the_creator_owner(client, db, signed_in) -> None:
    response = await client.post("/api/v1/projects", json={"name": " Billing agents ", "slug": "billing"},
                                 headers=ORIGIN)  # fmt: skip
    assert response.status_code == 201, response.text
    assert (response.json()["slug"], response.json()["name"], response.json()["runs_7d"]) == (
        "billing",
        "Billing agents",
        0,
    )
    me = (await client.get("/api/v1/auth/me")).json()
    assert {"project": "billing", "role": "owner"} in me["memberships"]
    taken = await client.post("/api/v1/projects", json={"name": "x", "slug": "billing"}, headers=ORIGIN)
    assert taken.status_code == 409
    assert (
        await client.post("/api/v1/projects", json={"name": "x", "slug": "Bad_Slug"}, headers=ORIGIN)
    ).status_code == 422
    assert (await client.post("/api/v1/projects", json={"name": "x", "slug": "okay"})).status_code == 403  # no Origin


async def test_key_lifecycle(client, db, signed_in) -> None:
    made = await client.post(f"{API}/keys", json={"role": "tool", "label": "orders-db demo", "bound_name": "orders-db"},
                             headers=ORIGIN)  # fmt: skip
    assert made.status_code == 201, made.text
    assert made.headers["cache-control"] == "no-store"
    key = made.json()
    assert key["secret"].startswith(key["prefix"]) and key["revoked_at"] is None
    listed = (await client.get(f"{API}/keys")).json()
    assert listed[0]["key_id"] == key["key_id"] and "secret" not in listed[0]
    # The new key works for ingest, and stops working once revoked.
    async with db.connect() as conn:
        assert await conn.scalar(text("SELECT count(*) FROM api_keys WHERE key_id = :k"), {"k": key["key_id"]}) == 1
    resolver = client._transport.app.state.key_resolver  # type: ignore[attr-defined]
    assert await resolver.resolve(key["secret"]) is not None
    revoked = await client.post(f"{API}/keys/{key['key_id']}/revoke", headers=ORIGIN)
    assert revoked.status_code == 200 and revoked.json()["revoked_at"] is not None
    assert await resolver.resolve(key["secret"]) is None
    again = await client.post(f"{API}/keys/{key['key_id']}/revoke", headers=ORIGIN)
    assert again.json()["revoked_at"] == revoked.json()["revoked_at"]  # idempotent


@pytest.mark.parametrize("body", [
    {"role": "tool", "label": "x"},  # a tool key needs bound_name
    {"role": "agent", "label": "x", "bound_name": "orders-db"},
    {"role": "agent", "label": ""},
    {"role": "agent", "label": "x" * 81},
    {"role": "tool", "label": "x", "bound_name": "Orders DB"},
    {"role": "admin", "label": "x"},
    {"role": "agent", "label": "x", "extra": 1},
])  # fmt: skip
async def test_bad_key_bodies_are_422(client, db, signed_in, body) -> None:
    assert (await client.post(f"{API}/keys", json=body, headers=ORIGIN)).status_code == 422


async def test_unknown_or_malformed_key_ids_are_404(client, db, signed_in) -> None:
    for key_id in ("00000000-0000-0000-0000-000000000000", "not-a-uuid"):
        assert (await client.post(f"{API}/keys/{key_id}/revoke", headers=ORIGIN)).status_code == 404


async def test_a_member_reads_but_cannot_change(client, db, signed_in) -> None:
    await _sign_in_as_member(client, db, signed_in.id)
    assert (await client.get(f"{API}/keys")).status_code == 200
    assert (await client.get(f"{API}/settings")).status_code == 200
    assert (await client.post(f"{API}/keys", json={"role": "agent", "label": "x"}, headers=ORIGIN)).status_code == 403
    assert (await client.patch(f"{API}/settings", json={"retention_days": 7}, headers=ORIGIN)).status_code == 403
    [key] = [k for k in (await client.get(f"{API}/keys")).json() if k["role"] == "agent"]
    assert (await client.post(f"{API}/keys/{key['key_id']}/revoke", headers=ORIGIN)).status_code == 403


async def test_settings_read_and_patch(client, db, signed_in) -> None:
    settings = (await client.get(f"{API}/settings")).json()
    assert settings == {"ruleset_version": "1.0.0", "retention_days": 14, "settle_after_s": 10,
                        "sensitive_scope_patterns": ["hr:*", "customers:*", "payments:*", "*:admin", "admin:*",
                                                     "*:delete"],
                        "identity_scopes": ["openid", "profile", "email", "offline_access"]}  # fmt: skip
    body = {"retention_days": 30, "identity_scopes": ["openid", "openid"]}
    patched = await client.patch(f"{API}/settings", json=body, headers=ORIGIN)
    assert patched.status_code == 200, patched.text
    assert (patched.json()["retention_days"], patched.json()["identity_scopes"]) == (30, ["openid"])
    assert patched.json()["settle_after_s"] == 10
    assert (await client.get(f"{API}/settings")).json() == patched.json()


@pytest.mark.parametrize("body", [
    {"retention_days": 0}, {"retention_days": 366}, {"retention_days": "30"}, {"settle_after_s": 1},
    {"sensitive_scope_patterns": ["bad pattern"]}, {"sensitive_scope_patterns": ["a"] * 51},
    {"ruleset_version": "2.0.0"}, {"identity_scopes": [""]},
])  # fmt: skip
async def test_bad_settings_are_422(client, db, signed_in, body) -> None:
    assert (await client.patch(f"{API}/settings", json=body, headers=ORIGIN)).status_code == 422


async def test_setup_status_before_and_after_events(client, db, signed_in) -> None:
    empty = (await client.get(f"{API}/setup")).json()
    assert (empty["first_event_at"], empty["agents_seen"], empty["tools_seen"]) == (None, [], [])
    assert empty["project"]["slug"] == "acme-support" and len(empty["keys"]) == 2
    assert empty["ingest_url"]
    await send(client, signed_in, s1_denied())
    status = (await client.get(f"{API}/setup")).json()
    assert status["first_event_at"] is not None
    agents = {a["name"]: a for a in status["agents_seen"]}
    assert {"support-agent", "billing-agent", "orders-agent"} <= set(agents)
    assert all(a["events_24h"] > 0 for a in agents.values())
    assert [t["name"] for t in status["tools_seen"]] == ["orders-db"]
    assert (status["context_missing_calls"], status["unlinked_tool_reports"]) == (0, 0)


async def test_admin_routes_are_404_for_other_projects(client, db, signed_in) -> None:
    from .test_ingest_api import make_project

    await make_project(db, "other-team")
    other = "/api/v1/projects/other-team"
    for method, path in (("get", "/keys"), ("get", "/settings"), ("get", "/setup")):
        assert (await getattr(client, method)(other + path)).status_code == 404
    assert (await client.patch(other + "/settings", json={"retention_days": 7}, headers=ORIGIN)).status_code == 404


async def test_changes_need_same_origin_and_json(client, db, signed_in) -> None:
    [key] = [k for k in (await client.get(f"{API}/keys")).json() if k["role"] == "agent"]
    assert (await client.post(f"{API}/keys", json={"role": "agent", "label": "x"})).status_code == 403
    assert (await client.post(f"{API}/keys/{key['key_id']}/revoke")).status_code == 403
    assert (await client.patch(f"{API}/settings", json={"retention_days": 7})).status_code == 403
    form = await client.patch(f"{API}/settings", content="retention_days=7",
                              headers={**ORIGIN, "content-type": "application/x-www-form-urlencoded"})  # fmt: skip
    assert form.status_code == 415


async def test_text_with_control_characters_and_nulls_are_422(client, db, signed_in) -> None:
    for body in ({"role": "agent", "label": "a\u0000b"}, {"role": "agent", "label": "a\nb"}):
        assert (await client.post(f"{API}/keys", json=body, headers=ORIGIN)).status_code == 422
    nul = await client.post("/api/v1/projects", json={"name": "x\u0000", "slug": "nul-name"}, headers=ORIGIN)
    assert nul.status_code == 422
    assert (await client.patch(f"{API}/settings", json={"retention_days": None}, headers=ORIGIN)).status_code == 422
    unchanged = await client.patch(f"{API}/settings", json={}, headers=ORIGIN)
    assert unchanged.status_code == 200 and unchanged.json()["retention_days"] == 14


async def test_a_key_of_another_project_cannot_be_revoked(client, db, signed_in) -> None:
    from .test_ingest_api import make_project

    await make_project(db, "other-team")
    async with db.connect() as conn:
        other = await conn.scalar(text("SELECT k.key_id FROM api_keys k JOIN projects p USING (project_id) "
                                       "WHERE p.slug = 'other-team' LIMIT 1"))  # fmt: skip
    assert (await client.post(f"{API}/keys/{other}/revoke", headers=ORIGIN)).status_code == 404
    assert (await client.post(f"{API}/keys/{other}%0A/revoke", headers=ORIGIN)).status_code == 404
    async with db.connect() as conn:
        assert await conn.scalar(text("SELECT revoked_at FROM api_keys WHERE key_id = :k"), {"k": other}) is None


async def test_a_member_can_read_setup(client, db, signed_in) -> None:
    await _sign_in_as_member(client, db, signed_in.id)
    assert (await client.get(f"{API}/setup")).status_code == 200
