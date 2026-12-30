"""Unit tests for ids, fingerprints, JWT decoding, credential classification and context (sdk-design §10)."""

import base64
import hashlib
import hmac
import json
import uuid

import pytest

from chainsight.core import context, fingerprint, ids, jwt
from chainsight.core.credential import Credential, Registry


def make_jwt(payload: dict) -> str:
    def part(obj: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).rstrip(b"=").decode()

    return f"{part({'alg': 'none'})}.{part(payload)}.sig"


# --- ids -----------------------------------------------------------------------------------


def test_ids_have_the_wire_shapes():
    assert ids.is_trace_id(ids.trace_id())
    assert ids.is_span_id(ids.span_id())
    assert not ids.is_trace_id("0" * 32)
    assert not ids.is_span_id("ABCDEF0123456789")
    u = uuid.UUID(ids.event_id())
    assert u.version == 7 and u.variant == uuid.RFC_4122
    assert ids.timestamp().endswith("Z") and len(ids.timestamp()) == 24


# --- fingerprints --------------------------------------------------------------------------


def test_fingerprint_is_keyed_hmac_of_the_digest():
    salt = fingerprint.Salt(b"k" * 32, 3)
    d = fingerprint.digest("token-1")
    expected = "fp_" + hmac.new(b"k" * 32, hashlib.sha256(b"token-1").digest(), hashlib.sha256).hexdigest()[:20]
    assert salt.fp(d) == expected
    assert salt.principal(d).startswith("u_") and len(salt.principal(d)) == 14
    assert fingerprint.Salt(b"j" * 32, 3).fp(d) != expected  # another project's salt gives another value


def test_resolve_replaces_every_placeholder():
    salt = fingerprint.Salt(b"k" * 32, 2)
    d = fingerprint.digest("t")
    event = {"a": [{"fp": fingerprint.PendingFp(d), "salt_epoch": fingerprint.SALT_EPOCH}],
             "p": fingerprint.PendingPrincipal(d), "n": None}  # fmt: skip
    out = fingerprint.resolve(event, salt)
    assert out == {"a": [{"fp": salt.fp(d), "salt_epoch": 2}], "p": salt.principal(d), "n": None}
    assert "PendingFp" not in json.dumps(out)
    assert repr(fingerprint.PendingFp(d)) == "PendingFp(...)"


# --- JWT -----------------------------------------------------------------------------------


def test_jwt_keeps_only_scopes_audience_actors_and_expiry():
    token = make_jwt({
        "sub": "alice@example.com", "scope": "openid orders:read", "aud": "orders-agent", "exp": 1_800_000_000,
        "act": {"sub": "billing-agent", "act": {"sub": "support-agent"}}, "email": "alice@example.com",
    })  # fmt: skip
    c = jwt.decode("Bearer " + token)
    assert c is not None
    assert c.scopes == ("openid", "orders:read")
    assert c.aud == ("orders-agent",)
    assert c.act_chain == ("support-agent", "billing-agent")  # earliest actor first
    assert c.expires_at is not None and c.expires_at.year == 2027
    assert "alice" not in repr(c)


@pytest.mark.parametrize("payload, scopes", [({"scp": ["a", "b"]}, ("a", "b")), ({}, None), ({"scope": 7}, None)])
def test_jwt_scope_shapes(payload, scopes):
    assert jwt.decode(make_jwt(payload)).scopes == scopes


@pytest.mark.parametrize("value", ["opaque-key", "a.b", "a.!!!.c", "a." + base64.b64encode(b"[1]").decode() + ".c"])
def test_non_jwts_are_opaque(value):
    assert jwt.decode(value) is None


# --- credentials ---------------------------------------------------------------------------


def test_credential_handle_is_the_string_but_never_shows_it():
    reg = Registry()
    cred = reg.register("secret-value", "own", ["orders:read"])
    assert cred == "secret-value" and cred.value == "secret-value" and f"{cred}" == "secret-value"
    assert "secret" not in repr(cred) and "secret" not in repr([cred])
    assert isinstance(cred, Credential)


def test_views_take_scopes_from_jwt_then_declaration():
    reg = Registry()
    jwt_view = reg.view(make_jwt({"scope": "openid", "sub": "u-1"}))
    assert (jwt_view.scopes, jwt_view.scope_source) == (("openid",), "jwt")
    assert jwt_view.principal() is not None
    reg.register("api-key", "own", ["orders:read", "bad scope!"])
    opaque = reg.view("api-key")
    assert (opaque.scopes, opaque.scope_source) == (("orders:read",), "declared")
    assert reg.view("unregistered").scope_source == "unknown"
    wire = opaque.event("own")
    assert isinstance(wire["fp"], fingerprint.PendingFp) and "api-key" not in json.dumps(wire, default=repr)


def test_classification_table():
    """context-propagation §7, in order: forwarded (audience checked first), exchanged, own, unknown."""
    reg = Registry()
    inbound = reg.view(make_jwt({"scope": "x", "aud": "billing-agent"}))
    assert reg.classify(inbound, inbound=inbound, receiver="orders-agent") == "forwarded"
    assert reg.classify(inbound, inbound=inbound, receiver="billing-agent") != "forwarded"
    opaque = reg.view("opaque-inbound")  # unknown audience: equal fingerprints are forwarding
    assert reg.classify(opaque, inbound=opaque, receiver="anyone") == "forwarded"
    reg.mark_exchanged("exchanged-token")
    assert reg.classify(reg.view("exchanged-token"), inbound=opaque, receiver="x") == "exchanged"
    act = reg.view(make_jwt({"act": {"sub": "billing-agent"}}))
    assert reg.classify(act, inbound=None, receiver="x") == "exchanged"
    reg.register("mine", "own", None)
    assert reg.classify(reg.view("mine"), inbound=None, receiver="x") == "own"
    assert reg.classify(reg.view("stranger"), inbound=None, receiver="x") == "unknown"


# --- context -------------------------------------------------------------------------------

TRACE, HOP = "4bf92f3577b34da6a3ce929d0e0e4736", "b7ad6b7169203331"


def test_envelope_round_trip_and_missing_cases():
    env = context.envelope(TRACE, HOP, ["support-agent", "billing-agent"], "u_7f3a9c21d0e4", "demo-operator")
    got = context.parse_envelope(json.loads(json.dumps(env)) | {"future_field": 1})  # unknown fields ignored
    assert got == context.Received(TRACE, HOP, ("support-agent", "billing-agent"), "u_7f3a9c21d0e4", "demo-operator")
    assert context.parse_envelope(env | {"v": 2}) is None  # another major version is missing context
    assert context.parse_envelope(env | {"chain": ["Bad Name"]}) is None
    assert context.parse_envelope(env | {"trace_id": "0" * 32}) is None
    assert context.parse_envelope(env | {"pad": "x" * 3000}) is None  # over 2 KB
    assert context.parse_envelope("not a dict") is None
    assert context.parse_envelope(env | {"principal_ref": "alice"}).principal_ref is None


def test_http_headers_round_trip():
    h = context.http_headers(TRACE, HOP, ["support-agent", "orders-agent"], "u_7f3a9c21d0e4", "ops team, a=b", 2)
    assert h["traceparent"] == f"00-{TRACE}-{HOP}-01"
    other = "vendor=1," + h["baggage"]  # other baggage members are left alone
    got = context.parse_http({"traceparent": h["traceparent"], "baggage": other})
    assert got == context.Received(TRACE, HOP, ("support-agent", "orders-agent"), "u_7f3a9c21d0e4",
                                   "ops team, a=b", 2)  # fmt: skip
    asgi = [(b"traceparent", h["traceparent"].encode()), (b"baggage", h["baggage"].encode())]
    assert context.parse_http(asgi) == got


@pytest.mark.parametrize("headers", [
    {}, {"traceparent": f"00-{TRACE}-{HOP}-01"}, {"traceparent": "garbage", "baggage": "cs.v=1,cs.chain=a"},
    {"traceparent": f"00-{TRACE}-{HOP}-01", "baggage": "cs.v=2,cs.chain=a"},
    {"traceparent": f"00-{TRACE}-{HOP}-01", "baggage": "cs.v=1,cs.chain=a>B@d"},
])  # fmt: skip
def test_malformed_http_context_is_missing(headers):
    assert context.parse_http(headers) is None


# --- review follow-ups ---------------------------------------------------------------------


def test_trailing_newlines_fail_the_rules():
    from chainsight.core import limits

    with pytest.raises(ValueError):
        limits.name("billing-agent\n")
    assert limits.scopes(["orders:read\n", "ok"]) == ["ok"]
    assert limits.text("ops\udc80 team\x07", 64) == "ops team"


def test_hostile_inputs_are_missing_context_not_errors():
    nested: dict = {}
    for _ in range(5000):
        nested = {"a": nested}
    assert context.parse_envelope({"v": 1, "x": nested}) is None
    assert context.parse_envelope(context.envelope(TRACE, HOP, ["a"], None, None) | {"v": True}) is None
    deep = "[" * 100_000 + "]" * 100_000
    token = "e30." + base64.urlsafe_b64encode(deep.encode()).decode().rstrip("=") + ".s"
    assert jwt.decode(token) is None
    long = context.envelope(TRACE, HOP, [f"a{i}" for i in range(20)], None, None)
    assert len(context.parse_envelope(long).chain) == 16  # the nearest 16 callers are kept


def test_nothing_secret_in_reprs():
    from chainsight.core import config

    reg = Registry()
    view = reg.view(make_jwt({"sub": "alice", "scope": "x"}))
    salt = fingerprint.Salt(b"topsecretsalt-32-bytes-long-xxxx", 1)
    cfg = config.load(api_key="csk_agent_SECRET", ingest_url="http://x")
    text = repr(view) + repr(salt) + repr(cfg)
    assert "SECRET" not in text and "topsecret" not in text and "digest" not in text


def test_repeated_baggage_headers_are_joined():
    import httpx

    h = context.http_headers(TRACE, HOP, ["a"], None, None)
    multi = httpx.Headers([("traceparent", h["traceparent"]), ("baggage", "vendor=1"), ("baggage", h["baggage"])])
    assert context.parse_http(multi) is not None
