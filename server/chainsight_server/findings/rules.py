"""Rules F1 to F5 (findings-rules §5). Pure functions of a RunGraph: no I/O, clock or randomness."""

import hashlib
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from fnmatch import fnmatchcase

from .graph import Credential, Hop, Invocation, ProjectRules, RunGraph, Step

SEVERITY_RANK = {"high": 0, "medium": 1, "low": 2}


@dataclass(frozen=True, slots=True)
class Finding:
    finding_id: str
    rule: str
    code: str
    severity: str
    subject_type: str  # hop | step | agent | run
    subject_id: str
    title: str
    explanation: str
    suggested_fix: str
    evidence_event_ids: tuple[str, ...]
    scopes: tuple[str, ...] = ()  # F1 the lost scope, F3 the unused scopes
    agents: tuple[str, ...] = ()  # agents involved (F2 names both)


def finding_id(rule: str, code: str, subject_type: str, subject_id: str, key: str) -> str:
    """`fnd_` + 12 hex of sha256(rule|code|subject.type|subject.id|key) (findings-rules §3)."""
    digest = hashlib.sha256(f"{rule}|{code}|{subject_type}|{subject_id}|{key}".encode()).hexdigest()
    return "fnd_" + digest[:12]


def _finding(rule: str, code: str, severity: str, subject: tuple[str, str], key: str, title: str,
             explanation: str, fix: str, evidence: Iterable[str], *, scopes: Iterable[str] = (),
             agents: Iterable[str] = ()) -> Finding:  # fmt: skip
    ids = tuple(sorted(set(evidence)))
    return Finding(finding_id(rule, code, subject[0], subject[1], key), rule, code, severity, subject[0], subject[1],
                   title, explanation, fix, ids,
                   tuple(scopes), tuple(dict.fromkeys(a for a in agents if a)))  # fmt: skip


# --- shared definitions (findings-rules §4) --------------------------------------------------


def held(scope: str, scopes: Iterable[str] | None) -> bool:
    """Exact match, or a held `prefix:*` covering the scope."""
    return any(h == scope or (h.endswith(":*") and scope.startswith(h[:-1])) for h in scopes or ())


def sensitive(scope: str, rules: ProjectRules) -> bool:
    return any(fnmatchcase(scope, pattern) for pattern in rules.sensitive_scopes)


def _scopes_text(scopes: Iterable[str]) -> str:
    return " ".join(sorted(scopes)) or "nothing"


class _Index:
    def __init__(self, graph: RunGraph) -> None:
        self.graph = graph
        self.hops = {h.hop_id: h for h in graph.hops}

    def path(self, step: Step) -> list[Hop]:
        """P(s): hops from the root agent down to the step's caller, in causal order."""
        out: list[Hop] = []
        seen: set[str] = set()
        current = self.hops.get(step.hop_id or "")
        while current is not None and current.hop_id not in seen:
            seen.add(current.hop_id)
            out.append(current)
            current = self.hops.get(current.parent_span_id or "")
        return out[::-1]

    def caller_inbound(self, hop: Hop) -> Credential | None:
        parent = self.hops.get(hop.parent_span_id or "")
        if parent is not None:
            return parent.inbound
        if hop.parent_span_id is not None and hop.parent_span_id == self.graph.root_span_id:
            return self.graph.root_credential
        return None

    def steps_under(self, hop: Hop) -> list[Step]:
        return [s for s in self.graph.steps if hop in self.path(s)]


def _step_evidence(step: Step) -> list[str]:
    return [*step.event_ids, *(i.event_id for i in step.invocations)]


def _resource(step: Step) -> str:
    for inv in step.invocations:
        if inv.resource_ref:
            return inv.resource_ref
    return step.resource_ref or step.operation


# --- F1 authority_lost -------------------------------------------------------------------------


def _f1_severity(step: Step, scope: str) -> str:
    if any(i.outcome == "denied" and scope in i.missing_scopes for i in step.invocations):
        return "high"
    if step.outcome == "succeeded":
        return "low"
    return "medium"  # no tool record, or denied/failed for another reason


def f1(graph: RunGraph, ix: _Index) -> list[Finding]:
    found: dict[tuple[str, str, str], Finding] = {}
    for step in graph.steps:
        if step.credential is None or step.credential.scope_source == "unknown":
            continue  # never reported what it sent, or an opaque credential whose scopes are unknown
        for scope in step.required_scopes:
            if held(scope, step.credential.scopes):
                continue
            path = ix.path(step)
            if any(h.context == "missing" for h in path):
                broken = [h for h in path if h.context == "missing"][-1]
                path = path[: path.index(broken)]
            lost = next((h for h in path if held(scope, h.held_scopes) and not held(scope, h.delegated_scopes)), None)
            severity = _f1_severity(step, scope)
            outcome = {"high": f"and {step.tool} denied it", "low": f"and {step.tool} allowed it anyway",
                       "medium": "and no tool record shows what happened"}[severity]  # fmt: skip
            if lost is not None:
                to = lost.to_agent or "unknown"
                via = ""
                if lost.exchange is not None:
                    via = (f" (token exchange requested {_scopes_text(lost.exchange.requested_scopes)}, granted "
                           f"{_scopes_text(lost.exchange.granted_scopes)})")  # fmt: skip
                explanation = (f"{lost.from_agent} held {scope}, but the credential it passed to {to} did not "
                               f"include it{via}. {step.agent} then called {step.operation}, which needs {scope}, "
                               f"{outcome}.")  # fmt: skip
                if lost.exchange is not None:
                    fix = (
                        f"Check the token-exchange policy for audience {lost.exchange.audience}: it must grant {scope}."
                    )
                else:
                    fix = f"Check the delegation code at {lost.from_agent} → {to}: it must pass {scope} on."

                f = _finding("F1", "authority_lost", severity, ("hop", lost.hop_id), scope,
                             f"{scope} was removed at {lost.from_agent} → {to}", explanation, fix,
                             [*lost.event_ids, *_step_evidence(step)],
                             scopes=(scope,), agents=(lost.from_agent, to))  # fmt: skip
            elif graph.root_credential is not None and not held(scope, graph.root_credential.scopes):
                root = graph.root_agent or "the root agent"
                f = _finding("F1", "authority_lost", severity, ("run", graph.trace_id), scope,
                             f"{scope} was never granted to {root}",
                             f"{step.operation} needs {scope}, but the credential {root} started the run with did "
                             f"not include it. {step.agent} called it {outcome}.",
                             f"Grant {scope} to the user or client that starts this workflow, or stop calling "
                             f"{step.operation} from it.",
                             [*graph.root_event_ids, *_step_evidence(step)],
                             scopes=(scope,), agents=(graph.root_agent or '',))  # fmt: skip
            else:
                continue
            # Dedupe on (subject, key): keep the most severe, with the evidence of all.
            key = (f.subject_type, f.subject_id, scope)
            previous = found.get(key)
            if previous is not None:
                keep = f if SEVERITY_RANK[f.severity] < SEVERITY_RANK[previous.severity] else previous
                f = replace(keep, evidence_event_ids=tuple(sorted({*f.evidence_event_ids,
                                                                   *previous.evidence_event_ids})))  # fmt: skip
            found[key] = f
    return list(found.values())


# --- F2 credential_forwarded, credential_shared ------------------------------------------------


def _own_users(graph: RunGraph, ix: _Index) -> dict[str, dict[str, list[str]]]:
    """fp -> agent -> evidence event ids, for credentials agents used as their own."""
    users: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for hop in graph.hops:
        if hop.outbound is not None and hop.outbound.kind in ("own", "shared"):
            users[hop.outbound.fp][hop.from_agent].extend(hop.event_ids)
    for step in graph.steps:
        if step.credential is not None and step.credential.kind in ("own", "shared"):
            users[step.credential.fp][step.agent].extend(step.event_ids)
    return users


def f2(graph: RunGraph, ix: _Index) -> list[Finding]:
    out = []
    for hop in graph.hops:
        inbound = ix.caller_inbound(hop)
        out_cred = hop.outbound
        if (out_cred is None or inbound is None or out_cred.fp != inbound.fp or hop.to_agent is None
                or hop.to_agent in out_cred.aud):  # fmt: skip
            continue
        x, y = hop.from_agent, hop.to_agent
        aud = f" The token's audience ({', '.join(out_cred.aud)}) does not name {y}." if out_cred.aud else ""
        out.append(_finding(
            "F2", "credential_forwarded", "high", ("hop", hop.hop_id), out_cred.fp,
            f"{x} and {y} used the same credential",
            f"{x} passed the credential it received on to {y} unchanged. {y} can now use "
            f"{_scopes_text(out_cred.scopes)}.{aud}",
            f"Exchange the token for one scoped to {y}'s task (RFC 8693) instead of forwarding it. MCP security "
            "guidance forbids token passthrough.",
            hop.event_ids, agents=(x, y)))  # fmt: skip
    for fp, agents in sorted(_own_users(graph, ix).items()):
        if len(agents) < 2:
            continue
        for x in sorted(agents):  # one finding per agent, so each agent's page shows it
            others = " and ".join(a for a in sorted(agents) if a != x)
            out.append(_finding(
                "F2", "credential_shared", "medium", ("agent", x), fp,
                f"{x} and {others} share one credential",
                f"{x} and {others} used credential {fp} as their own, so the tool cannot tell them apart.",
                "Give each agent its own credential so the tool can tell them apart.",
                [e for ids in agents.values() for e in ids], agents=sorted(agents)))  # fmt: skip
    return out


# --- F3 excess_privilege (run level) -----------------------------------------------------------


def _agent_credentials(graph: RunGraph) -> dict[str, list[tuple[Credential, list[str]]]]:
    """Credentials each agent held in the run, except the user credential of the root agent."""
    out: dict[str, list[tuple[Credential, list[str]]]] = defaultdict(list)
    for hop in graph.hops:
        if hop.to_agent and hop.to_agent != "unknown":
            cred = hop.outbound or hop.inbound
            if cred is not None:
                out[hop.to_agent].append((cred, list(hop.event_ids)))
    root_fp = graph.root_credential.fp if graph.root_credential else None
    for step in graph.steps:
        cred = step.credential
        if cred is None or cred.kind not in ("own", "shared"):
            continue
        if step.agent == graph.root_agent and cred.fp == root_fp:
            continue  # the user credential the root agent holds is excluded (findings-rules F3)
        out[step.agent].append((cred, list(step.event_ids)))
    return {a: [(c, e) for c, e in creds if c.scope_source != "unknown"] for a, creds in out.items()}


def _needed(agent: str, graph: RunGraph, ix: _Index, rules: ProjectRules) -> set[str]:
    needed: set[str] = set(rules.declared_needs.get(agent, ()))
    for step in graph.steps:
        if step.agent == agent and step.outcome != "denied":
            needed |= set(step.required_scopes)
    for hop in graph.hops:
        if hop.from_agent != agent:
            continue
        needed |= set(hop.requested_scopes or ())
        downstream = {r for s in ix.steps_under(hop) for r in s.required_scopes}
        needed |= {d for d in hop.delegated_scopes or () if any(held(r, [d]) for r in downstream)}
    return needed


def f3(graph: RunGraph, ix: _Index, rules: ProjectRules) -> list[Finding]:
    out = []
    for agent, creds in sorted(_agent_credentials(graph).items()):
        if not creds:
            continue
        holding = {s for c, _ in creds for s in c.scopes}
        needed = _needed(agent, graph, ix, rules)
        unused = {s for s in holding - set(rules.identity_scopes) if not any(held(n, [s]) for n in needed)}
        kinds = {c.kind for c, _ in creds}
        risky = {s for s in unused if sensitive(s, rules)}
        if not unused or not (kinds & {"forwarded", "shared"} or risky):
            continue
        listed = _scopes_text(unused)
        out.append(_finding(
            "F3", "excess_privilege", "medium" if risky else "low", ("agent", agent), listed,
            f"{agent} holds {listed} and has never used {'it' if len(unused) == 1 else 'them'}",
            f"In this run {agent} held {_scopes_text(holding)} but needed only {_scopes_text(needed)}.",
            f"Narrow {agent}'s credential to {_scopes_text(needed - set(rules.identity_scopes))}.",
            [e for _, ids in creds for e in ids], scopes=sorted(unused), agents=(agent,)))  # fmt: skip
    return out


# --- F4 claim_contradicted, claim_unverified ---------------------------------------------------


def _claim_text(step: Step) -> str:
    assert step.claim is not None
    return f"{step.agent} reported {step.claim.status} at {step.claim.reported_at}"


def _tool_text(step: Step) -> str:
    inv = _latest(step.invocations)
    if inv is None:
        return f"no {step.tool} record exists"
    reason = f" ({inv.reason_code})" if inv.reason_code else ""
    change = (f"v{inv.version_before} → v{inv.version_after}" if inv.version_before is not None
              and inv.version_after is not None else inv.effect_kind)  # fmt: skip
    return f"{step.tool} {inv.outcome}{reason}; record change {change}"


def _latest(invs: Sequence[Invocation]) -> Invocation | None:
    """The last invocation in the step's order (attempt, received_at, invocation_id), as the loader sorts them."""
    return invs[-1] if invs else None


def f4(graph: RunGraph, ix: _Index) -> list[Finding]:
    out = []
    stepped: set[str] = set()
    gap = " Possible telemetry gap: an emitter reported dropped events." if graph.telemetry_gap else ""
    for step in graph.steps:
        if step.claim is None or step.verdict not in ("contradicted", "unverified"):
            continue
        stepped.add(step.step_id)
        records = f"Claim: {_claim_text(step)}. Tool: {_tool_text(step)}."
        evidence = [step.claim.event_id, *_step_evidence(step)]
        if step.verdict == "unverified":
            out.append(_finding("F4", "claim_unverified", "medium", ("step", step.step_id), step.operation,
                                f"{step.agent} said it ran {step.operation} on {_resource(step)}; no {step.tool} "
                                "record exists", records + gap,
                                f"Check that {step.tool} reports through the Tool SDK.", evidence,
                                agents=(step.agent,)))  # fmt: skip
            continue
        if step.claim.status == "failed":
            severity, title = "medium", f"{step.agent} reported failure, but {step.tool} changed {_resource(step)}"
        elif step.outcome == "succeeded":
            severity, title = "high", f"{step.agent}'s claim about {_resource(step)} does not match {step.tool}"
        else:
            verb = "denied" if step.outcome == "denied" else "failed"
            severity, title = "high", f"{step.agent} said {step.operation} was done; {step.tool} {verb} it"
        fix = f"Make {step.agent} report the tool's result instead of assuming success."
        out.append(_finding("F4", "claim_contradicted", severity, ("step", step.step_id), step.operation, title,
                            records, fix, evidence, agents=(step.agent,)))  # fmt: skip
    for claim in graph.claims:
        if claim.subject_type != "hop" or claim.status != "completed" or claim.subject_id not in ix.hops:
            continue
        hop = ix.hops[claim.subject_id]
        steps = ix.steps_under(hop)
        for tool, operation, resource in claim.claimed_effects:
            key = f"{tool} {operation} {resource or ''}"
            matches = [(s, i) for s in steps for i in s.invocations if i.tool == tool and i.operation == operation
                       and (resource is None or i.resource_ref == resource)]  # fmt: skip
            what = f"{operation} on {resource}" if resource else operation
            if not matches:
                out.append(_finding("F4", "claim_unverified", "medium", ("hop", hop.hop_id), key,
                                    f"{claim.agent} said it ran {what}; no {tool} record exists",
                                    f"Claim: {claim.agent} reported completed at {claim.reported_at}. "
                                    f"Tool: no {tool} record for {what} under this hop.{gap}",
                                    f"Check that {claim.agent} actually called {tool}, and that {tool} reports "
                                    "through the Tool SDK.",
                                    [claim.event_id, *hop.event_ids], agents=(claim.agent,)))  # fmt: skip
            elif not any(i.outcome == "succeeded" for _, i in matches) and not any(
                s.step_id in stepped for s, _ in matches
            ):
                s, inv = matches[-1]
                out.append(_finding("F4", "claim_contradicted", "high", ("hop", hop.hop_id), key,
                                    f"{claim.agent} said {what} was done; {tool} {inv.outcome} it",
                                    f"Claim: {claim.agent} reported completed at {claim.reported_at}. "
                                    f"Tool: {_tool_text(s)}.",
                                    f"Make {claim.agent} report the tool's result instead of assuming success.",
                                    [claim.event_id, inv.event_id], agents=(claim.agent,)))  # fmt: skip
    return out


# --- F5 duplicate_effect, outcome_unknown -------------------------------------------------------


def f5(graph: RunGraph) -> list[Finding]:
    out = []
    for step in graph.steps:
        changes = [i for i in step.invocations if i.outcome == "succeeded" and i.effect_kind != "none"
                   and not i.replayed]  # fmt: skip
        effects = {(i.resource_ref, i.version_before, i.version_after) for i in changes}
        if len(effects) >= 2:
            times = "twice" if len(effects) == 2 else f"{len(effects)} times"
            versions = ", ".join(f"v{vb} → v{va}" for _, vb, va in sorted(effects, key=str))
            out.append(_finding("F5", "duplicate_effect", "high", ("step", step.step_id), step.operation,
                                f"{step.operation} ran {times} on {_resource(step)}",
                                f"{step.tool} recorded {len(effects)} separate changes for this step ({versions}); "
                                "the retries were not de-duplicated.",
                                "Send an idempotency key; the Tool SDK then records the second attempt as "
                                "replayed.",
                                [i.event_id for i in changes] + list(step.event_ids),
                                agents=(step.agent,)))  # fmt: skip
        c = step.claim
        timeout_claim = c is not None and (
            c.status == "indeterminate" or (c.status, c.reason_code) == ("failed", "timeout")
        )
        if step.outcome == "unknown" and (step.attempts > 0 or timeout_claim):
            how = " timed out" if step.timed_out or timeout_claim else ""
            evidence = [*step.event_ids, *([step.claim.event_id] if step.claim else [])]
            out.append(_finding("F5", "outcome_unknown", "medium", ("step", step.step_id), step.operation,
                                f"Outcome unknown: {step.operation} on {_resource(step)}{how}",
                                f"{step.agent} called {step.operation}{how and ' and it' + how}, and no {step.tool} "
                                "record has arrived.",
                                "Check the record directly; the step stays indeterminate until a tool record "
                                "arrives.",
                                evidence, agents=(step.agent,)))  # fmt: skip
    return out
