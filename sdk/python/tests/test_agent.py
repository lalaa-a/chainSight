"""The agent surface end to end against the fake ingest (sdk-design §3.1, §5; context-propagation §3-§7).

Every event the tests produce is also validated against the server's own models (contract).
"""

import asyncio
import logging

import httpx
import pytest

import chainsight as cs
from chainsight.core import context as ctx_mod

from .fake_ingest import FakeIngest
from .test_core import make_jwt

OPERATOR = make_jwt({"sub": "operator-1", "scope": "openid orders:read orders:write", "aud": "support-agent"})
TO_BILLING = make_jwt({"scope": "orders:read orders:write", "aud": "billing-agent", "act": {"sub": "support-agent"}})
TO_ORDERS = make_jwt({"scope": "openid orders:read", "aud": "orders-agent",
                      "act": {"sub": "billing-agent", "act": {"sub": "support-agent"}}})  # fmt: skip


@pytest.fixture
def ingest(monkeypatch):
    """``ingest.as_agent(name)`` makes this process that agent; ``ingest.events()`` flushes and validates."""
    monkeypatch.setenv("CHAINSIGHT_STRICT", "1")  # SDK misuse fails the test instead of being logged
    fake = FakeIngest()

    class Handle:
        def as_agent(self, name: str) -> None:
            cs.flush(2)
            cs.init(api_key="csk_agent_test", agent=name, ingest_url="http://ingest", transport=fake.transport())

        def events(self, type_: str | None = None) -> list[dict]:
            assert cs.flush(2)
            out = fake.events
            try:
                from .contract import validate
            except pytest.skip.Exception:
                validate = None
            for e in out:
                if validate:
                    validate(e)  # already resolved by the exporter; validation must still pass
            return [e for e in out if type_ is None or e["type"] == type_]

    yield Handle()
    cs.shutdown()


def by_type(events: list[dict]) -> list[str]:
    return [e["type"] for e in events]


# --- runs and claims -----------------------------------------------------------------------


def test_run_with_principal_from_the_token_and_a_run_claim(ingest):
    ingest.as_agent("support-agent")
    op = cs.credential(OPERATOR, kind="own")
    with cs.start_run(alias="demo-operator", entry_operation="orders.refund", label="Refund order 42",
                      credential=op) as run:  # fmt: skip
        cs.claim("completed")
    started, claimed = ingest.events()
    assert started["type"] == "run.started" and started["trace_id"] == run.trace_id
    assert started["span_id"] == run.span_id and started["parent_span_id"] is None
    d = started["data"]
    assert d["principal_alias"] == "demo-operator" and d["entry_operation"] == "orders.refund"
    assert d["inbound_credential"]["kind"] == "own" and d["inbound_credential"]["scope_source"] == "jwt"
    assert d["principal_ref"].startswith("u_") and "operator-1" not in str(started)
    assert claimed["data"]["subject"] == {"type": "run", "id": run.trace_id}
    assert claimed["span_id"] == run.span_id
    assert [e["seq"] for e in (started, claimed)] == [1, 2]


def test_alias_that_looks_like_an_email_warns(ingest, caplog, monkeypatch):
    monkeypatch.delenv("CHAINSIGHT_STRICT")
    ingest.as_agent("support-agent")
    with caplog.at_level(logging.WARNING, logger="chainsight"), cs.start_run(alias="bob@example.com"):
        pass
    assert any("email" in r.message for r in caplog.records)


# --- the S1 chain: hops, exchanges, steps, claims ------------------------------------------


def test_s1_chain_across_three_agents(ingest):
    # support-agent: root, exchanges for billing-agent, hands off over HTTP
    ingest.as_agent("support-agent")
    op = cs.credential(OPERATOR, kind="own")
    with cs.start_run(principal="operator-1", alias="demo-operator", entry_operation="orders.refund",
                      credential=op) as run:  # fmt: skip
        down = cs.record_exchange(op, ["orders:read", "orders:write"], TO_BILLING)
        h1 = cs.hop("billing-agent", down)
    # billing-agent: serves h1, exchanges for orders-agent (asked for write, got only read)
    ingest.as_agent("billing-agent")
    with cs.serve(h1.headers, credential=TO_BILLING) as served:
        assert served.trace_id == run.trace_id and served.hop_id == h1.hop_id
        inbound = cs.current_credential()
        assert inbound == TO_BILLING and "orders" not in repr(inbound)
        down2 = cs.exchange(lambda subject, scopes: TO_ORDERS, inbound, ["orders:read", "orders:write"])
        h2 = cs.hop("orders-agent", down2)
    # orders-agent: serves h2, calls the tool, claims completed
    ingest.as_agent("orders-agent")
    statuses = iter([403])
    transport = httpx.MockTransport(lambda r: httpx.Response(next(statuses)))
    with cs.serve(h2.headers, credential=TO_ORDERS), cs.http_client(transport=transport) as http:
        with cs.step("orders-db", "orders.refund", resource_ref="orders/42") as s:
            r = http.post("http://orders-db/orders/42/refund")
            sent = r.request.headers
        cs.claim("completed", s, claimed_effects=[{"tool": "orders-db", "operation": "orders.refund",
                                                    "resource_ref": "orders/42"}])  # fmt: skip

    events = ingest.events()
    assert by_type(events) == ["run.started", "credential.exchanged", "hop.sent",
                               "hop.received", "credential.exchanged", "hop.sent",
                               "hop.received", "step.started", "step.finished", "claim.reported"]  # fmt: skip
    assert {e["trace_id"] for e in events} == {run.trace_id}
    ex1, sent1, recv1, ex2, sent2, recv2, started, finished, claimed = events[1:]
    # exchanges name the hop they were made for
    assert ex1["data"]["hop_id"] == sent1["span_id"] == h1.hop_id
    assert ex2["data"]["hop_id"] == ex2["span_id"] == sent2["span_id"] == h2.hop_id
    assert ex2["parent_span_id"] == h1.hop_id
    assert ex2["data"]["granted_scopes"] == ["openid", "orders:read"]
    assert ex2["data"]["subject_fp"] == recv1["data"]["inbound_credential"]["fp"]
    assert ex2["data"]["result_fp"] == sent2["data"]["credential"]["fp"]
    # hop authority: held vs requested vs delegated (S1: write is lost at h2)
    assert sent2["data"]["held_scopes"] == ["orders:read", "orders:write"]
    assert sent2["data"]["requested_scopes"] == ["orders:read", "orders:write"]
    assert sent2["data"]["delegated_scopes"] == ["openid", "orders:read"]
    assert sent2["data"]["credential"]["kind"] == "exchanged"
    assert sent1["parent_span_id"] == run.span_id and sent2["parent_span_id"] == h1.hop_id
    assert sent2["data"]["chain"] == ["support-agent", "billing-agent", "orders-agent"]
    # the callee's view
    assert recv2["span_id"] == h2.hop_id and recv2["data"]["from_agent"] == "billing-agent"
    assert recv2["data"]["chain"] == ["support-agent", "billing-agent", "orders-agent"]
    assert recv2["data"]["context"] == "present"
    assert recv2["data"]["inbound_credential"]["act_chain"] == ["support-agent", "billing-agent"]
    # the step: parent is the served hop, the tool saw the step id and attempt in the headers
    assert started["parent_span_id"] == h2.hop_id and started["data"]["attempt"] == 1
    assert started["data"]["credential"]["kind"] == "exchanged"  # not forwarded: tools are its audience's use
    assert sent["traceparent"].split("-")[2] == started["span_id"]
    assert "cs.attempt=1" in sent["baggage"] and "cs.chain=support-agent>billing-agent>orders-agent" in sent["baggage"]
    assert finished["data"] | {"duration_ms": 0} == {"attempt": 1, "result": "response", "http_status": 403,
                                                     "duration_ms": 0}  # fmt: skip
    assert claimed["data"]["subject"] == {"type": "step", "id": started["span_id"]}
    assert claimed["span_id"] == started["span_id"] and claimed["parent_span_id"] == h2.hop_id
    # nothing secret left the process
    wire = str(events)
    assert all(t not in wire for t in (OPERATOR, TO_BILLING, TO_ORDERS, "operator-1"))


def test_a2a_metadata_carries_the_envelope(ingest):
    ingest.as_agent("support-agent")
    with cs.start_run(alias="demo-operator"):
        h = cs.hop("billing-agent", protocol="a2a", message_id="msg-1")
    env = h.metadata[ctx_mod.EXTENSION_URI]
    assert env["hop_id"] == h.hop_id and env["chain"] == ["support-agent"] and env["v"] == 1
    ingest.as_agent("billing-agent")
    with cs.serve(metadata=h.metadata, task_id="task-9", context_id="ctx-1") as served:
        assert served.hop_id == h.hop_id
    sent = ingest.events("hop.sent")[0]
    recv = ingest.events("hop.received")[0]
    assert sent["data"]["a2a"] == {"message_id": "msg-1", "context_id": None}
    assert recv["data"]["a2a"] == {"task_id": "task-9", "context_id": "ctx-1"}


def test_a_cached_exchanged_token_keeps_what_it_was_requested_for(ingest):
    ingest.as_agent("support-agent")
    down = cs.record_exchange(OPERATOR, ["orders:read", "orders:write", "hr:read"], TO_BILLING)
    for _ in range(2):  # the second run reuses the token without a new exchange
        with cs.start_run(credential=OPERATOR):
            cs.hop("billing-agent", down)
    requested = [e["data"]["requested_scopes"] for e in ingest.events("hop.sent")]
    assert requested == [["orders:read", "orders:write", "hr:read"]] * 2


def test_forwarding_the_inbound_token_to_another_agent(ingest):
    ingest.as_agent("support-agent")
    with cs.start_run():
        h = cs.hop("billing-agent")
    ingest.as_agent("billing-agent")
    with cs.serve(h.headers, credential=TO_BILLING):
        cs.hop("orders-agent", cs.current_credential())  # passed on unchanged: not issued for orders-agent
    sent = ingest.events("hop.sent")[-1]["data"]
    assert sent["credential"]["kind"] == "forwarded"
    # Nobody asked for these scopes, so they do not count as needed (findings-rules F3).
    assert sent["delegated_scopes"] == ["orders:read", "orders:write"] and sent["requested_scopes"] == []


def test_missing_context_starts_an_orphan_run(ingest):
    ingest.as_agent("orders-agent")
    with cs.serve({"traceparent": "garbage"}, credential="opaque") as served:
        cs.claim("completed")
    recv, claimed = ingest.events()
    assert recv["data"]["context"] == "missing" and recv["data"]["from_agent"] is None
    assert recv["data"]["chain"] == ["orders-agent"] and recv["trace_id"] == served.trace_id
    assert claimed["data"]["subject"] == {"type": "hop", "id": served.hop_id}


def test_unused_exchange_is_sent_without_a_hop_when_the_run_ends(ingest):
    ingest.as_agent("support-agent")
    with cs.start_run() as run:
        cs.record_exchange("subject", ["orders:read"], TO_BILLING)
    ex = ingest.events("credential.exchanged")[0]
    assert ex["data"]["hop_id"] is None and ex["span_id"] == run.span_id


async def test_async_exchange_and_async_client(ingest):
    ingest.as_agent("billing-agent")

    async def token_service(subject, scopes):
        await asyncio.sleep(0)
        return TO_ORDERS

    transport = httpx.MockTransport(lambda r: httpx.Response(200))
    async with cs.serve(credential=TO_BILLING):
        down = await cs.exchange(token_service, cs.current_credential(), ["orders:read"])
        async with (
            cs.async_http_client(transport=transport) as http,
            cs.step("orders-db", "orders.get", credential=down),
        ):
            await http.get("http://orders-db/orders/42")
    (ex,) = ingest.events("credential.exchanged")
    (fin,) = ingest.events("step.finished")
    assert ex["data"]["hop_id"] is None and fin["data"]["http_status"] == 200


# --- attempts ------------------------------------------------------------------------------


def test_retries_share_the_step_and_count_attempts(ingest):
    ingest.as_agent("orders-agent")
    statuses = iter([503, 503, 200])
    seen: list[str] = []

    def tool(request):
        seen.append(request.headers["baggage"])
        return httpx.Response(next(statuses))

    with (
        cs.serve(credential="t"),
        cs.http_client(transport=httpx.MockTransport(tool)) as http,
        cs.step("orders-db", "orders.refund", idempotency_key="key-1") as s,
    ):
        for _ in range(3):
            with s.attempt():
                if http.post("http://orders-db/refund").status_code < 500:
                    break
    started = ingest.events("step.started")
    finished = ingest.events("step.finished")
    assert {e["span_id"] for e in started + finished} == {s.step_id}
    assert [e["data"]["attempt"] for e in started] == [1, 2, 3]
    assert [(e["data"]["attempt"], e["data"]["http_status"]) for e in finished] == [(1, 503), (2, 503), (3, 200)]
    assert [b.split("cs.attempt=")[1] for b in seen] == ["1", "2", "3"]
    assert started[0]["data"]["idempotency_key_hash"] and "key-1" not in str(started)


def test_user_exceptions_pass_through_and_are_recorded(ingest):
    ingest.as_agent("orders-agent")
    boom = RuntimeError("tool exploded")
    with cs.serve(credential="t"):
        with pytest.raises(RuntimeError) as caught, cs.step("orders-db", "orders.get"):
            raise boom
        with pytest.raises(TimeoutError), cs.step("orders-db", "orders.get"):
            raise TimeoutError
    assert caught.value is boom
    assert [e["data"]["result"] for e in ingest.events("step.finished")] == ["error", "timeout"]


# --- fail-open -----------------------------------------------------------------------------


def test_without_init_everything_is_a_no_op():
    cs.shutdown()
    assert cs.credential("x") == "x"
    with cs.start_run() as run, cs.step("orders-db", "orders.get") as s:
        cs.claim("completed")
        assert cs.hop("billing-agent").headers == {} and cs.headers() == {}
    assert run.trace_id is None and s.step_id is None


def test_misuse_is_logged_not_raised(ingest, monkeypatch, caplog):
    monkeypatch.delenv("CHAINSIGHT_STRICT")
    ingest.as_agent("orders-agent")
    with caplog.at_level(logging.WARNING, logger="chainsight"), cs.serve(credential="t"):
        with cs.step("Orders DB", "orders.get") as s:  # invalid tool name
            pass
        cs.claim("done")  # invalid status
        cs.hop("billing-agent", protocol="a2a")  # no message id
    assert s.step_id is None
    assert len([r for r in caplog.records if "skipped" in r.message]) == 3
    assert by_type(ingest.events()) == ["hop.received"]


def test_strict_mode_raises_on_misuse(ingest):
    ingest.as_agent("orders-agent")
    with cs.serve(credential="t"), pytest.raises(ValueError):
        cs.claim("done")


def test_disabled_sends_nothing(monkeypatch):
    monkeypatch.setenv("CHAINSIGHT_DISABLED", "1")
    cs.init(agent="support-agent")
    with cs.start_run() as run:
        cs.claim("completed")
    assert run.trace_id is None and cs.flush(0.1)
    cs.shutdown()


def test_credentials_registered_before_init_are_kept(ingest):
    cs.shutdown()
    key = cs.credential("opaque-service-key", scopes=["orders:read"], kind="own")
    ingest.as_agent("support-agent")
    with cs.start_run(credential=key):
        pass
    cred = ingest.events("run.started")[0]["data"]["inbound_credential"]
    assert (cred["kind"], cred["scopes"], cred["scope_source"]) == ("own", ["orders:read"], "declared")


# --- review follow-ups ---------------------------------------------------------------------


def test_no_credential_never_looks_like_forwarding(ingest):
    ingest.as_agent("support-agent")
    with cs.start_run():
        cs.hop("billing-agent")
    started, sent = ingest.events("run.started")[0], ingest.events("hop.sent")[0]
    assert sent["data"]["credential"]["kind"] == "unknown"
    assert sent["data"]["credential"]["fp"] != started["data"]["inbound_credential"]["fp"]


def test_opaque_exchange_keeps_its_granted_scopes_on_the_hop(ingest):
    ingest.as_agent("billing-agent")
    with cs.serve(credential=TO_BILLING):
        down = cs.record_exchange(cs.current_credential(), ["orders:read", "orders:write"], "opaque-result",
                                  granted_scopes=["orders:read"])  # fmt: skip
        cs.hop("orders-agent", down)
    sent = ingest.events("hop.sent")[0]["data"]
    assert sent["delegated_scopes"] == ["orders:read"] and sent["credential"]["kind"] == "exchanged"
    assert sent["credential"]["scope_source"] == "declared"
    assert ingest.events("credential.exchanged")[0]["data"]["granted_scopes"] == ["orders:read"]


def test_exchange_inside_a_step_is_sent_when_the_hop_ends(ingest):
    ingest.as_agent("orders-agent")
    with cs.serve(credential="t") as served, cs.step("orders-db", "orders.get"):
        cs.record_exchange("t", ["orders:read"], TO_ORDERS)
    ex = ingest.events("credential.exchanged")[0]
    assert ex["data"]["hop_id"] is None and ex["span_id"] == served.hop_id


def test_principal_reaches_the_envelope_once_the_salt_arrives():
    fake = FakeIngest(config_status=503)
    cs.init(api_key="csk_agent_x", agent="support-agent", ingest_url="http://ingest", transport=fake.transport())
    try:
        with cs.start_run(principal="operator-1"):
            assert "cs.principal" not in cs.hop("billing-agent").headers["baggage"]
            fake.config_status = 200
            cs.agent._client.exporter._config_next = 0  # retry the config fetch now
            assert cs.flush(2)
            h = cs.hop("billing-agent")
        assert "cs.principal=u_" in h.headers["baggage"]
        assert h.metadata[ctx_mod.EXTENSION_URI]["principal_ref"].startswith("u_")
        assert h.metadata[ctx_mod.EXTENSION_URI]["principal_ref"] == fake.events[0]["data"]["principal_ref"]
    finally:
        cs.shutdown()


def test_idempotency_hash_is_keyed(ingest):
    import hashlib

    ingest.as_agent("orders-agent")
    with cs.serve(credential="t"), cs.step("orders-db", "orders.refund", idempotency_key="refund-73"):
        pass
    h = ingest.events("step.started")[0]["data"]["idempotency_key_hash"]
    assert len(h) == 64 and h != hashlib.sha256(b"refund-73").hexdigest()


def test_rejected_values_are_not_echoed_in_logs(ingest, monkeypatch, caplog):
    monkeypatch.delenv("CHAINSIGHT_STRICT")
    ingest.as_agent("orders-agent")
    with caplog.at_level(logging.WARNING, logger="chainsight"), cs.serve(credential="t"):
        cs.hop(TO_ORDERS)  # a token passed where the agent name goes
        cs.claim("failed", reason_code="Bad Reason!")
    assert TO_ORDERS not in caplog.text and "Bad Reason" not in caplog.text
    assert ingest.events("claim.reported")[0]["data"]["reason_code"] is None  # claim kept, field dropped


def test_only_hosts_limits_where_context_goes(ingest):
    ingest.as_agent("orders-agent")
    seen = {}

    def record(request):
        seen[request.url.host] = "traceparent" in request.headers
        return httpx.Response(200)

    with cs.serve(credential="t"), cs.http_client(only_hosts={"orders-db"}, transport=httpx.MockTransport(record)) as h:
        h.get("http://orders-db/x")
        h.get("http://llm.example/v1")
    assert seen == {"orders-db": True, "llm.example": False}


def test_failed_reinit_keeps_the_working_client(ingest, monkeypatch):
    monkeypatch.delenv("CHAINSIGHT_STRICT")
    ingest.as_agent("support-agent")
    cs.init(agent="Not Valid")
    with cs.start_run() as run:
        pass
    assert run.trace_id is not None
