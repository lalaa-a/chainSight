"""Build the findings engine's RunGraph from a run's stored rows (pure)."""

from collections import defaultdict
from collections.abc import Iterable
from typing import Any

from ..findings.graph import Claim, Credential, Exchange, Hop, Invocation, RunGraph, Step
from ..projections.model import Row, RunRows, iso, latest_claim


def _cred(value: dict[str, Any] | None) -> Credential | None:
    if value is None:
        return None
    return Credential(value["fp"], value["kind"], tuple(sorted(value.get("scopes") or ())),
                      tuple(value.get("aud") or ()), value.get("scope_source") or "jwt")  # fmt: skip


def _scopes(value: Iterable[str] | None) -> tuple[str, ...] | None:
    return None if value is None else tuple(sorted(value))


def _claim(c: Row | None) -> Claim | None:
    if c is None:
        return None
    effects = tuple((e["tool"], e["operation"], e.get("resource_ref")) for e in c["claimed_effects"])
    return Claim(str(c["event_id"]), c["subject_type"], c["subject_id"], c["agent"], c["status"], c["reason_code"],
                 effects, iso(c["reported_at"]))  # fmt: skip


def _invocation(i: Row) -> Invocation:
    return Invocation(i["tool"], i["invocation_id"], i["attempt"], i["operation"], i["outcome"],
                      tuple(i["required_scopes"] or ()), tuple(i["missing_scopes"] or ()), i["effect_kind"],
                      i["effect_resource_ref"], i["version_before"], i["version_after"], i["idempotency_replayed"],
                      i["decision_reason_code"], str(i["event_id"]))  # fmt: skip


def build_graph(rows: RunRows, event_ids: dict[tuple[str, str], list[str]], telemetry_gap: bool) -> RunGraph:
    """`event_ids` maps (event type, span id) to the stored event ids; exchanges are keyed by their hop."""
    run = rows.run
    assert run is not None
    claims_by: dict[tuple[str, str], list[Row]] = defaultdict(list)
    for c in rows.claims:
        claims_by[(c["subject_type"], c["subject_id"])].append(c)
    latest = {k: latest_claim(v) for k, v in claims_by.items()}

    hops = []
    for h in sorted(rows.hops.values(), key=lambda h: h["hop_id"]):
        if h["sent_at"] is None and h["received_at"] is None:
            continue  # a stub created by a claim alone
        x = h["exchange"]
        hops.append(Hop(
            h["hop_id"], h["parent_span_id"], h["from_agent"] or "unknown", h["to_agent"],
            _scopes(h["held_scopes"]), _scopes(h["requested_scopes"]), _scopes(h["delegated_scopes"]),
            _cred(h["outbound_credential"]), _cred(h["inbound_credential"]), h["context"],
            Exchange(tuple(x["requested_scopes"] or ()), tuple(x["granted_scopes"] or ()), x["audience"])
            if x else None,
            iso(h["sent_at"] or h["received_at"]),
            tuple(sorted({e for t in ("hop.sent", "hop.received", "credential.exchanged")
                          for e in event_ids.get((t, h["hop_id"]), ())})),
        ))  # fmt: skip

    steps = []
    for s in sorted(rows.steps.values(), key=lambda s: s["step_id"]):
        if s["tool"] is None:
            continue  # hidden stub
        invs = sorted((i for i in rows.invocations if i["step_id"] == s["step_id"]),
                      key=lambda i: (i["attempt"], i["received_at"], i["invocation_id"]))  # fmt: skip
        steps.append(Step(
            s["step_id"], s["hop_id"], s["agent"] or "unknown", s["tool"], s["operation"], s["resource_ref"],
            tuple(s["required_scopes"]), _cred(s["outbound_credential"]), s["outcome"], s["verdict"], s["attempts"],
            _claim(latest.get(("step", s["step_id"]))), tuple(_invocation(i) for i in invs),
            any(a.get("result") == "timeout" for a in s["agent_attempts"]),
            iso(s["started_at"]) if s["started_at"] else None,
            tuple(sorted({*event_ids.get(("step.started", s["step_id"]), ()),
                          *event_ids.get(("step.finished", s["step_id"]), ())})),
        ))  # fmt: skip

    return RunGraph(
        rows.trace_id, run["root_agent"], run["root_span_id"], _cred(run["root_credential"]), tuple(hops),
        tuple(steps), tuple(c for c in (_claim(v) for v in latest.values()) if c is not None),
        tuple(event_ids.get(("run.started", run["root_span_id"] or ""), ())), telemetry_gap,
    )  # fmt: skip
