"""Per-run permission usage for the permissions report (findings-rules §5 F3, agent window).

`run_usage` reduces one settled run to what each agent held, used and requested; the
`aggregate_permissions` job sums it per UTC day, and the report derives `granted`, `unused` and
`suggested` from the sums with `report_sets`. No I/O.
"""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field

from .graph import Credential, ProjectRules, RunGraph
from .rules import _Index, held, sensitive


@dataclass(slots=True)
class AgentUsage:
    held: set[str] = field(default_factory=set)  # scopes of credentials the agent held
    used: set[str] = field(default_factory=set)  # scopes exercised, as the tools required them
    requested: set[str] = field(default_factory=set)  # requested for downstream work a step required
    kinds: Counter[str] = field(default_factory=Counter)  # calls per credential kind


def _scopes(cred: Credential | None) -> tuple[str, ...]:
    """Scopes of a credential, or none when they are not known (an opaque token)."""
    return cred.scopes if cred is not None and cred.scope_source != "unknown" else ()


def _known(agent: str | None) -> bool:
    return bool(agent) and agent != "unknown"


def run_usage(graph: RunGraph) -> dict[str, AgentUsage]:
    """What each agent seen in the run held, used and requested.

    - held: the credential the agent received on its inbound hops, and credentials it used as its
      own (`own`, `shared`) on hops and steps. The user's credential the root agent holds is left
      out, as in run-level F3: its scopes are the user's, not something the agent's owner narrows.
    - used: `required_scopes` of the agent's steps the tool did not deny (a step without a tool
      record counts, as in run-level F3, so an uninstrumented tool does not make scopes look unused),
      plus scopes required by such steps below the agent's outbound hops that it delegated.
    - requested: scopes the agent requested on an outbound hop that a step below that hop required,
      whatever the step's outcome (a broad request no step needed is not counted).
    """
    ix = _Index(graph)
    out: dict[str, AgentUsage] = {}

    def at(agent: str | None) -> AgentUsage | None:
        return out.setdefault(agent, AgentUsage()) if agent is not None and _known(agent) else None

    at(graph.root_agent)  # seen, even when it holds nothing of its own
    user_fp = graph.root_credential.fp if graph.root_credential is not None else None

    def own(agent: str, cred: Credential | None) -> tuple[str, ...]:
        if cred is None or cred.kind not in ("own", "shared"):
            return ()
        if agent == graph.root_agent and cred.fp == user_fp:
            return ()  # the user's credential
        return _scopes(cred)

    for hop in graph.hops:
        sender, receiver = at(hop.from_agent), at(hop.to_agent)
        if receiver is not None:
            receiver.held.update(_scopes(hop.inbound or hop.outbound))
        if sender is None:
            continue
        if hop.outbound is not None:
            sender.kinds[hop.outbound.kind] += 1
            sender.held.update(own(hop.from_agent, hop.outbound))
        below = ix.steps_under(hop)
        required = {r for s in below for r in s.required_scopes}
        sender.requested.update(q for q in hop.requested_scopes or () if any(held(r, [q]) for r in required))
        exercised = {r for s in below if s.outcome != "denied" for r in s.required_scopes}
        sender.used.update(r for r in exercised if held(r, hop.delegated_scopes))
    for step in graph.steps:
        agent = at(step.agent)
        if agent is None:
            continue
        if step.credential is not None:
            agent.kinds[step.credential.kind] += 1
            agent.held.update(own(step.agent, step.credential))
        if step.outcome != "denied":
            agent.used.update(step.required_scopes)
    return out


@dataclass(frozen=True, slots=True)
class ReportSets:
    granted: list[str]
    used: list[str]
    requested_only: list[str]
    unused: list[str]
    suggested: list[str]
    sensitive_unused: list[str]


def report_sets(granted: Iterable[str], used: Iterable[str], requested: Iterable[str], rules: ProjectRules,
                declared_needs: Iterable[str] = ()) -> ReportSets:  # fmt: skip
    """The report columns from the window's scope sets (findings-rules §5 F3, agent window).

    A held `prefix:*` counts as used when a used scope falls under it; identity scopes are never unused.
    """
    g, u = set(granted), set(used)
    requested_only = set(requested) - u
    needed = u | requested_only
    unused = {s for s in g - set(rules.identity_scopes) if not any(held(n, [s]) for n in needed)}
    return ReportSets(
        sorted(g), sorted(u), sorted(requested_only), sorted(unused),
        sorted(needed | set(declared_needs)), sorted(s for s in unused if sensitive(s, rules)),
    )  # fmt: skip
