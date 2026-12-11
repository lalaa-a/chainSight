"""Run, hop and step detail (query-api §5 to §7). Explicit reads by (project_id, trace_id)."""

import json
import uuid
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from . import order
from .models import (
    A2a,
    AgentAttempt,
    ChainNode,
    Claim,
    ClaimedEffect,
    CredentialView,
    Downstream,
    Exchange,
    Finding,
    FindingSubject,
    HopDetail,
    HopSummary,
    Idempotency,
    Invocation,
    InvocationDecision,
    InvocationEffect,
    RunDetail,
    RunDetailRun,
    StepDetail,
    StepSummary,
    TelemetryGap,
)  # fmt: skip
from .runs import flagged_hops, get_run_row, iso, run_summary

Row = dict[str, Any]
# Worst first (query-api §5, Proposed order).
VERDICT_ORDER = ("contradicted", "unverified", "indeterminate", "verified")
_UNKNOWN_CREDENTIAL = {"fp": "", "kind": "unknown", "scopes": [], "scope_source": "unknown", "aud": [],
                       "act_chain": [], "expires_at": None, "salt_epoch": 1}  # fmt: skip


def _json(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else value


def credential(value: dict | None) -> CredentialView:
    c = {**_UNKNOWN_CREDENTIAL, **(_json(value) or {})}
    return CredentialView(fp=c["fp"], kind=c["kind"], scopes=list(c["scopes"] or []), scope_source=c["scope_source"],
                          aud=list(c["aud"] or []), act_chain=list(c["act_chain"] or []), expires_at=c["expires_at"],
                          salt_epoch=c["salt_epoch"])  # fmt: skip


def worst(verdicts: Iterable[str]) -> str | None:
    seen = set(verdicts)
    return next((v for v in VERDICT_ORDER if v in seen), None)


@dataclass
class Loaded:
    run: Any
    hops: dict[str, Row]
    steps: dict[str, Row]
    claims: list[Row]
    invocations: dict[str, list[Row]]  # step_id -> invocations by (attempt, received_at)
    findings: list[Row]
    children: dict[str, list[tuple[Any, str, str]]] = field(default_factory=lambda: defaultdict(list))

    def latest_claim(self, subject_type: str, subject_id: str) -> Row | None:
        """Per emitter instance by seq, then across instances by (reported_at, event_id) (backend-design §4)."""
        per: dict[str, Row] = {}
        for c in self.claims:
            if c["subject_type"] == subject_type and c["subject_id"] == subject_id:
                best = per.get(c["emitter_instance"])
                if best is None or (c["seq"], c["reported_at"], str(c["event_id"])) > (
                        best["seq"], best["reported_at"], str(best["event_id"])):  # fmt: skip
                    per[c["emitter_instance"]] = c
        return max(per.values(), key=lambda c: (c["reported_at"], str(c["event_id"])), default=None)

    def finding_ids(self, subject_type: str, subject_id: str) -> list[str]:
        return [f["finding_id"] for f in self.findings
                if f["subject_type"] == subject_type and f["subject_id"] == subject_id]  # fmt: skip


async def load(conn: AsyncConnection, project_id: uuid.UUID, trace_id: str) -> Loaded | None:
    run = await get_run_row(conn, project_id, trace_id)
    if run is None:
        return None
    p = {"p": project_id, "t": trace_id}

    async def rows(sql: str) -> list[Row]:
        return [dict(m) for m in (await conn.execute(text(sql), p)).mappings()]

    hops = {h["hop_id"]: h for h in await rows(
        "SELECT * FROM hops WHERE project_id = :p AND trace_id = :t "
        "AND (sent_at IS NOT NULL OR received_at IS NOT NULL)")}  # fmt: skip
    steps = {s["step_id"]: s for s in await rows(
        "SELECT * FROM steps WHERE project_id = :p AND trace_id = :t AND tool IS NOT NULL")}  # fmt: skip
    claims = await rows("SELECT * FROM claims WHERE project_id = :p AND trace_id = :t ORDER BY reported_at, event_id")
    invocations: dict[str, list[Row]] = defaultdict(list)
    for i in await rows(
        "SELECT i.*, e.effect_kind, e.resource_ref AS effect_resource_ref, e.version_before, e.version_after, "
        "e.digest_after FROM invocations i JOIN evidence e USING (project_id, tool, invocation_id) "
        "WHERE i.project_id = :p AND i.trace_id = :t ORDER BY i.attempt, i.received_at, i.invocation_id"
    ):
        invocations[i["step_id"]].append(i)
    findings = await rows(
        "SELECT * FROM findings WHERE project_id = :p AND trace_id = :t AND scope = 'run' "
        "ORDER BY CASE severity WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END, finding_row_id"
    )
    loaded = Loaded(run, hops, steps, claims, invocations, findings)
    for h in hops.values():
        loaded.children[h["parent_span_id"] or ""].append((h["sent_at"] or h["received_at"], "hop", h["hop_id"]))
    for s in steps.values():
        loaded.children[s["hop_id"] or ""].append((s["started_at"] or _first_seen(loaded, s), "step", s["step_id"]))
    return loaded


def _first_seen(loaded: Loaded, step: Row) -> datetime:
    invs = loaded.invocations.get(step["step_id"]) or []
    return invs[0]["received_at"] if invs else datetime.max.replace(tzinfo=UTC)


def causal_order(loaded: Loaded) -> tuple[list[str], list[str]]:
    """Hop ids and step ids in causal order (query-api §5)."""
    nodes = [(node, parent or None, at, kind) for parent, items in loaded.children.items()
             for at, kind, node in items]  # fmt: skip
    ordered = order.causal_order(nodes, loaded.run.root_span_id)
    return [i for k, i in ordered if k == "hop"], [i for k, i in ordered if k == "step"]


def subtree_steps(loaded: Loaded, span: str) -> list[Row]:
    out: list[Row] = []
    stack, seen = [span], set()
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        for _, kind, node in loaded.children.get(current, []):
            if kind == "step":
                out.append(loaded.steps[node])
            else:
                stack.append(node)
    return out


def claim_model(c: Row) -> Claim:
    return Claim(subject=c["subject_type"], subject_id=c["subject_id"], agent=c["agent"], status=c["status"],
                 reason_code=c["reason_code"],
                 claimed_effects=[ClaimedEffect(tool=e["tool"], operation=e["operation"],
                                                resource_ref=e.get("resource_ref"))
                                  for e in _json(c["claimed_effects"])],
                 reported_at=iso(c["reported_at"]) or "", event_id=str(c["event_id"]))  # fmt: skip


def hop_summary(loaded: Loaded, h: Row) -> HopSummary:
    claim = loaded.latest_claim("hop", h["hop_id"])
    return HopSummary(
        hop_id=h["hop_id"], parent_span_id=h["parent_span_id"], from_agent=h["from_agent"] or "unknown",
        to_agent=h["to_agent"] or "unknown", chain=list(h["chain"]),
        sent_at=iso(h["sent_at"] or h["received_at"]) or "", received_at=iso(h["received_at"]),
        held_scopes=list(h["held_scopes"] or []), requested_scopes=list(h["requested_scopes"] or []),
        delegated_scopes=list(h["delegated_scopes"] or []), removed_scopes=list(h["removed_scopes"] or []),
        added_scopes=list(h["added_scopes"] or []),
        credential=credential(h["outbound_credential"] or h["inbound_credential"]), context=h["context"],
        authority_changed=h["authority_changed"], claim=claim["status"] if claim else None,
        claim_verdict=worst(s["verdict"] for s in subtree_steps(loaded, h["hop_id"])),
        finding_ids=loaded.finding_ids("hop", h["hop_id"]),
    )  # fmt: skip


def step_summary(loaded: Loaded, s: Row) -> StepSummary:
    invs = loaded.invocations.get(s["step_id"]) or []
    ids = loaded.finding_ids("step", s["step_id"])
    duplicate = s["duplicate_effect"] or any(
        f["code"] == "duplicate_effect" for f in loaded.findings if f["finding_id"] in ids
    )
    return StepSummary(
        step_id=s["step_id"], hop_id=s["hop_id"], agent=s["agent"] or "unknown", tool=s["tool"],
        operation=s["operation"], resource_ref=s["resource_ref"], required_scopes=list(s["required_scopes"]),
        attempts=s["attempts"], claim=s["claim"], outcome=s["outcome"], effect=s["effect"],
        version_before=invs[0]["version_before"] if invs else None,
        version_after=invs[-1]["version_after"] if invs else None, verdict=s["verdict"],
        duplicate_effect=duplicate, started_at=iso(s["started_at"] or _first_seen(loaded, s)) or "",
        finding_ids=ids,
    )  # fmt: skip


def finding_model(f: Row) -> Finding:
    return Finding(finding_id=f["finding_id"], rule=f["rule"], code=f["code"], severity=f["severity"],
                   subject=FindingSubject(type=f["subject_type"], id=f["subject_id"]), scopes=list(f["scopes"]),
                   agents=list(f["agents"]), title=f["title"], explanation=f["explanation"],
                   suggested_fix=f["suggested_fix"], evidence_event_ids=[str(e) for e in f["evidence_event_ids"]],
                   ruleset_version=f["ruleset_version"])  # fmt: skip


def nodes(loaded: Loaded, hop_order: list[str], step_order: list[str]) -> list[ChainNode]:
    run = loaded.run
    out: list[ChainNode] = []
    if run.principal_ref:
        out.append(ChainNode(id="principal", kind="principal", name=run.principal_alias or run.principal_ref,
                             claim=None, claim_verdict=None, credential_kinds=[]))  # fmt: skip
    agents: list[str] = [run.root_agent] if run.root_agent else []
    for hop_id in hop_order:
        h = loaded.hops[hop_id]
        agents += [h["from_agent"], h["to_agent"]]
    agents += [loaded.steps[s]["agent"] for s in step_order]
    agents = [a for a in dict.fromkeys(agents) if a and a != "unknown"]
    kinds: dict[str, list[str]] = defaultdict(list)
    for h in loaded.hops.values():
        if h["outbound_credential"]:
            kinds[h["from_agent"]].append(_json(h["outbound_credential"])["kind"])
    for s in loaded.steps.values():
        if s["outbound_credential"]:
            kind = _json(s["outbound_credential"])["kind"]
            kinds[s["agent"]].append(kind)
            kinds[f"tool:{s['tool']}"].append(kind)
    for agent in agents:
        if agent == run.root_agent:
            claim = run.root_claim
            spans = [run.root_span_id or ""] + [h for h in loaded.hops if loaded.hops[h]["to_agent"] == agent]
        else:
            inbound = [h for h in hop_order if loaded.hops[h]["to_agent"] == agent]
            latest = [c for h in inbound if (c := loaded.latest_claim("hop", h))]
            claim = latest[-1]["status"] if latest else None
            spans = inbound
        verdicts = [s["verdict"] for span in spans for s in subtree_steps(loaded, span)]
        verdicts += [s["verdict"] for s in loaded.steps.values() if s["agent"] == agent]
        out.append(ChainNode(id=agent, kind="agent", name=agent, claim=claim, claim_verdict=worst(verdicts),
                             credential_kinds=sorted(set(kinds.get(agent, [])))))  # fmt: skip
    for tool in dict.fromkeys(loaded.steps[s]["tool"] for s in step_order):
        out.append(ChainNode(id=tool, kind="tool", name=tool, claim=None,
                             claim_verdict=worst(s["verdict"] for s in loaded.steps.values() if s["tool"] == tool),
                             credential_kinds=sorted(set(kinds.get(f"tool:{tool}", [])))))  # fmt: skip
    return out


_GAPS = text("""
SELECT emitter_name, sum(dropped) AS dropped FROM emitter_stats
WHERE project_id = :p AND dropped > 0 AND emitter_name = ANY(CAST(:names AS text[]))
  AND bucket >= date_trunc('minute', CAST(:since AS timestamptz)) AND bucket <= :until
GROUP BY emitter_name ORDER BY emitter_name
""")


async def run_detail(conn: AsyncConnection, project_id: uuid.UUID, trace_id: str) -> RunDetail | None:
    loaded = await load(conn, project_id, trace_id)
    return None if loaded is None else await run_detail_of(conn, project_id, loaded)


async def run_detail_of(conn: AsyncConnection, project_id: uuid.UUID, loaded: Loaded) -> RunDetail:
    run = loaded.run
    trace_id = run.trace_id
    hop_order, step_order = causal_order(loaded)
    names = sorted({run.root_agent, *loaded.run.chain, *run.tools} - {None})
    gaps = [TelemetryGap(emitter=g.emitter_name, dropped=g.dropped) for g in await conn.execute(_GAPS, {
        "p": project_id, "names": names, "since": run.started_at,
        # Settlement counts drops up to the moment it ran (jobs/settle.py), and drops are often reported only
        # when ingest returns, after the run's last event: so the window ends at settled_at, not ended_at.
        "until": (run.settled_at if run.state == "settled" else None) or datetime.now(UTC)})]  # fmt: skip
    summary = run_summary(run, (await flagged_hops(conn, project_id, [trace_id])).get(trace_id))
    sentence = (run.summary or "") if run.state == "settled" else "Run in progress."
    return RunDetail(
        run=RunDetailRun(**summary.model_dump(), ruleset_version=run.ruleset_version or "", telemetry_gaps=gaps),
        summary=sentence,
        nodes=nodes(loaded, hop_order, step_order),
        hops=[hop_summary(loaded, loaded.hops[h]) for h in hop_order],
        steps=[step_summary(loaded, loaded.steps[s]) for s in step_order],
        findings=[finding_model(f) for f in loaded.findings],
        claims=[claim_model(c) for c in loaded.claims if c["subject_type"] in ("run", "hop")],
    )


async def hop_detail(conn: AsyncConnection, project_id: uuid.UUID, trace_id: str, hop_id: str) -> HopDetail | None:
    loaded = await load(conn, project_id, trace_id)
    if loaded is None or hop_id not in loaded.hops:
        return None
    return hop_detail_of(loaded, hop_id)


def hop_detail_of(loaded: Loaded, hop_id: str) -> HopDetail:
    h = loaded.hops[hop_id]
    x = _json(h["exchange"])
    downstream = []
    for s in subtree_steps(loaded, hop_id):
        invs = loaded.invocations.get(s["step_id"]) or []
        last = invs[-1] if invs else None
        downstream.append(Downstream(step_id=s["step_id"], tool=s["tool"], operation=s["operation"],
                                     required_scopes=list(s["required_scopes"]),
                                     decision=last["decision_result"] if last else None,
                                     missing_scopes=list(last["missing_scopes"]) if last else []))  # fmt: skip
    claim = loaded.latest_claim("hop", hop_id)
    return HopDetail(
        **hop_summary(loaded, h).model_dump(),
        inbound_credential=credential(h["inbound_credential"]) if h["inbound_credential"] else None,
        exchange=Exchange(method=x["method"], requested_scopes=x["requested_scopes"] or [],
                          granted_scopes=x["granted_scopes"] or [], subject_fp=x["subject_fp"],
                          result_fp=x["result_fp"], at=x["at"]) if x else None,
        a2a=A2a(task_id=h["a2a_task_id"], context_id=h["a2a_context_id"], message_id=h["a2a_message_id"]),
        downstream=sorted(downstream, key=lambda d: d.step_id),
        claimed_effects=claim_model(claim).claimed_effects if claim else [],
    )  # fmt: skip


def explanation(claim: str | None, reason: str | None, outcome: str, invs: list[Row]) -> str:
    """One sentence, `<claim>, <tool>, <record>.` (ui-spec §7 copy pattern; commas so it reads as a sentence).

    e.g. "Claimed done, verified denied, record unchanged."
    """
    unsure = f"Agent unsure ({reason})" if reason else "Agent unsure"
    said = {"completed": "Claimed done", "failed": "Claimed failed", "running": "Still running",
            "indeterminate": unsure}.get(claim or "", "No claim")  # fmt: skip
    tool = {"succeeded": "verified done", "denied": "verified denied", "failed": "verified failed"}.get(
        outcome, "no tool record"
    )
    # A replayed call changed nothing (the tool de-duplicated it), as in F5 and the sample data.
    committed = [
        i for i in invs if i["effect_kind"] != "none" and i["outcome"] == "succeeded" and not i["idempotency_replayed"]
    ]
    if outcome == "unknown":
        record = "record state unknown"
    elif not committed:
        record = "record unchanged"
    else:
        times = {1: "", 2: " twice"}.get(len(committed), f" {len(committed)} times")
        vb, va = committed[0]["version_before"], committed[-1]["version_after"]
        record = f"record changed{times}" + (f" (v{vb} → v{va})" if vb is not None and va is not None else "")
    return f"{said}, {tool}, {record}."


async def step_detail(conn: AsyncConnection, project_id: uuid.UUID, trace_id: str, step_id: str) -> StepDetail | None:
    loaded = await load(conn, project_id, trace_id)
    if loaded is None or step_id not in loaded.steps:
        return None
    return step_detail_of(loaded, step_id)


def step_detail_of(loaded: Loaded, step_id: str) -> StepDetail:
    s = loaded.steps[step_id]
    invs = loaded.invocations.get(step_id) or []
    attempts = [AgentAttempt(attempt=a["attempt"], started_at=a["started_at"], credential=credential(a["credential"]),
                             result=a["result"])
                for a in _json(s["agent_attempts"]) if a.get("started_at") and a.get("result")]  # fmt: skip
    claims = [claim_model(c) for c in loaded.claims if c["subject_type"] == "step" and c["subject_id"] == step_id]
    latest = loaded.latest_claim("step", step_id)  # the claim that set s["claim"]
    reason = latest["reason_code"] if latest else None
    return StepDetail(
        **step_summary(loaded, s).model_dump(),
        claims=claims,
        agent_attempts=attempts,
        invocations=[Invocation(
            invocation_id=i["invocation_id"], attempt=i["attempt"], received_at=iso(i["received_at"]) or "",
            context=i["context"], credential=credential(i["credential"]),
            decision=InvocationDecision(result=i["decision_result"], reason_code=i["decision_reason_code"],
                                        required_scopes=list(i["required_scopes"]),
                                        missing_scopes=list(i["missing_scopes"])),
            outcome=i["outcome"],
            effect=InvocationEffect(kind=i["effect_kind"], resource_ref=i["effect_resource_ref"],
                                    version_before=i["version_before"], version_after=i["version_after"],
                                    digest_after=i["digest_after"]),
            idempotency=Idempotency(key_hash=i["idempotency_key_hash"], replayed=i["idempotency_replayed"]),
            event_id=str(i["event_id"])) for i in invs],
        explanation=explanation(s["claim"], reason, s["outcome"], invs),
    )  # fmt: skip
