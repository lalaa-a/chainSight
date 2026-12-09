"""Pure projection of events onto one run's rows (backend-design §4).

The rows of a run are plain dicts keyed by column name. `apply_event` folds one event
into them; `derive` recomputes every derived field from the stored columns. Each rule
either fills a field or lets the more authoritative source win, so the final state
depends only on the set of events, never on their order or batching.

Authority rules where two events can set the same field:

| Field | Wins |
|---|---|
| hop `from_agent`, `chain`, `parent_span_id` | `hop.sent` (the caller knows who it is) |
| hop `to_agent` | `hop.received` (the callee knows who it is) |
| step `agent`, `tool`, `operation` | `step.started`; then `step.finished` (agent only);
  then `tool.report`, for a step the agent never reported |
| step `started_at`, credential, `resource_ref`, idempotency key | the lowest attempt number |
| one tool invocation reported twice under new event ids | the first stored; the tool sends one report |

The SDK-reported credential kind is kept in `outbound_credential.reported_kind`, so a reload
can re-derive the server-confirmed `kind`.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from ..ingest.schemas import (
    ClaimReported,
    CredentialExchanged,
    Event,
    HopReceived,
    HopSent,
    RunStarted,
    StepFinished,
    StepStarted,
    ToolReport,
)
from ..verdicts import ClaimedEffect, ToolEffect, step_verdict

Row = dict[str, Any]


def iso(t: datetime) -> str:
    return t.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _scopes(values: Iterable[str] | None) -> list[str] | None:
    return None if values is None else sorted(set(values))


def new_run(trace_id: str, started_at: datetime, received_at: datetime) -> Row:
    return {
        "trace_id": trace_id, "has_run_started": False, "label": None, "entry_operation": None,
        "principal_ref": None, "principal_alias": None, "root_agent": None, "root_span_id": None,
        "root_credential": None, "state": "open", "status": "running", "root_claim": None, "orphan": False,
        "started_at": started_at, "ended_at": started_at, "last_ingest_at": received_at, "settled_at": None,
        "ruleset_version": None, "summary": None, "chain": [], "agents": [], "tools": [], "steps_total": 0,
        "steps_verified": 0, "steps_contradicted": 0, "steps_unverified": 0, "steps_indeterminate": 0,
        "findings_high": 0, "findings_medium": 0, "findings_low": 0, "top_severity": None,
        "top_finding_code": None, "top_finding_title": None,
    }  # fmt: skip


def new_hop(trace_id: str, hop_id: str) -> Row:
    return {
        "trace_id": trace_id, "hop_id": hop_id, "parent_span_id": None, "from_agent": None, "to_agent": None,
        "chain": [], "protocol": None, "sent_at": None, "sent_seq": None, "sent_instance": None,
        "a2a_message_id": None, "held_scopes": None, "requested_scopes": None, "delegated_scopes": None,
        "outbound_credential": None, "received_at": None, "context": "present", "a2a_task_id": None,
        "a2a_context_id": None, "inbound_credential": None, "exchange": None, "removed_scopes": None,
        "added_scopes": None, "authority_changed": False, "claim": None, "claim_verdict": None,
    }  # fmt: skip


def new_step(trace_id: str, step_id: str) -> Row:
    return {
        "trace_id": trace_id, "step_id": step_id, "hop_id": None, "agent": None, "agent_seen": False, "tool": None,
        "operation": None, "resource_ref": None, "idempotency_key_hash": None, "required_scopes": [],
        "attempts": 0, "outbound_credential": None, "agent_attempts": [], "claim": None, "outcome": "unknown",
        "effect": "none", "verdict": "indeterminate", "duplicate_effect": False, "started_at": None,
        "started_seq": None, "started_instance": None,
    }  # fmt: skip


@dataclass
class RunRows:
    """Everything stored for one run, plus what this batch adds."""

    trace_id: str
    run: Row | None = None
    hops: dict[str, Row] = field(default_factory=dict)
    steps: dict[str, Row] = field(default_factory=dict)
    claims: list[Row] = field(default_factory=list)  # all claims of the run
    invocations: list[Row] = field(default_factory=list)  # all invocations of the run, evidence inlined
    new_claims: list[Row] = field(default_factory=list)
    new_invocations: list[Row] = field(default_factory=list)
    # (tool, operation) -> required scopes declared in the tool's manifest
    manifest_scopes: dict[tuple[str, str], list[str]] = field(default_factory=dict)

    def hop(self, hop_id: str) -> Row:
        return self.hops.setdefault(hop_id, new_hop(self.trace_id, hop_id))

    def step(self, step_id: str) -> Row:
        return self.steps.setdefault(step_id, new_step(self.trace_id, step_id))


# --- folding events ------------------------------------------------------------------------


def touch_run(rows: RunRows, event: Event, received_at: datetime) -> None:
    if rows.run is None:
        rows.run = new_run(rows.trace_id, event.occurred_at, received_at)
        return
    run = rows.run
    run["started_at"] = min(run["started_at"], event.occurred_at)
    run["ended_at"] = max(run["ended_at"] or event.occurred_at, event.occurred_at)
    run["last_ingest_at"] = max(run["last_ingest_at"], received_at)
    if run["state"] == "settled":
        # A late event re-opens the run; settlement runs again (backend-design §5).
        run.update(state="open", settled_at=None, status="running")


def apply_event(rows: RunRows, event: Event, received_at: datetime) -> None:
    touch_run(rows, event, received_at)
    match event:
        case RunStarted():
            _run_started(rows, event)
        case HopSent():
            _hop_sent(rows, event)
        case HopReceived():
            _hop_received(rows, event)
        case CredentialExchanged():
            if event.data.hop_id is not None:  # unlinked exchanges are matched at settlement
                d = event.data
                rows.hop(d.hop_id)["exchange"] = {
                    "method": d.method, "audience": d.audience, "subject_fp": d.subject_fp,
                    "requested_scopes": _scopes(d.requested_scopes), "granted_scopes": _scopes(d.granted_scopes),
                    "result_fp": d.result_fp, "at": iso(event.occurred_at),
                }  # fmt: skip
        case StepStarted():
            _step_started(rows, event)
        case StepFinished():
            _step_finished(rows, event)
        case ClaimReported():
            _claim(rows, event)
        case ToolReport():
            _tool_report(rows, event)


def _run_started(rows: RunRows, e: RunStarted) -> None:
    assert rows.run is not None
    rows.run.update(
        has_run_started=True,
        principal_ref=e.data.principal_ref,
        principal_alias=e.data.principal_alias,
        entry_operation=e.data.entry_operation,
        label=e.data.label or e.data.entry_operation,
        root_agent=e.emitter.name,
        root_span_id=e.span_id,
        root_credential=e.data.inbound_credential.model_dump(mode="json"),
    )


def _hop_sent(rows: RunRows, e: HopSent) -> None:
    hop = rows.hop(e.span_id)
    d = e.data
    hop.update(
        parent_span_id=e.parent_span_id,
        from_agent=e.emitter.name,
        chain=list(d.chain),
        protocol=d.protocol,
        sent_at=e.occurred_at,
        sent_seq=e.seq,
        sent_instance=e.emitter.instance_id,
        a2a_message_id=d.a2a.message_id if d.a2a else None,
        held_scopes=_scopes(d.held_scopes),
        requested_scopes=_scopes(d.requested_scopes),
        delegated_scopes=_scopes(d.delegated_scopes),
        outbound_credential={**d.credential.model_dump(mode="json"), "reported_kind": d.credential.kind},
    )
    if hop["received_at"] is None:
        hop["to_agent"] = d.to_agent
    if d.a2a and d.a2a.context_id and hop["a2a_context_id"] is None:
        hop["a2a_context_id"] = d.a2a.context_id


def _hop_received(rows: RunRows, e: HopReceived) -> None:
    hop = rows.hop(e.span_id)
    d = e.data
    hop.update(
        received_at=e.occurred_at,
        to_agent=e.emitter.name,
        context=d.context,
        inbound_credential=d.inbound_credential.model_dump(mode="json"),
    )
    if d.a2a is not None:
        hop["a2a_task_id"] = d.a2a.task_id
        if d.a2a.context_id is not None:
            hop["a2a_context_id"] = d.a2a.context_id  # the callee's server-assigned id wins
    if hop["sent_at"] is None:  # caller-side fields only until hop.sent arrives
        hop["from_agent"] = d.from_agent or "unknown"
        hop["chain"] = list(d.chain)
        hop["parent_span_id"] = e.parent_span_id
    if d.context == "missing":
        # An orphan run rooted at the callee (context-propagation §5).
        assert rows.run is not None
        rows.run["orphan"] = True  # root_agent is derived in derive_run, independent of arrival order


def _merge_attempt(step: Row, attempt: int, **values: Any) -> None:
    entries = {a["attempt"]: a for a in step["agent_attempts"]}
    entry = entries.setdefault(attempt, {"attempt": attempt, "started_at": None, "credential": None,
                                         "result": None, "http_status": None, "duration_ms": None})  # fmt: skip
    entry.update(values)
    step["agent_attempts"] = [entries[k] for k in sorted(entries)]


def _step_started(rows: RunRows, e: StepStarted) -> None:
    step = rows.step(e.span_id)
    d = e.data
    first_seen = not step["agent_seen"] or d.attempt <= min(
        (a["attempt"] for a in step["agent_attempts"] if a["started_at"] is not None), default=d.attempt
    )
    step.update(hop_id=e.parent_span_id, agent=e.emitter.name, agent_seen=True, tool=d.tool, operation=d.operation)
    _merge_attempt(step, d.attempt, started_at=iso(e.occurred_at), credential=d.credential.model_dump(mode="json"))
    if first_seen:  # values of the lowest attempt
        step.update(
            resource_ref=d.resource_ref,
            idempotency_key_hash=d.idempotency_key_hash,
            outbound_credential={**d.credential.model_dump(mode="json"), "reported_kind": d.credential.kind},
            started_at=e.occurred_at,
            started_seq=e.seq,
            started_instance=e.emitter.instance_id,
        )


def _step_finished(rows: RunRows, e: StepFinished) -> None:
    step = rows.step(e.span_id)
    if step["hop_id"] is None:
        step["hop_id"] = e.parent_span_id
    if not step["agent_seen"]:
        step["agent"] = e.emitter.name
    d = e.data
    _merge_attempt(step, d.attempt, result=d.result, http_status=d.http_status, duration_ms=d.duration_ms)


def _claim(rows: RunRows, e: ClaimReported) -> None:
    d = e.data
    if d.subject.type == "hop":
        rows.hop(d.subject.id)
    elif d.subject.type == "step":
        rows.step(d.subject.id)
    claim = {
        "event_id": e.event_id, "trace_id": rows.trace_id, "subject_type": d.subject.type,
        "subject_id": d.subject.id, "agent": e.emitter.name, "status": d.status, "reason_code": d.reason_code,
        "claimed_effects": [c.model_dump(mode="json") for c in d.claimed_effects],
        "reported_at": e.occurred_at, "emitter_instance": e.emitter.instance_id, "seq": e.seq,
    }  # fmt: skip
    rows.claims.append(claim)
    rows.new_claims.append(claim)


def invocation_row(e: ToolReport) -> Row:
    d = e.data
    return {
        "tool": e.emitter.name, "invocation_id": d.invocation_id, "event_id": e.event_id, "trace_id": e.trace_id,
        "step_id": d.step_id, "attempt": d.attempt, "operation": d.operation, "caller_agent": d.caller.agent,
        "caller_chain": list(d.caller.chain), "context": d.context, "credential": d.credential.model_dump(mode="json"),
        "received_at": d.received_at, "reported_at": e.occurred_at, "decision_result": d.decision.result,
        "decision_reason_code": d.decision.reason_code, "required_scopes": _scopes(d.decision.required_scopes),
        "missing_scopes": _scopes(d.decision.missing_scopes), "outcome": d.outcome,
        "idempotency_key_hash": d.idempotency.key_hash, "idempotency_replayed": d.idempotency.replayed,
        "duration_ms": d.duration_ms, "effect_kind": d.effect.kind, "effect_resource_ref": d.effect.resource_ref,
        "version_before": d.effect.version_before, "version_after": d.effect.version_after,
        "digest_after": d.effect.digest_after,
    }  # fmt: skip


def _tool_report(rows: RunRows, e: ToolReport) -> None:
    d = e.data
    assert d.step_id is not None  # linked reports only; unlinked ones never reach a run
    step = rows.step(d.step_id)
    if not step["agent_seen"]:
        step.update(tool=e.emitter.name, operation=d.operation)
        if step["agent"] is None:
            step["agent"] = d.caller.agent
    if any(i["tool"] == e.emitter.name and i["invocation_id"] == d.invocation_id for i in rows.invocations):
        return  # the same invocation reported again under a new event id
    inv = invocation_row(e)
    rows.invocations.append(inv)
    rows.new_invocations.append(inv)


# --- derived fields ------------------------------------------------------------------------


def latest_claim(claims: Iterable[Row]) -> Row | None:
    """The latest claim: per emitter instance by `seq`, then across instances by time, ties by event id."""
    per_instance: dict[str, Row] = {}
    for c in claims:
        best = per_instance.get(c["emitter_instance"])
        if best is None or (c["seq"], c["reported_at"], str(c["event_id"])) > (
            best["seq"],
            best["reported_at"],
            str(best["event_id"]),
        ):
            per_instance[c["emitter_instance"]] = c
    return max(per_instance.values(), key=lambda c: (c["reported_at"], str(c["event_id"])), default=None)


def _inv_order(inv: Row) -> tuple:
    return (inv["attempt"], inv["received_at"], inv["invocation_id"])


def _caller_inbound(rows: RunRows, hop: Row) -> dict | None:
    """The credential the caller held: its own inbound hop's, or the run's root credential."""
    parent = hop["parent_span_id"]
    if parent is None:
        return None
    if parent in rows.hops:
        return rows.hops[parent]["inbound_credential"]
    if rows.run is not None and parent == rows.run["root_span_id"]:
        return rows.run["root_credential"]
    return None


def derive_hop(rows: RunRows, hop: Row) -> None:
    held, delegated = hop["held_scopes"], hop["delegated_scopes"]
    if held is None or delegated is None:
        hop["removed_scopes"] = hop["added_scopes"] = None
    else:
        hop["removed_scopes"] = sorted(set(held) - set(delegated))
        hop["added_scopes"] = sorted(set(delegated) - set(held))

    outbound = hop["outbound_credential"]
    inbound = _caller_inbound(rows, hop)
    if outbound is not None:
        kind = outbound.get("reported_kind", outbound["kind"])
        # Server-confirmed forwarding (domain-model §6): the caller passed on the very token it
        # received, and the receiver is not in that token's audience.
        if (
            inbound is not None
            and outbound["fp"] == inbound["fp"]
            and hop["to_agent"] not in (inbound.get("aud") or [])
        ):
            kind = "forwarded"
        hop["outbound_credential"] = {**outbound, "kind": kind}

    kind_changed = (
        outbound is not None
        and inbound is not None
        and inbound.get("kind") not in (None, "unknown")
        and hop["outbound_credential"]["kind"] != inbound["kind"]
    )
    hop["authority_changed"] = bool(hop["removed_scopes"] or hop["added_scopes"] or kind_changed)

    claim = latest_claim(c for c in rows.claims if c["subject_type"] == "hop" and c["subject_id"] == hop["hop_id"])
    hop["claim"] = claim["status"] if claim else None


def derive_step(rows: RunRows, step: Row) -> None:
    cred = step["outbound_credential"]
    if cred is not None:  # settlement may have marked it `shared`; start again from the SDK's report
        step["outbound_credential"] = {**cred, "kind": cred.get("reported_kind", cred["kind"])}
    invs = sorted((i for i in rows.invocations if i["step_id"] == step["step_id"]), key=_inv_order)
    succeeded = [i for i in invs if i["outcome"] == "succeeded"]
    step["outcome"] = "succeeded" if succeeded else (invs[-1]["outcome"] if invs else "unknown")
    changed = [i for i in succeeded if i["effect_kind"] != "none"]
    effect_inv = changed[-1] if changed else None
    step["effect"] = effect_inv["effect_kind"] if effect_inv else "none"

    # The tool's own report wins over the manifest (backend-design §4).
    if invs and invs[-1]["required_scopes"] is not None:
        step["required_scopes"] = list(invs[-1]["required_scopes"])
    elif step["tool"] and step["operation"]:
        step["required_scopes"] = list(rows.manifest_scopes.get((step["tool"], step["operation"]), []))
    agent_attempts = max((a["attempt"] for a in step["agent_attempts"]), default=0)
    step["attempts"] = max(agent_attempts, max((i["attempt"] for i in invs), default=0))

    claim = latest_claim(c for c in rows.claims if c["subject_type"] == "step" and c["subject_id"] == step["step_id"])
    step["claim"] = claim["status"] if claim else None
    claimed = [ClaimedEffect(c["tool"], c["operation"], c.get("resource_ref")) for c in (claim or {}).get(
        "claimed_effects", [])]  # fmt: skip
    # Resource comparison uses the invocation that produced `effect`, else the latest succeeded one.
    evidence = effect_inv or (succeeded[-1] if succeeded else None)
    effect = ToolEffect(evidence["effect_kind"], evidence["effect_resource_ref"]) if evidence else None
    step["verdict"] = step_verdict(step["claim"], step["outcome"], claimed, effect, step["tool"], step["operation"])


def _longest_chain(hops: Iterable[Row]) -> list[str]:
    candidates = [h for h in hops if h["chain"]]
    if not candidates:
        return []
    far_future = datetime.max.replace(tzinfo=None)

    def key(h: Row) -> tuple:
        sent = h["sent_at"].replace(tzinfo=None) if h["sent_at"] else far_future
        return (-len(h["chain"]), sent, h["hop_id"])

    return list(min(candidates, key=key)["chain"])


def derive_run(rows: RunRows) -> None:
    run = rows.run
    assert run is not None
    for hop in rows.hops.values():
        derive_hop(rows, hop)
    for step in rows.steps.values():
        derive_step(rows, step)

    if not run["has_run_started"]:
        missing = [h for h in rows.hops.values() if h["context"] == "missing" and h["received_at"] is not None]
        if missing:
            run["root_agent"] = min(missing, key=lambda h: (h["received_at"], h["hop_id"]))["to_agent"]
    visible = [s for s in rows.steps.values() if s["tool"] is not None]
    run["chain"] = _longest_chain(rows.hops.values()) or ([run["root_agent"]] if run["root_agent"] else [])
    run["tools"] = sorted({s["tool"] for s in visible})
    agents = {run["root_agent"]} | {s["agent"] for s in visible}
    for hop in rows.hops.values():
        agents |= {hop["from_agent"], hop["to_agent"]}
    run["agents"] = sorted(a for a in agents if a and a != "unknown")
    run["steps_total"] = len(visible)
    for verdict in ("verified", "contradicted", "unverified", "indeterminate"):
        run[f"steps_{verdict}"] = sum(1 for s in visible if s["verdict"] == verdict)
    claim = latest_claim(c for c in rows.claims if c["subject_type"] == "run")
    run["root_claim"] = claim["status"] if claim else None
