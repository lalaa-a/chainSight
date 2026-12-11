"""Dashboard read API (WS2-12): runs list, run, hop and step detail, projects."""

import random
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import text

from chainsight_server.jobs.runner import Runner

from . import events as ev
from .test_ingest_api import make_project
from .test_projector import scenario, send

API = "/api/v1/projects/acme-support"


async def settle(db, settings, project_id) -> None:
    async with db.connect() as conn:
        last = await conn.scalar(text("SELECT max(last_ingest_at) FROM runs WHERE project_id = :p"), {"p": project_id})
    runner = Runner(db, settings, "w1", clock=lambda: last + timedelta(seconds=10), rng=random.Random(1))
    while await runner.run_once():
        pass


def s1_denied() -> list[dict[str, Any]]:
    return [e for i, e in enumerate(scenario()) if i not in (9, 10, 11)]


def with_trace(events: list[dict[str, Any]], trace_id: str, label: str | None = None) -> list[dict[str, Any]]:
    out = []
    for e in events:
        e = ev.clone(e, event_id=ev.uuid7(), trace_id=trace_id)
        if e["type"] == "claim.reported" and e["data"]["subject"]["type"] == "run":
            e["data"]["subject"]["id"] = trace_id
        if e["type"] == "run.started" and label:
            e["data"]["label"] = label
        out.append(e)
    return out


async def test_routes_need_a_session(client, db) -> None:
    await make_project(db)
    for path in ("/api/v1/projects", API, f"{API}/runs", f"{API}/runs/{ev.TRACE}"):
        response = await client.get(path)
        assert response.status_code == 401, path


async def test_run_detail_for_s1(client, db, settings, signed_in) -> None:
    await send(client, signed_in, s1_denied())
    await settle(db, settings, signed_in.id)
    response = await client.get(f"{API}/runs/{ev.TRACE}")
    assert response.status_code == 200, response.text
    body = response.json()
    run = body["run"]
    assert (run["status"], run["settled"], run["ruleset_version"]) == ("failed", True, "1.0.0")
    assert run["findings"] == {"high": 2, "medium": 0, "low": 0}
    assert run["top_finding"]["code"] == "authority_lost"
    assert run["flagged_hop"] == {"from_agent": "billing-agent", "to_agent": "orders-agent", "reason": "authority_lost"}
    assert run["duration_ms"] is not None and run["ended_at"] is not None
    assert body["summary"].startswith("orders:write was removed at billing-agent → orders-agent")
    assert [h["hop_id"] for h in body["hops"]] == [ev.HOP1, ev.HOP2]  # causal order
    hop2 = body["hops"][1]
    assert hop2["claim_verdict"] == "contradicted" and hop2["finding_ids"] == [body["findings"][0]["finding_id"]]
    assert "reported_kind" not in hop2["credential"]
    [step] = body["steps"]
    assert (step["verdict"], step["outcome"], step["version_before"], step["version_after"]) == (
        "contradicted",
        "denied",
        7,
        7,
    )
    assert [f["code"] for f in body["findings"]] == ["authority_lost", "claim_contradicted"]
    assert body["findings"][0]["scopes"] == ["orders:write"]
    assert body["findings"][0]["agents"] == ["billing-agent", "orders-agent"]
    assert [n["id"] for n in body["nodes"]] == ["principal", "support-agent", "billing-agent", "orders-agent",
                                                "orders-db"]  # fmt: skip
    support = next(n for n in body["nodes"] if n["id"] == "support-agent")
    assert support["claim"] == "completed" and support["claim_verdict"] == "contradicted"  # a relayed false claim
    assert {c["subject"] for c in body["claims"]} == {"run", "hop"}


async def test_hop_and_step_detail(client, db, settings, signed_in) -> None:
    await send(client, signed_in, scenario())
    await settle(db, settings, signed_in.id)
    hop = (await client.get(f"{API}/runs/{ev.TRACE}/hops/{ev.HOP2}")).json()
    assert hop["exchange"]["granted_scopes"] == ["openid", "orders:read"]
    assert hop["a2a"] == {"task_id": "task-91c2", "context_id": "ctx-77ab", "message_id": "msg-5e1f"}
    assert hop["downstream"] == [{"step_id": ev.STEP_REFUND, "tool": "orders-db", "operation": "orders.refund",
                                  "required_scopes": ["orders:read"], "decision": "allowed",
                                  "missing_scopes": []}]  # fmt: skip
    assert hop["inbound_credential"]["fp"] == "fp_3f9a1c07b2e4d5a6c8e1"
    step = (await client.get(f"{API}/runs/{ev.TRACE}/steps/{ev.STEP_REFUND}")).json()
    assert [i["attempt"] for i in step["invocations"]] == [1, 2]
    assert [a["attempt"] for a in step["agent_attempts"]] == [1, 2]
    assert step["explanation"] == "Claimed done, verified done, record changed (v7 → v8)."
    assert [c["subject"] for c in step["claims"]] == ["step"]


async def test_unknown_ids_are_404(client, db, signed_in) -> None:
    await send(client, signed_in, s1_denied())
    for path in (f"{API}/runs/{'f' * 32}", f"{API}/runs/{ev.TRACE}/hops/{'0' * 16}",
                 f"{API}/runs/{ev.TRACE}/steps/{'0' * 16}", f"{API}/runs/not-a-trace",
                 "/api/v1/projects/other-project/runs"):  # fmt: skip
        assert (await client.get(path)).status_code == 404, path


async def test_open_run_detail_is_provisional(client, db, signed_in) -> None:
    await send(client, signed_in, s1_denied())
    body = (await client.get(f"{API}/runs/{ev.TRACE}")).json()
    assert (body["run"]["status"], body["run"]["settled"], body["run"]["ended_at"]) == ("running", False, None)
    assert body["summary"] == "Run in progress." and body["findings"] == []
    assert body["steps"][0]["verdict"] == "contradicted"  # provisional


async def test_runs_list_order_counts_filters_and_paging(client, db, settings, signed_in) -> None:
    traces = {"failed": "1" * 32, "verified": "2" * 32, "running": "3" * 32}
    await send(client, signed_in, with_trace(s1_denied(), traces["failed"], "Refund order 42"))
    await send(client, signed_in, with_trace(scenario(), traces["verified"], "Refund order 57"))
    await settle(db, settings, signed_in.id)
    await send(client, signed_in, with_trace(scenario()[:3], traces["running"]))

    page = (await client.get(f"{API}/runs")).json()
    assert [r["status"] for r in page["items"]] == ["failed", "running", "verified"]  # attention order
    assert page["counts"] == {"running": 1, "failed": 1, "unverified": 0, "flagged": 0, "verified": 1}
    assert page["next_cursor"] is None

    only_failed = (await client.get(f"{API}/runs", params={"status": "failed"})).json()
    assert [r["trace_id"] for r in only_failed["items"]] == [traces["failed"]]
    assert only_failed["counts"]["verified"] == 1  # counts ignore the status filter
    by_finding = (await client.get(f"{API}/runs", params={"finding": "authority_lost"})).json()
    assert [r["trace_id"] for r in by_finding["items"]] == [traces["failed"]]
    by_secondary = (await client.get(f"{API}/runs", params={"finding": "claim_contradicted"})).json()
    [matched] = by_secondary["items"]
    assert matched["trace_id"] == traces["failed"]
    assert matched["top_finding"]["code"] == "authority_lost"
    assert {f["code"] for f in matched["finding_items"]} == {"authority_lost", "claim_contradicted"}
    by_label = (await client.get(f"{API}/runs", params={"q": "ORDER 57"})).json()
    assert [r["trace_id"] for r in by_label["items"]] == [traces["verified"]]
    by_prefix = (await client.get(f"{API}/runs", params={"q": "3333"})).json()
    assert [r["trace_id"] for r in by_prefix["items"]] == [traces["running"]]
    assert (await client.get(f"{API}/runs", params={"q": "100%"})).json()["items"] == []
    by_agent = (await client.get(f"{API}/runs", params={"agent": "orders-agent"})).json()
    assert {r["trace_id"] for r in by_agent["items"]} == {traces["failed"], traces["verified"]}

    for sort in ("attention", "newest"):
        seen, cursor = [], None
        while True:
            params = {"sort": sort, "limit": 1, **({"cursor": cursor} if cursor else {})}
            got = (await client.get(f"{API}/runs", params=params)).json()
            seen += [r["trace_id"] for r in got["items"]]
            cursor = got["next_cursor"]
            if cursor is None:
                break
        full = (await client.get(f"{API}/runs", params={"sort": sort})).json()
        assert seen == [r["trace_id"] for r in full["items"]] and len(seen) == 3


async def test_bad_query_parameters_are_422(client, db, signed_in) -> None:
    first = (await client.get(f"{API}/runs", params={"limit": 1})).json()
    for params in ({"limit": 0}, {"limit": 201}, {"status": "bogus"}, {"sort": "random"}, {"cursor": "!!"},
                   {"finding": "nope"}):  # fmt: skip
        response = await client.get(f"{API}/runs", params=params)
        assert response.status_code == 422, params
    assert first["next_cursor"] is None


async def test_cursor_from_another_sort_is_422(client, db, settings, signed_in) -> None:
    for t in ("4" * 32, "5" * 32):
        await send(client, signed_in, with_trace(scenario()[:2], t))
    cursor = (await client.get(f"{API}/runs", params={"limit": 1, "sort": "newest"})).json()["next_cursor"]
    response = await client.get(f"{API}/runs", params={"cursor": cursor, "sort": "attention"})
    assert response.status_code == 422


async def test_projects(client, db, settings, signed_in) -> None:
    await send(client, signed_in, s1_denied())
    [summary] = (await client.get("/api/v1/projects")).json()
    assert (summary["slug"], summary["runs_7d"]) == ("acme-support", 1)
    assert summary["status_counts"] == {"running": 1, "failed": 0, "unverified": 0, "flagged": 0, "verified": 0}
    assert (await client.get(API)).json() == summary


def test_causal_order_never_puts_a_child_before_its_parent() -> None:
    from chainsight_server.query.order import causal_order

    root = "0000000000000001"
    nodes = [("aaaaaaaaaaaaaaaa", "ffffffffffffffff", 2, "hop"),  # parent never arrived
             ("bbbbbbbbbbbbbbbb", "aaaaaaaaaaaaaaaa", 3, "hop"),
             ("cccccccccccccccc", root, 5, "hop"), ("dddddddddddddddd", root, 1, "hop"),
             ("eeeeeeeeeeeeeeee", "dddddddddddddddd", 4, "step")]  # fmt: skip
    assert [i[0] for _, i in causal_order(nodes, root)] == ["d", "e", "c", "a", "b"]


async def test_paging_keeps_runs_that_differ_below_a_millisecond(client, db, signed_in) -> None:
    for trace, micros in (("6" * 32, "123456"), ("7" * 32, "123100"), ("8" * 32, "123100")):
        [run_started] = with_trace([ev.run_started()], trace)
        run_started["occurred_at"] = run_started["occurred_at"][:20] + micros + "Z"
        await send(client, signed_in, [run_started])
    for sort in ("attention", "newest"):
        seen, cursor = [], None
        while True:
            params = {"sort": sort, "limit": 1, **({"cursor": cursor} if cursor else {})}
            got = (await client.get(f"{API}/runs", params=params)).json()
            seen += [r["trace_id"] for r in got["items"]]
            if (cursor := got["next_cursor"]) is None:
                break
        assert seen == ["6" * 32, "8" * 32, "7" * 32], sort


T = "2026-12-09T00:00:00+00:00"


@pytest.mark.parametrize("key", [{"s": "attention", "t": T, "i": "a" * 32, "r": 99999, "v": 0},
                                 {"s": "attention", "t": T, "i": "a\x00", "r": 0, "v": 0},
                                 {"s": "newest", "t": "0001-01-01T00:00:00+00:00", "i": "a" * 32},
                                 {"s": "newest", "t": "2026-12-09T00:00:00", "i": "a" * 32},
                                 ["not", "a", "dict"]])  # fmt: skip
async def test_tampered_cursors_are_422(client, db, signed_in, key) -> None:
    import base64
    import json

    cursor = base64.urlsafe_b64encode(json.dumps(key).encode()).decode()
    sort = key["s"] if isinstance(key, dict) else "attention"
    response = await client.get(f"{API}/runs", params={"cursor": cursor, "sort": sort})
    assert response.status_code == 422


async def test_nul_and_malformed_ids_do_not_reach_the_database(client, db, signed_in) -> None:
    assert (await client.get(f"{API}/runs/{'a' * 31}%00")).status_code == 404
    assert (await client.get(f"{API}/runs/{ev.TRACE}/steps/abc%00")).status_code == 404
    assert (await client.get(f"{API}/runs", params={"q": "a\x00b", "agent": "x\x00"})).status_code == 200


async def test_a_hex_looking_word_with_capitals_searches_labels(client, db, signed_in) -> None:
    await send(client, signed_in, with_trace(scenario()[:1], "9" * 32, "Dead letter check"))
    assert [r["trace_id"] for r in (await client.get(f"{API}/runs", params={"q": "Dead"})).json()["items"]] == [
        "9" * 32
    ]


@pytest.mark.parametrize(
    ("claim", "reason", "outcome", "invs", "sentence"),
    [
        ("completed", None, "denied", [{"effect_kind": "none", "outcome": "denied"}],
         "Claimed done, verified denied, record unchanged."),  # S1, ui-spec §7
        ("indeterminate", "timeout", "unknown", [], "Agent unsure (timeout), no tool record, record state unknown."),
        (None, None, "succeeded",
         [{"effect_kind": "update", "outcome": "succeeded", "version_before": 5, "version_after": 6},
          {"effect_kind": "update", "outcome": "succeeded", "version_before": 6, "version_after": 7}],
         "No claim, verified done, record changed twice (v5 → v7)."),  # S4
        ("completed", None, "succeeded",
         [{"effect_kind": "update", "outcome": "succeeded", "version_before": 7, "version_after": 8},
          {"effect_kind": "update", "outcome": "succeeded", "version_before": 7, "version_after": 8,
           "idempotency_replayed": True}],
         "Claimed done, verified done, record changed (v7 → v8)."),  # a retry the tool de-duplicated
        ("running", None, "failed", [{"effect_kind": "none", "outcome": "failed"}],
         "Still running, verified failed, record unchanged."),
    ],
)  # fmt: skip
def test_explanation_follows_the_ui_spec_sentence(claim, reason, outcome, invs, sentence) -> None:
    from chainsight_server.query.detail import explanation

    invs = [{"idempotency_replayed": False, **i} for i in invs]
    assert explanation(claim, reason, outcome, invs) == sentence
