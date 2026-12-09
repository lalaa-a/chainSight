"""Causal order of a run's hops and steps (query-api §5): depth-first from the root span over
parent links, siblings by time, then kind, then id."""

from collections import defaultdict
from collections.abc import Iterable
from typing import Any

# (node id, parent span id, time, kind) with kind "hop" or "step"; only hops have children.
Node = tuple[str, str | None, Any, str]


def causal_order(nodes: Iterable[Node], root_span: str | None) -> list[tuple[str, str]]:
    """[(kind, id)] in causal order. Nodes whose parent never arrived are roots of their own, placed
    after the run root's tree and ordered by time, so a child never comes before its parent."""
    nodes = list(nodes)
    hops = {n[0] for n in nodes if n[3] == "hop"}
    children: dict[str, list[Node]] = defaultdict(list)
    for n in nodes:
        children[n[1] or ""].append(n)
    out: list[tuple[str, str]] = []
    seen: set[str] = set()

    def key(n: Node) -> tuple:
        return (n[2], n[3], n[0])

    def visit(n: Node) -> None:
        stack = [n]
        while stack:
            current = stack.pop()
            if current[0] in seen:
                continue
            seen.add(current[0])
            out.append((current[3], current[0]))
            if current[3] == "hop":
                stack.extend(sorted(children.get(current[0], []), key=key, reverse=True))

    for n in sorted(children.get(root_span or "", []), key=key) if root_span else []:
        visit(n)
    detached = [n for n in nodes if n[1] != root_span and n[1] not in hops]
    for n in sorted(detached, key=key):
        visit(n)
    for n in sorted(nodes, key=key):  # a parent cycle: still list every node once
        visit(n)
    return out
