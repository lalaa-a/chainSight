"""Per-event validation rules (ingest-api §5 rejection reasons, §8 field rules)."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from chainsight_server.ingest.schemas import uuid7_time
from chainsight_server.ingest.validate import KeyScope, Rejection, validate_event

from . import events as ev

AGENT = KeyScope(role="agent", bound_name=None, retention_days=14)
TOOL = KeyScope(role="tool", bound_name="orders-db", retention_days=14)


def check(raw, key: KeyScope = AGENT):
    return validate_event(raw, 0, key, datetime.now(UTC))


def reason(raw, key: KeyScope = AGENT) -> str:
    result = check(raw, key)
    assert isinstance(result, Rejection), f"expected a rejection, got {type(result).__name__}"
    return result.reason


@pytest.mark.parametrize("build", ev.AGENT_BUILDERS, ids=lambda b: b.__name__)
def test_every_agent_event_type_is_valid(build) -> None:
    assert not isinstance(check(build()), Rejection)


def test_tool_report_is_valid_for_its_bound_tool_key() -> None:
    assert not isinstance(check(ev.tool_report(), TOOL), Rejection)


def test_tool_report_without_context_has_no_trace() -> None:
    event = check(ev.unlinked_tool_report(), TOOL)
    assert not isinstance(event, Rejection)
    assert event.trace_id is None


def test_unknown_field_is_rejected_not_dropped() -> None:
    raw = ev.claim_reported()
    raw["data"]["prompt"] = "refund the order please"
    assert reason(raw) == "schema_invalid: unknown field: data.prompt"


def test_unknown_field_in_a_credential_is_rejected() -> None:
    raw = ev.step_started()
    raw["data"]["credential"]["token"] = "eyJhbGciOi..."
    assert reason(raw).startswith("schema_invalid: unknown field: data.credential.token")


def test_unknown_type() -> None:
    assert reason(ev.clone(ev.run_started(), type="run.finished")) == "unknown_type: run.finished"


def test_unsupported_schema_version() -> None:
    assert reason(ev.clone(ev.run_started(), schema_version=2)).startswith("unsupported_schema_version")


@pytest.mark.parametrize("build", ev.AGENT_BUILDERS, ids=lambda b: b.__name__)
def test_tool_keys_cannot_send_agent_events(build) -> None:
    assert reason(build(), TOOL).startswith("forbidden_event_type")


def test_agent_keys_cannot_send_tool_reports() -> None:
    assert reason(ev.tool_report()).startswith("forbidden_event_type")


def test_tool_key_bound_to_another_tool() -> None:
    other = KeyScope(role="tool", bound_name="payments-api", retention_days=14)
    assert reason(ev.tool_report(), other) == "emitter_mismatch: this key is bound to payments-api"


def test_agent_event_with_tool_emitter_kind() -> None:
    raw = ev.run_started()
    raw["emitter"]["kind"] = "tool"
    assert reason(raw).startswith("emitter_mismatch")


def test_null_trace_outside_unlinked_tool_report() -> None:
    assert reason(ev.clone(ev.hop_sent(), trace_id=None)).startswith("trace_id_required")


def test_tool_report_with_context_needs_a_trace() -> None:
    assert reason(ev.clone(ev.tool_report(), trace_id=None), TOOL).startswith("trace_id_required")


@pytest.mark.parametrize(("offset", "fragment"), [(timedelta(hours=25), "future"), (timedelta(days=-15), "retention")])
def test_occurred_at_out_of_range(offset: timedelta, fragment: str) -> None:
    when = (datetime.now(UTC) + offset).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    r = reason(ev.clone(ev.run_started(), occurred_at=when))
    assert r.startswith("occurred_at_out_of_range") and fragment in r


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("event_id", str(uuid.uuid4())),
        ("trace_id", "0" * 32),
        ("trace_id", "4BF92F3577B34DA6A3CE929D0E0E4736"),
        ("span_id", "00f067aa0ba902b"),
        ("span_id", "0" * 16),
        ("occurred_at", "2026-12-06T09:14:00.120+00:00"),
        ("occurred_at", "2026-12-06 09:14:00Z"),
        ("seq", 0),
        ("seq", 2**53 + 1),
    ],
)
def test_envelope_field_rules(field: str, value) -> None:
    assert reason(ev.clone(ev.run_started(), **{field: value})).startswith(f"schema_invalid: {field}")


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("emitter", "name"), "Support-Agent"),
        (("emitter", "instance_id"), "has space"),
        (("emitter", "sdk"), "chainsight"),
        (("data", "principal_ref"), "u_123"),
        (("data", "label"), "x" * 81),
        (("data", "label"), "bad\nlabel"),
        (("data", "entry_operation"), "Refund Order"),
        (("data", "inbound_credential", "fp"), "fp_short"),
        (("data", "inbound_credential", "scopes"), ["has space"]),
        (("data", "inbound_credential", "kind"), "borrowed"),
    ],
)
def test_data_field_rules(path: tuple[str, ...], value) -> None:
    raw = ev.run_started()
    target = raw
    for part in path[:-1]:
        target = target[part]
    target[path[-1]] = value
    assert reason(raw).startswith("schema_invalid: " + ".".join(path))


def test_chain_is_capped_at_sixteen_agents() -> None:
    raw = ev.hop_sent()
    raw["data"]["chain"] = [f"agent-{i}" for i in range(17)]
    assert reason(raw).startswith("schema_invalid: data.chain")


def test_resource_ref_rejects_whitespace_runs() -> None:
    raw = ev.step_started()
    raw["data"]["resource_ref"] = "orders/  42"
    assert reason(raw).startswith("schema_invalid: data.resource_ref")


def test_http_hop_needs_no_a2a_ids_but_a2a_hop_does() -> None:
    raw = ev.hop_sent()
    raw["data"].update(protocol="http", a2a=None)
    assert not isinstance(check(raw), Rejection)
    raw["data"]["protocol"] = "a2a"
    assert reason(raw).startswith("schema_invalid")


def test_step_claim_span_must_equal_its_subject() -> None:
    raw = ev.claim_reported()
    raw["span_id"] = "1111111111111111"
    assert "span_id must equal subject.id" in reason(raw)


def test_run_claim_subject_is_the_trace_id() -> None:
    raw = ev.claim_reported()
    raw["data"]["subject"] = {"type": "run", "id": ev.TRACE}
    raw["span_id"] = ev.ROOT_SPAN
    assert not isinstance(check(raw), Rejection)
    raw["data"]["subject"]["id"] = "5" * 32
    assert "must equal trace_id" in reason(raw)


def test_tool_report_ids_must_line_up() -> None:
    raw = ev.tool_report()
    raw["span_id"] = "1111111111111111"
    assert "span_id must equal data.invocation_id" in reason(raw, TOOL)


def test_hop_received_without_context_has_no_caller() -> None:
    raw = ev.hop_received()
    raw["data"].update(context="missing", from_agent=None, chain=["orders-agent"])
    assert not isinstance(check(raw), Rejection)
    raw["data"]["from_agent"] = "billing-agent"
    assert reason(raw).startswith("schema_invalid")


def test_oversized_event_is_rejected() -> None:
    raw = ev.claim_reported()
    raw["data"]["claimed_effects"] = [
        # Longest legal values: 64 effects then exceed 16 KB (about 21 KB serialized).
        {"tool": "t" * 63, "operation": "o" * 96, "resource_ref": "r" * 128}
        for _ in range(64)
    ]
    assert reason(raw).startswith("schema_invalid: event larger than 16384 bytes")


def test_non_object_event() -> None:
    assert reason(["not", "an", "object"]) == "schema_invalid: event must be an object"


def test_rejection_keeps_a_readable_event_id() -> None:
    raw = ev.clone(ev.run_started(), type="nope")
    result = check(raw)
    assert isinstance(result, Rejection) and result.event_id == raw["event_id"]


def test_uuid7_time_is_the_embedded_millisecond_timestamp() -> None:
    assert uuid7_time(uuid.UUID(ev.uuid7(1_765_012_440_120))) == datetime(2025, 12, 6, 9, 14, 0, 120000, tzinfo=UTC)


# --- inputs that must cost one event, never the batch (review findings) ----------------------


@pytest.mark.parametrize("value", [[], {}, 7, None])
def test_type_that_is_not_a_string(value) -> None:
    assert reason({**ev.run_started(), "type": value}).startswith("unknown_type")


def test_lone_surrogate_is_rejected() -> None:
    raw = ev.run_started()
    raw["data"]["label"] = "\ud800"
    assert reason(raw) == "schema_invalid: strings must be valid Unicode"


def test_uuid7_with_an_unrepresentable_timestamp() -> None:
    raw = ev.clone(ev.run_started(), event_id="ffffffff-ffff-7000-8000-000000000000")
    assert reason(raw).startswith("schema_invalid: event_id")


@pytest.mark.parametrize(
    ("path", "value"),
    [(("seq",), "7"), (("occurred_at",), 1765000000), (("data", "inbound_credential", "salt_epoch"), 1.0),
     (("schema_version",), "1"), (("data", "inbound_credential", "scopes"), "openid")],
)  # fmt: skip
def test_wrong_types_are_not_coerced(path, value) -> None:
    raw = ev.run_started()
    target = raw
    for part in path[:-1]:
        target = target[part]
    target[path[-1]] = value
    assert isinstance(check(raw), Rejection)


def test_strict_mode_still_accepts_json_strings_for_uuids_and_times() -> None:
    assert not isinstance(check(ev.tool_report(), TOOL), Rejection)
