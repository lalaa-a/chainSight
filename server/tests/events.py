"""Builders for valid ingest events, modelled on the S1 example in docs/api/ingest-api.md §5.

Each builder returns a fresh dict (new UUIDv7, timestamps near now) so tests can mutate it.
"""

import copy
import secrets
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

TRACE = "4bf92f3577b34da6a3ce929d0e0e4736"
ROOT_SPAN = "00f067aa0ba902b7"
HOP1 = "9c1d5e7a3b2f4086"
HOP2 = "b7ad6b7169203331"
STEP_REFUND = "c8e41f0b6a7d2395"
INVOCATION = "2a1b3c4d5e6f7089"


def uuid7(ms: int | None = None) -> str:
    ms = int(time.time() * 1000) if ms is None else ms
    rand = secrets.randbits(74)
    value = (ms << 80) | (0x7 << 76) | ((rand >> 62) << 64) | (0b10 << 62) | (rand & ((1 << 62) - 1))
    return str(uuid.UUID(int=value))


def ts(offset_s: float = 0.0) -> str:
    t = datetime.now(UTC) + timedelta(seconds=offset_s)
    return t.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def credential(fp: str = "fp_3f9a1c07b2e4d5a6c8e1", kind: str = "exchanged", scopes=("openid", "orders:read")):
    return {
        "fp": fp, "kind": kind, "scopes": list(scopes), "scope_source": "jwt", "aud": ["orders-agent"],
        "act_chain": ["support-agent", "billing-agent"], "expires_at": "2026-12-06T09:19:00Z", "salt_epoch": 1,
    }  # fmt: skip


def _envelope(type_: str, span_id: str, parent: str | None, agent: str, seq: int, data: dict, *, kind="agent"):
    return {
        "event_id": uuid7(), "schema_version": 1, "type": type_, "trace_id": TRACE, "span_id": span_id,
        "parent_span_id": parent,
        "emitter": {"kind": kind, "name": agent, "sdk": "chainsight-python/0.1.0", "instance_id": f"{agent}-1"},
        "occurred_at": ts(), "seq": seq, "data": data,
    }  # fmt: skip


def run_started() -> dict[str, Any]:
    return _envelope("run.started", ROOT_SPAN, None, "support-agent", 1, {
        "principal_ref": "u_7f3a9c21d0e4", "principal_alias": "demo-operator", "entry_operation": "refund_order",
        "label": "Refund order 42",
        "inbound_credential": credential("fp_a91c3e5d7f2b4c6e8d01", "own",
                                         ("openid", "orders:read", "orders:write", "customers:read")),
    })  # fmt: skip


def hop_sent() -> dict[str, Any]:
    return _envelope("hop.sent", HOP1, ROOT_SPAN, "support-agent", 2, {
        "to_agent": "billing-agent", "chain": ["support-agent", "billing-agent"], "protocol": "a2a",
        "a2a": {"message_id": "msg-5e1f", "context_id": None},
        "held_scopes": ["openid", "orders:read", "orders:write", "customers:read"],
        "requested_scopes": ["orders:read", "orders:write"], "delegated_scopes": ["orders:read", "orders:write"],
        "credential": credential("fp_c0de1234abcd5678ef90", "exchanged", ("orders:read", "orders:write")),
    })  # fmt: skip


def hop_received() -> dict[str, Any]:
    return _envelope("hop.received", HOP2, HOP1, "orders-agent", 1, {
        "from_agent": "billing-agent", "chain": ["support-agent", "billing-agent", "orders-agent"],
        "context": "present", "a2a": {"task_id": "task-91c2", "context_id": "ctx-77ab"},
        "inbound_credential": credential(),
    })  # fmt: skip


def credential_exchanged() -> dict[str, Any]:
    return _envelope("credential.exchanged", HOP2, HOP1, "billing-agent", 4, {
        "hop_id": HOP2, "method": "rfc8693", "audience": "orders-agent", "subject_fp": "fp_c0de1234abcd5678ef90",
        "requested_scopes": ["orders:read", "orders:write"], "granted_scopes": ["openid", "orders:read"],
        "result_fp": "fp_3f9a1c07b2e4d5a6c8e1",
    })  # fmt: skip


def step_started() -> dict[str, Any]:
    return _envelope("step.started", STEP_REFUND, HOP2, "orders-agent", 4, {
        "tool": "orders-db", "operation": "orders.refund", "resource_ref": "orders/42", "attempt": 1,
        "idempotency_key_hash": None, "credential": credential(),
    })  # fmt: skip


def step_finished() -> dict[str, Any]:
    return _envelope("step.finished", STEP_REFUND, HOP2, "orders-agent", 5,
                     {"attempt": 1, "result": "response", "http_status": 403, "duration_ms": 145})  # fmt: skip


def claim_reported() -> dict[str, Any]:
    return _envelope("claim.reported", STEP_REFUND, HOP2, "orders-agent", 6, {
        "subject": {"type": "step", "id": STEP_REFUND}, "status": "completed", "reason_code": None,
        "claimed_effects": [{"tool": "orders-db", "operation": "orders.refund", "resource_ref": "orders/42"}],
    })  # fmt: skip


def tool_report() -> dict[str, Any]:
    return _envelope("tool.report", INVOCATION, STEP_REFUND, "orders-db", 2, {
        "invocation_id": INVOCATION, "step_id": STEP_REFUND, "attempt": 1, "operation": "orders.refund",
        "caller": {"agent": "orders-agent", "chain": ["support-agent", "billing-agent", "orders-agent"]},
        "context": "present", "credential": credential(), "received_at": ts(-0.1),
        "decision": {"result": "denied", "reason_code": "missing_scope", "required_scopes": ["orders:write"],
                     "missing_scopes": ["orders:write"]},
        "outcome": "denied",
        "effect": {"kind": "none", "resource_ref": "orders/42", "version_before": 7, "version_after": 7,
                   "digest_after": None},
        "idempotency": {"key_hash": None, "replayed": False}, "duration_ms": 109,
    }, kind="tool")  # fmt: skip


def unlinked_tool_report() -> dict[str, Any]:
    """A tool.report for a call that arrived without ChainSight context (ingest-api §4 notes)."""
    event = tool_report()
    event["trace_id"] = None
    event["parent_span_id"] = None
    event["data"].update(step_id=None, context="missing", caller={"agent": None, "chain": []})
    return event


AGENT_BUILDERS = (run_started, hop_sent, hop_received, credential_exchanged, step_started, step_finished,
                  claim_reported)  # fmt: skip


def agent_batch() -> list[dict[str, Any]]:
    return [build() for build in AGENT_BUILDERS]


def clone(event: dict[str, Any], **changes: Any) -> dict[str, Any]:
    out = copy.deepcopy(event)
    out.update(changes)
    return out
