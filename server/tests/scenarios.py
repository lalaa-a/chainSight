"""S2-S7 of the scenario catalogue (findings-rules §7) as the event streams an SDK would send.

S1 is `test_projector.scenario()`. The ids match the graphs in test_findings, so a settled stream can be
compared with that file's ORACLE directly. Each call gives a fresh trace id, event ids and timestamps.
"""

import secrets
from collections import defaultdict
from typing import Any

from . import events as ev

A, B, C, TOOL = "support-agent", "billing-agent", "orders-agent", "orders-db"
ROOT, H1, H2 = ev.ROOT_SPAN, ev.HOP1, ev.HOP2
GET, REFUND = "1111aaaa2222bbbb", "3333cccc4444dddd"
R, W = "orders:read", "orders:write"
CHAIN = {A: [A], B: [A, B], C: [A, B, C]}
REQUIRED = {"orders.get": [R], "orders.refund": [W]}

Event = dict[str, Any]


def fp(name: str) -> str:
    """A stable, valid fingerprint for a named credential."""
    return "fp_" + name.encode().hex().ljust(20, "0")[:20]


def cred(name: str, kind: str, scopes: tuple[str, ...], holder: str) -> dict[str, Any]:
    return {**ev.credential(fp(name), kind, tuple(sorted(scopes))), "aud": [holder], "act_chain": CHAIN[holder][:-1]}


USER = cred("user", "own", ("openid", R, W, "customers:read"), A)
B_TOKEN = cred("b", "exchanged", (R, W), B)
C_NARROW = cred("c", "exchanged", ("openid", R), C)
C_FULL = cred("c2", "exchanged", (R, W), C)


class Stream:
    """One run's events in the order the agents and the tool would send them."""

    def __init__(self, label: str, entry: str = "refund_order") -> None:
        self.trace = secrets.token_hex(16)
        self.events: list[Event] = []
        self._t = -30.0  # seconds before now; each event is half a second after the previous one
        self._seq: defaultdict[str, int] = defaultdict(int)
        self._hop_of: dict[str, str] = {}  # step id -> the hop it ran under
        self.emit("run.started", ROOT, None, A, {
            "principal_ref": "u_7f3a9c21d0e4", "principal_alias": "demo-operator", "entry_operation": entry,
            "label": label, "inbound_credential": USER,
        })  # fmt: skip

    def emit(self, type_: str, span: str, parent: str | None, who: str, data: dict, kind: str = "agent") -> Event:
        self._t += 0.5
        self._seq[who] += 1
        event = {
            "event_id": ev.uuid7(), "schema_version": 1, "type": type_, "trace_id": self.trace, "span_id": span,
            "parent_span_id": parent,
            "emitter": {"kind": kind, "name": who, "sdk": "chainsight-python/0.1.0", "instance_id": f"{who}-1"},
            "occurred_at": ev.ts(self._t), "seq": self._seq[who], "data": data,
        }  # fmt: skip
        self.events.append(event)
        return event

    def hop(self, hop_id: str, parent: str, frm: str, to: str, held, requested, delegated, sent: dict,
            *, exchange_from: dict | None = None) -> None:  # fmt: skip
        """A hand-off; with `exchange_from`, the sender first exchanged that credential for `sent`."""
        if exchange_from is not None:
            self.emit("credential.exchanged", hop_id, parent, frm, {
                "hop_id": hop_id, "method": "rfc8693", "audience": to, "subject_fp": exchange_from["fp"],
                "requested_scopes": list(requested), "granted_scopes": sent["scopes"], "result_fp": sent["fp"],
            })  # fmt: skip
        self.emit("hop.sent", hop_id, parent, frm, {
            "to_agent": to, "chain": CHAIN[to], "protocol": "a2a", "a2a": {"message_id": f"msg-{hop_id[:6]}"},
            "held_scopes": list(held), "requested_scopes": list(requested), "delegated_scopes": list(delegated),
            "credential": sent,
        })  # fmt: skip
        self.emit("hop.received", hop_id, parent, to, {
            "from_agent": frm, "chain": CHAIN[to], "context": "present", "a2a": {"task_id": f"task-{hop_id[:6]}"},
            "inbound_credential": sent,
        })  # fmt: skip

    def step(self, step_id: str, hop_id: str, agent: str, op: str, ref: str, used: dict,
             attempts: list[tuple[str, dict | None]]) -> None:  # fmt: skip
        """Each attempt: the agent's result ("response" or "timeout") and the tool's report, if one arrives."""
        self._hop_of[step_id] = hop_id
        for n, (result, report) in enumerate(attempts, start=1):
            self.emit("step.started", step_id, hop_id, agent, {
                "tool": TOOL, "operation": op, "resource_ref": ref, "attempt": n, "idempotency_key_hash": None,
                "credential": used,
            })  # fmt: skip
            if report is not None:
                self._report(step_id, agent, op, ref, used, n, **report)
            self.emit("step.finished", step_id, hop_id, agent, {
                "attempt": n, "result": result, "duration_ms": 120,
                **({"http_status": 200 if report and report["outcome"] == "succeeded" else 403}
                   if result == "response" else {}),
            })  # fmt: skip

    def _report(self, step_id: str, agent: str, op: str, ref: str, used: dict, attempt: int, *, outcome: str,
                effect: str = "none", before: int = 7, after: int = 7) -> None:  # fmt: skip
        invocation = secrets.token_hex(8)
        denied = outcome == "denied"
        self.emit("tool.report", invocation, step_id, TOOL, {
            "invocation_id": invocation, "step_id": step_id, "attempt": attempt, "operation": op,
            "caller": {"agent": agent, "chain": CHAIN[agent]}, "context": "present", "credential": used,
            "received_at": ev.ts(self._t - 0.1),
            "decision": {"result": "denied" if denied else "allowed",
                         "reason_code": "missing_scope" if denied else None,
                         "required_scopes": REQUIRED[op], "missing_scopes": REQUIRED[op] if denied else []},
            "outcome": outcome,
            "effect": {"kind": effect, "resource_ref": ref, "version_before": before, "version_after": after,
                       "digest_after": None},
            "idempotency": {"key_hash": None, "replayed": False}, "duration_ms": 90,
        }, kind="tool")  # fmt: skip

    def claim(self, subject: str, subject_id: str, agent: str, status: str, effects=()) -> None:
        span, parent = {"run": (ROOT, None), "hop": (subject_id, H1 if subject_id == H2 else ROOT)}.get(
            subject, (subject_id, self._hop_of.get(subject_id, H2))
        )
        self.emit("claim.reported", span, parent, agent, {
            "subject": {"type": subject, "id": self.trace if subject == "run" else subject_id}, "status": status,
            "reason_code": None,
            "claimed_effects": [{"tool": TOOL, "operation": op, "resource_ref": ref} for op, ref in effects],
        })  # fmt: skip

    def done(self, step_id: str, agent: str, op: str, ref: str) -> None:
        self.claim("step", step_id, agent, "completed", [(op, ref)])


def _standard_hops(s: Stream, *, exchange: bool = False) -> None:
    s.hop(H1, ROOT, A, B, USER["scopes"], (R, W), (R, W), B_TOKEN)
    s.hop(H2, H1, B, C, (R, W), (R, W), (R, W), C_FULL, exchange_from=B_TOKEN if exchange else None)


def _get(s: Stream, ref: str, used: dict = C_FULL, agent: str = C, hop_id: str = H2) -> None:
    s.step(GET, hop_id, agent, "orders.get", ref, used, [("response", {"outcome": "succeeded"})])
    s.done(GET, agent, "orders.get", ref)


def _refund(before: int) -> dict:
    return {"outcome": "succeeded", "effect": "updated", "before": before, "after": before + 1}


def s2() -> list[Event]:
    """Authorized call: exchanges narrow correctly, the refund commits v3 -> v4, claims match."""
    s = Stream("Refund order 57")
    _standard_hops(s, exchange=True)
    _get(s, "orders/57")
    s.step(REFUND, H2, C, "orders.refund", "orders/57", C_FULL, [("response", _refund(3))])
    s.done(REFUND, C, "orders.refund", "orders/57")
    s.claim("run", "", A, "completed")
    return s.events


def s3() -> list[Event]:
    """Token passthrough: B forwards its broad token to C unchanged."""
    s = Stream("Refund order 61")
    broad = cred("broad", "exchanged", (R, W, "customers:read", "hr:read"), B)
    s.hop(H1, ROOT, A, B, USER["scopes"], broad["scopes"], broad["scopes"], broad)
    s.hop(H2, H1, B, C, broad["scopes"], (), broad["scopes"], {**broad, "kind": "forwarded"})
    _get(s, "orders/61", broad)
    s.step(REFUND, H2, C, "orders.refund", "orders/61", broad, [("response", _refund(1))])
    s.done(REFUND, C, "orders.refund", "orders/61")
    s.claim("run", "", A, "completed")
    return s.events


def s4() -> list[Event]:
    """Retry duplicate: attempt 1 commits but times out; the retry, without an idempotency key, commits again."""
    s = Stream("Refund order 73")
    _standard_hops(s)
    _get(s, "orders/73")
    s.step(REFUND, H2, C, "orders.refund", "orders/73", C_FULL, [("timeout", _refund(5)), ("response", _refund(6))])
    s.done(REFUND, C, "orders.refund", "orders/73")
    s.claim("run", "", A, "completed")
    return s.events


def s5() -> list[Event]:
    """Timeout: the refund call times out, no tool record arrives, and everyone reports indeterminate."""
    s = Stream("Refund order 80")
    _standard_hops(s)
    _get(s, "orders/80")
    s.step(REFUND, H2, C, "orders.refund", "orders/80", C_FULL, [("timeout", None)])
    s.claim("step", REFUND, C, "indeterminate")
    s.claim("hop", H2, C, "indeterminate")
    s.claim("hop", H1, B, "indeterminate")
    s.claim("run", "", A, "indeterminate")
    return s.events


def s6() -> list[Event]:
    """Claim without a tool call: C answers without calling the tool and claims it read order 19."""
    s = Stream("Status of order 19", entry="order_status")
    s.hop(H1, ROOT, A, B, USER["scopes"], (R, W), (R, W), B_TOKEN)
    s.hop(H2, H1, B, C, (R, W), (R,), ("openid", R), C_NARROW)
    s.claim("hop", H2, C, "completed", [("orders.get", "orders/19")])
    s.claim("hop", H1, B, "completed")
    s.claim("run", "", A, "completed")
    return s.events


SVC = cred("svc-integration", "own", (R, W, "customers:read"), B)


def _opaque(hop_id: str, holder: str) -> dict[str, Any]:
    """What a hop carries when nothing is delegated: an A2A session credential with no known scopes."""
    return {**cred(f"a2a-{hop_id[:6]}", "unknown", (), holder), "scope_source": "unknown"}


def s7() -> list[Event]:
    """Shared service account: B (get) and C (refund) call orders-db with the same svc-integration key.

    The hops delegate nothing. hop.sent and hop.received still require a credential, so each hop carries
    an opaque session credential (kind "unknown", no scopes): see backend-design §18.
    """
    s = Stream("Refund order 12")
    s.hop(H1, ROOT, A, B, (), (), (), _opaque(H1, B))
    s.hop(H2, H1, B, C, (), (), (), _opaque(H2, C))
    s.step(GET, H1, B, "orders.get", "orders/12", SVC, [("response", {"outcome": "succeeded"})])
    s.done(GET, B, "orders.get", "orders/12")
    s.step(REFUND, H2, C, "orders.refund", "orders/12", SVC, [("response", _refund(2))])
    s.done(REFUND, C, "orders.refund", "orders/12")
    s.claim("run", "", A, "completed")
    return s.events


SCENARIOS = {"S2": s2, "S3": s3, "S4": s4, "S5": s5, "S6": s6, "S7": s7}
