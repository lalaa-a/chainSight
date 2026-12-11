"""Projector (WS2-05): rows built from events, independent of order, batching and duplicates."""

import random
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from chainsight_server.ingest.schemas import MODELS
from chainsight_server.projections.model import RunRows, apply_event, derive_run

from . import events as ev
from .test_ingest_api import Project, count, make_project, post

STEP = ev.STEP_REFUND
INV2 = "3b2c4d5e6f708192"


def _cred(fp: str, kind: str, scopes: tuple[str, ...], aud: list[str]) -> dict[str, Any]:
    return {**ev.credential(fp, kind, scopes), "aud": aud}


def _at(event: dict[str, Any], offset_s: float) -> dict[str, Any]:
    event["occurred_at"] = ev.ts(offset_s)
    return event


def scenario() -> list[dict[str, Any]]:
    """A full refund run: support -> billing -> orders -> orders-db, denied once, then succeeds on retry."""
    run = _at(ev.run_started(), 0)
    run["data"]["inbound_credential"] = _cred(
        "fp_a91c3e5d7f2b4c6e8d01", "own", ("openid", "orders:read", "orders:write"), ["support-agent"]
    )
    hop1_sent = _at(ev.clone(ev.hop_sent()), 1)
    hop1_sent["data"]["credential"] = _cred(
        "fp_c0de1234abcd5678ef90", "exchanged", ("orders:read", "orders:write"), ["billing-agent"]
    )
    hop1_received = _at(ev.hop_received(), 2)
    hop1_received.update(
        span_id=ev.HOP1,
        parent_span_id=ev.ROOT_SPAN,
        emitter={**hop1_received["emitter"], "name": "billing-agent", "instance_id": "billing-agent-1"},
    )
    hop1_received["data"].update(
        from_agent="support-agent",
        chain=["support-agent", "billing-agent"],
        inbound_credential=hop1_sent["data"]["credential"],
    )
    hop2_sent = _at(ev.hop_sent(), 3)
    hop2_sent.update(
        span_id=ev.HOP2,
        parent_span_id=ev.HOP1,
        seq=2,
        emitter={**hop2_sent["emitter"], "name": "billing-agent", "instance_id": "billing-agent-1"},
    )
    hop2_sent["data"].update(
        to_agent="orders-agent",
        chain=["support-agent", "billing-agent", "orders-agent"],
        held_scopes=["orders:read", "orders:write"],
        requested_scopes=["orders:read", "orders:write"],
        delegated_scopes=["openid", "orders:read"],
        credential=_cred("fp_3f9a1c07b2e4d5a6c8e1", "exchanged", ("openid", "orders:read"), ["orders-agent"]),
    )
    exchanged = _at(ev.credential_exchanged(), 3)
    exchanged["seq"] = 3
    hop2_received = _at(ev.hop_received(), 4)
    hop2_received["data"]["inbound_credential"] = hop2_sent["data"]["credential"]
    started1 = _at(ev.step_started(), 5)
    started1["seq"] = 2
    finished1 = _at(ev.step_finished(), 6)
    finished1["seq"] = 3
    report1 = _at(ev.tool_report(), 5.5)
    report1["seq"] = 1
    started2 = _at(ev.step_started(), 7)
    started2["data"]["attempt"] = 2
    finished2 = _at(ev.step_finished(), 8)
    finished2["data"].update(attempt=2, http_status=200)
    report2 = _at(ev.tool_report(), 7.5)
    report2["span_id"] = INV2
    report2["data"].update(
        invocation_id=INV2,
        attempt=2,
        outcome="succeeded",
        received_at=ev.ts(7.4),
        decision={"result": "allowed", "reason_code": None, "required_scopes": ["orders:read"], "missing_scopes": []},
        effect={
            "kind": "updated",
            "resource_ref": "orders/42",
            "version_before": 7,
            "version_after": 8,
            "digest_after": None,
        },
    )
    step_claim = _at(ev.claim_reported(), 9)
    step_claim["seq"] = 7
    hop_claim = _at(ev.claim_reported(), 9.5)
    hop_claim.update(span_id=ev.HOP2, parent_span_id=ev.HOP1, seq=8)
    hop_claim["data"].update(subject={"type": "hop", "id": ev.HOP2}, claimed_effects=[])
    run_claim = _at(ev.claim_reported(), 10)
    run_claim.update(
        span_id=ev.ROOT_SPAN,
        parent_span_id=None,
        seq=3,
        emitter={**run_claim["emitter"], "name": "support-agent", "instance_id": "support-agent-1"},
    )
    run_claim["data"].update(subject={"type": "run", "id": ev.TRACE}, claimed_effects=[])
    return [run, hop1_sent, hop1_received, hop2_sent, exchanged, hop2_received, started1, report1, finished1,
            started2, report2, finished2, step_claim, hop_claim, run_claim]  # fmt: skip


async def send(client: httpx.AsyncClient, project: Project, events: list[dict[str, Any]]) -> None:
    """Post a batch, split by key role (tool reports need the tool's key)."""
    for key, part in ((project.agent_key, [e for e in events if e["type"] != "tool.report"]),
                      (project.tool_key, [e for e in events if e["type"] == "tool.report"])):  # fmt: skip
        if part:
            response = await post(client, key, part)
            assert response.status_code == 202, response.text
            assert response.json()["rejected"] == [], response.text


# Columns that legitimately differ between two projections of the same events.
_VOLATILE = {"project_id", "last_ingest_at", "ingested_at"}


async def snapshot(db: AsyncEngine, project_id: uuid.UUID) -> dict[str, list[dict[str, Any]]]:
    tables = {"runs": "trace_id", "hops": "hop_id", "steps": "step_id", "claims": "event_id",
              "invocations": "invocation_id", "evidence": "invocation_id"}  # fmt: skip
    out = {}
    async with db.connect() as conn:
        for table, order in tables.items():
            rows = (await conn.execute(text(f"SELECT * FROM {table} WHERE project_id = :p ORDER BY {order}"),
                                       {"p": project_id})).mappings()  # fmt: skip
            out[table] = [{k: v for k, v in r.items() if k not in _VOLATILE} for r in rows]
    return out


async def test_scenario_rows(client, db) -> None:
    project = await make_project(db)
    await send(client, project, scenario())
    rows = await snapshot(db, project.id)

    [run] = rows["runs"]
    assert run["has_run_started"] and run["root_agent"] == "support-agent"
    assert run["label"] == "Refund order 42" and run["state"] == "open" and run["status"] == "running"
    assert run["chain"] == ["support-agent", "billing-agent", "orders-agent"]
    assert run["agents"] == ["billing-agent", "orders-agent", "support-agent"]
    assert run["tools"] == ["orders-db"]
    assert (run["steps_total"], run["steps_verified"]) == (1, 1)
    assert run["root_claim"] == "completed"
    assert run["started_at"] < run["ended_at"]

    hop1, hop2 = sorted(rows["hops"], key=lambda h: h["sent_at"])
    assert (hop1["from_agent"], hop1["to_agent"], hop1["parent_span_id"]) == (
        "support-agent",
        "billing-agent",
        ev.ROOT_SPAN,
    )
    assert hop1["outbound_credential"]["kind"] == "exchanged"
    assert hop1["removed_scopes"] == ["customers:read", "openid"] and hop1["added_scopes"] == []
    assert hop1["authority_changed"]
    assert hop2["exchange"]["result_fp"] == "fp_3f9a1c07b2e4d5a6c8e1"
    assert hop2["removed_scopes"] == ["orders:write"] and hop2["added_scopes"] == ["openid"]
    assert hop2["a2a_context_id"] == "ctx-77ab" and hop2["claim"] == "completed"

    [step] = rows["steps"]
    assert (step["hop_id"], step["agent"], step["tool"], step["operation"]) == (
        ev.HOP2,
        "orders-agent",
        "orders-db",
        "orders.refund",
    )
    assert step["agent_seen"] and step["attempts"] == 2 and len(step["agent_attempts"]) == 2
    assert [a["http_status"] for a in step["agent_attempts"]] == [403, 200]
    assert (step["outcome"], step["effect"], step["verdict"]) == ("succeeded", "updated", "verified")
    assert step["required_scopes"] == ["orders:read"]  # the latest invocation's own report
    assert step["claim"] == "completed"

    assert len(rows["claims"]) == 3
    assert {i["invocation_id"] for i in rows["invocations"]} == {ev.INVOCATION, INV2}
    assert {e["effect_kind"] for e in rows["evidence"]} == {"none", "updated"}
    assert await count(db, "SELECT count(*) FROM agents WHERE project_id = :p", p=project.id) == 3
    assert await count(db, "SELECT count(*) FROM tools WHERE project_id = :p", p=project.id) == 1


async def test_order_batching_and_duplicates_do_not_matter(client, db) -> None:
    events = scenario()
    baseline = await make_project(db, "baseline")
    await send(client, baseline, events)
    expected = await snapshot(db, baseline.id)

    rng = random.Random(20261209)
    for trial in range(12):
        project = await make_project(db, f"trial-{trial}")
        shuffled = events + rng.sample(events, k=5)  # some events twice
        rng.shuffle(shuffled)
        while shuffled:
            size = rng.randint(1, 4)
            batch, shuffled = shuffled[:size], shuffled[size:]
            await send(client, project, batch)
        assert await snapshot(db, project.id) == expected, f"trial {trial}"


async def test_settled_run_reopens_on_a_late_event(client, db) -> None:
    project = await make_project(db)
    events = scenario()
    await send(client, project, events[:-1])
    async with db.begin() as conn:
        await conn.execute(text("UPDATE runs SET state = 'settled', settled_at = now(), status = 'verified' "
                                "WHERE project_id = :p"), {"p": project.id})  # fmt: skip
    await send(client, project, events[-1:])
    [run] = (await snapshot(db, project.id))["runs"]
    assert (run["state"], run["status"], run["settled_at"]) == ("open", "running", None)


async def test_unlinked_tool_report_is_stored_without_a_run(client, db) -> None:
    project = await make_project(db)
    await send(client, project, [ev.unlinked_tool_report()])
    rows = await snapshot(db, project.id)
    assert rows["runs"] == [] and rows["steps"] == []
    [inv] = rows["invocations"]
    assert inv["trace_id"] is None and inv["context"] == "missing"
    assert len(rows["evidence"]) == 1
    assert await count(db, "SELECT count(*) FROM tools WHERE project_id = :p", p=project.id) == 1


async def test_manifest_scopes_fill_a_step_without_a_tool_report(client, db) -> None:
    project = await make_project(db)
    manifest = {"tool": "orders-db", "version": "1",
                "operations": [{"name": "orders.refund", "required_scopes": ["orders:write"], "effect": "updated",
                                "idempotent": False}]}  # fmt: skip
    response = await client.put("/v1/tools/orders-db/manifest", json=manifest,
                                headers={"Authorization": f"Bearer {project.tool_key}"})  # fmt: skip
    assert response.status_code in (200, 201), response.text
    await send(client, project, [ev.step_started()])
    [step] = (await snapshot(db, project.id))["steps"]
    assert step["required_scopes"] == ["orders:write"]
    assert (step["outcome"], step["verdict"]) == ("unknown", "indeterminate")


# --- pure model ------------------------------------------------------------------------------


def _fold(raw: list[dict[str, Any]]) -> RunRows:
    rows = RunRows(ev.TRACE)
    now = datetime.now(UTC)
    for event in raw:
        apply_event(rows, MODELS[event["type"]].model_validate(event), now)
    derive_run(rows)
    return rows


def _forwarding_case(aud: list[str]) -> RunRows:
    """billing-agent passes on the very token it received from support-agent."""
    events = scenario()
    hop1_received, hop2_sent = events[2], events[3]
    token = {**hop1_received["data"]["inbound_credential"], "aud": aud}
    hop1_received["data"]["inbound_credential"] = token
    hop2_sent["data"]["credential"] = {**token, "kind": "exchanged"}
    return _fold(events)


def test_same_token_outside_its_audience_is_forwarded() -> None:
    rows = _forwarding_case(["billing-agent"])
    assert rows.hops[ev.HOP2]["outbound_credential"]["kind"] == "forwarded"
    assert rows.hops[ev.HOP2]["outbound_credential"]["reported_kind"] == "exchanged"
    assert rows.hops[ev.HOP2]["authority_changed"]


def test_same_token_within_its_audience_keeps_the_reported_kind() -> None:
    rows = _forwarding_case(["billing-agent", "orders-agent"])
    assert rows.hops[ev.HOP2]["outbound_credential"]["kind"] == "exchanged"


def test_claim_latest_by_seq_within_an_instance() -> None:
    events = scenario()
    later = ev.clone(events[12], event_id=ev.uuid7(), seq=99, occurred_at=ev.ts(-60))  # older clock, higher seq
    later["data"]["status"] = "failed"
    rows = _fold([*events, later])
    assert rows.steps[STEP]["claim"] == "failed"


def test_tool_report_before_step_started() -> None:
    events = scenario()
    rows = _fold([events[7]])
    step = rows.steps[STEP]
    assert (step["agent_seen"], step["hop_id"], step["agent"], step["tool"]) == (
        False,
        None,
        "orders-agent",
        "orders-db",
    )
    rows = _fold([events[7], events[6]])
    assert rows.steps[STEP]["hop_id"] == ev.HOP2 and rows.steps[STEP]["agent_seen"]


def _orphan_received(span: str, agent: str, offset_s: float) -> dict[str, Any]:
    e = _at(ev.hop_received(), offset_s)
    e.update(span_id=span, parent_span_id=None,
             emitter={**e["emitter"], "name": agent, "instance_id": f"{agent}-1"})  # fmt: skip
    e["data"].update(context="missing", from_agent=None, chain=[agent])
    return e


def test_orphan_root_agent_is_the_earliest_callee_whatever_the_order() -> None:
    first, second = _orphan_received(ev.HOP1, "billing-agent", 0), _orphan_received(ev.HOP2, "orders-agent", 1)
    for order in ([first, second], [second, first]):
        rows = _fold(order)
        assert rows.run is not None and rows.run["orphan"]
        assert rows.run["root_agent"] == "billing-agent"
        assert rows.hops[ev.HOP1]["from_agent"] == "unknown"


def test_claimed_resource_is_compared_with_the_changing_invocation() -> None:
    """Attempt 2 is an idempotent replay (no effect); the update itself touched orders/43, not the claimed 42."""
    events = scenario()
    report1, report2 = events[7], events[10]
    report1["data"].update(outcome="succeeded", decision={**report2["data"]["decision"]},
                           effect={**report2["data"]["effect"], "resource_ref": "orders/43"})  # fmt: skip
    report2["data"]["effect"] = {"kind": "none", "resource_ref": None, "version_before": None,
                                 "version_after": None, "digest_after": None}  # fmt: skip
    step = _fold(events).steps[STEP]
    assert (step["effect"], step["verdict"]) == ("updated", "contradicted")


async def test_invocation_reported_under_a_second_trace_keeps_the_first(client, db) -> None:
    project = await make_project(db)
    report = ev.tool_report()
    await send(client, project, [report])
    other = ev.clone(report, event_id=ev.uuid7(), trace_id="5" * 32)
    await send(client, project, [other])
    rows = await snapshot(db, project.id)
    [inv] = rows["invocations"]
    assert inv["trace_id"] == ev.TRACE
    hidden = [s for s in rows["steps"] if s["trace_id"] == "5" * 32]
    assert [s["tool"] for s in hidden] == [None]
    second_run = next(r for r in rows["runs"] if r["trace_id"] == "5" * 32)
    assert second_run["steps_total"] == 0


async def test_same_trace_in_two_projects_stays_apart(client, db) -> None:
    a, b = await make_project(db, "project-a"), await make_project(db, "project-b")
    events = scenario()
    await send(client, a, events)
    await send(client, b, events[:1])
    assert len((await snapshot(db, a.id))["hops"]) == 2
    assert (await snapshot(db, b.id))["hops"] == []
