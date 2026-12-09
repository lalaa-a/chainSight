"""Step verdicts and run status: pure functions (backend-design §7, domain-model §4 and §5).

No I/O, no clock. Used by the projector (provisional verdicts) and the worker (final).
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Literal

ClaimStatus = Literal["running", "completed", "failed", "indeterminate"]
StepOutcome = Literal["succeeded", "denied", "failed", "unknown"]
EffectKind = Literal["none", "created", "updated", "deleted"]
Verdict = Literal["verified", "contradicted", "unverified", "indeterminate"]
RunStatus = Literal["running", "failed", "unverified", "flagged", "verified"]


@dataclass(frozen=True, slots=True)
class ClaimedEffect:
    tool: str
    operation: str
    resource_ref: str | None


@dataclass(frozen=True, slots=True)
class ToolEffect:
    """What the tool recorded for the step: the kind and the resource it touched."""

    kind: EffectKind
    resource_ref: str | None


# domain-model §4: rows are the claim, columns the tool's record (None = no tool record).
_MATRIX: dict[str | None, dict[StepOutcome, Verdict]] = {
    "completed": {"succeeded": "verified", "denied": "contradicted", "failed": "contradicted", "unknown": "unverified"},
    "failed": {"succeeded": "contradicted", "denied": "verified", "failed": "verified", "unknown": "unverified"},
    "indeterminate": {"succeeded": "verified", "denied": "verified", "failed": "verified", "unknown": "indeterminate"},
    "running": {"succeeded": "verified", "denied": "verified", "failed": "verified", "unknown": "indeterminate"},
    None: {"succeeded": "verified", "denied": "verified", "failed": "verified", "unknown": "indeterminate"},
}


def step_verdict(
    claim: ClaimStatus | None,
    outcome: StepOutcome,
    claimed_effects: Sequence[ClaimedEffect] = (),
    effect: ToolEffect | None = None,
    tool: str | None = None,
    operation: str | None = None,
) -> Verdict:
    """The verdict table, plus: a `completed` claim naming a resource other than the one the
    tool changed is `contradicted`. Only claimed effects for this step's tool and operation
    (when known) are compared, and only when both resource refs are known.
    """
    verdict = _MATRIX[claim][outcome]
    if claim == "completed" and verdict == "verified" and effect is not None and effect.resource_ref is not None:
        for claimed in claimed_effects:
            same_call = (tool is None or claimed.tool == tool) and (operation is None or claimed.operation == operation)
            if same_call and claimed.resource_ref is not None and claimed.resource_ref != effect.resource_ref:
                return "contradicted"
    return verdict


_WORST: dict[Verdict, int] = {"contradicted": 3, "unverified": 2, "indeterminate": 1, "verified": 0}


def worst_verdict(verdicts: Iterable[Verdict]) -> Verdict | None:
    """Roll-up for chain nodes and hops: contradicted > unverified > indeterminate > verified."""
    return max(verdicts, key=_WORST.__getitem__, default=None)


@dataclass(frozen=True, slots=True)
class StepView:
    verdict: Verdict
    outcome: StepOutcome


def run_status(
    settled: bool,
    steps: Sequence[StepView],
    root_claim: ClaimStatus | None,
    finding_codes: Sequence[str],
    has_tool_record: bool,
) -> RunStatus:
    """domain-model §5, first match wins.

    A step outcome of `denied`/`failed` already means "no later successful attempt": the
    aggregate outcome is `succeeded` whenever any attempt succeeded.
    """
    if not settled:
        return "running"
    if any(s.verdict == "contradicted" or s.outcome in ("denied", "failed") for s in steps) or root_claim == "failed":
        return "failed"
    if (
        any(s.verdict in ("unverified", "indeterminate") for s in steps)
        or "claim_unverified" in finding_codes
        or (root_claim == "completed" and not has_tool_record)
    ):
        return "unverified"
    if finding_codes:
        return "flagged"
    return "verified"
