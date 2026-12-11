"""Findings engine: rules F1 to F5 over a run graph (findings-rules). Pure: standard library only."""

from .graph import ProjectRules, RunGraph
from .rules import SEVERITY_RANK, Finding, _Index, f1, f2, f3, f4, f5

RULESET_VERSION = "1.0.0"

__all__ = ["RULESET_VERSION", "Finding", "ProjectRules", "RunGraph", "evaluate", "summary"]


def _positions(graph: RunGraph) -> dict[tuple[str, str], int]:
    """Causal position of each possible subject: the run, then hops and steps by time, agents at first sight."""
    order: dict[tuple[str, str], int] = {("run", graph.trace_id): 0}
    events: list[tuple[str, int, str, str]] = []
    for hop in graph.hops:
        events.append((hop.sent_at or "~", 0, "hop", hop.hop_id))
    for step in graph.steps:
        events.append((step.started_at or "~", 1, "step", step.step_id))
    for _at, _, kind, subject in sorted(events):
        order.setdefault((kind, subject), len(order))
        agents = []
        if kind == "hop":
            hop = next(h for h in graph.hops if h.hop_id == subject)
            agents = [hop.from_agent, hop.to_agent]
        else:
            agents = [next(s for s in graph.steps if s.step_id == subject).agent]
        for agent in agents:
            if agent:
                order.setdefault(("agent", agent), len(order))
    return order


def evaluate(graph: RunGraph, rules: ProjectRules | None = None) -> list[Finding]:
    """All run-level findings, ordered by severity, then causal position (findings-rules §6)."""
    rules = rules or ProjectRules()
    ix = _Index(graph)
    found = [*f1(graph, ix), *f2(graph, ix), *f3(graph, ix, rules), *f4(graph, ix), *f5(graph)]
    # One finding per id (the table's identity key), e.g. a claim listing the same effect twice.
    unique: dict[str, Finding] = {}
    for f in sorted(found, key=lambda f: SEVERITY_RANK[f.severity]):
        unique.setdefault(f.finding_id, f)
    found = list(unique.values())
    position = _positions(graph)
    last = len(position)
    return sorted(found, key=lambda f: (SEVERITY_RANK[f.severity], position.get((f.subject_type, f.subject_id), last),
                                        f.finding_id))  # fmt: skip


def summary(findings: list[Finding], status: str, steps_total: int) -> str:
    """One sentence for the run page, from the top two findings (findings-rules §6)."""
    if findings:
        titles = [f.title for f in findings[:2]]
        sentence = ", and ".join(titles)
        more = len(findings) - len(titles)
        return sentence + (f" (+{more} more)." if more else ".")
    if status == "verified":
        return f"All {steps_total} step{'s' if steps_total != 1 else ''} were confirmed by the tools' own records."
    if status == "running":
        return "The run is still in progress."
    return "No findings."
