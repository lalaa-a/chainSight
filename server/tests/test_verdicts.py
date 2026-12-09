"""Exhaustive verdict matrix and run-status order (domain-model §4 and §5)."""

import itertools

import pytest

from chainsight_server.verdicts import (
    ClaimedEffect,
    StepView,
    ToolEffect,
    run_status,
    step_verdict,
    worst_verdict,
)

# The table in domain-model §4, written out independently of the implementation.
EXPECTED = {
    ("completed", "succeeded"): "verified",
    ("completed", "denied"): "contradicted",
    ("completed", "failed"): "contradicted",
    ("completed", "unknown"): "unverified",
    ("failed", "succeeded"): "contradicted",
    ("failed", "denied"): "verified",
    ("failed", "failed"): "verified",
    ("failed", "unknown"): "unverified",
}
for claim in ("indeterminate", "running", None):
    EXPECTED |= {(claim, o): "verified" for o in ("succeeded", "denied", "failed")}
    EXPECTED[(claim, "unknown")] = "indeterminate"


@pytest.mark.parametrize(("claim", "outcome"), list(EXPECTED))
def test_verdict_matrix(claim, outcome) -> None:
    assert step_verdict(claim, outcome) == EXPECTED[(claim, outcome)]


def test_matrix_covers_every_combination() -> None:
    claims = ("running", "completed", "failed", "indeterminate", None)
    outcomes = ("succeeded", "denied", "failed", "unknown")
    assert set(EXPECTED) == set(itertools.product(claims, outcomes))


def test_completed_claim_naming_another_resource_is_contradicted() -> None:
    claimed = [ClaimedEffect("orders-db", "orders.refund", "orders/42")]
    effect = ToolEffect("updated", "orders/43")
    assert step_verdict("completed", "succeeded", claimed, effect, "orders-db", "orders.refund") == "contradicted"


def test_completed_claim_naming_the_same_resource_is_verified() -> None:
    claimed = [ClaimedEffect("orders-db", "orders.refund", "orders/42")]
    effect = ToolEffect("updated", "orders/42")
    assert step_verdict("completed", "succeeded", claimed, effect, "orders-db", "orders.refund") == "verified"


def test_claimed_effects_for_other_operations_are_not_compared() -> None:
    claimed = [ClaimedEffect("orders-db", "orders.get", "orders/1")]
    effect = ToolEffect("updated", "orders/42")
    assert step_verdict("completed", "succeeded", claimed, effect, "orders-db", "orders.refund") == "verified"


def test_unknown_resource_refs_are_not_compared() -> None:
    claimed = [ClaimedEffect("orders-db", "orders.refund", None)]
    assert step_verdict("completed", "succeeded", claimed, ToolEffect("updated", "orders/42")) == "verified"
    assert step_verdict("completed", "succeeded", [ClaimedEffect("orders-db", "orders.refund", "orders/42")],
                        ToolEffect("updated", None)) == "verified"  # fmt: skip


def test_worst_verdict_order() -> None:
    assert worst_verdict(["verified", "indeterminate"]) == "indeterminate"
    assert worst_verdict(["indeterminate", "unverified"]) == "unverified"
    assert worst_verdict(["unverified", "contradicted", "verified"]) == "contradicted"
    assert worst_verdict([]) is None


OK = StepView("verified", "succeeded")


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({"settled": False, "steps": [StepView("contradicted", "denied")]}, "running"),
        ({"steps": [StepView("contradicted", "denied")]}, "failed"),
        ({"steps": [StepView("verified", "denied")]}, "failed"),  # verified denied is still a failed run
        ({"steps": [StepView("verified", "failed")]}, "failed"),
        ({"steps": [OK], "root_claim": "failed"}, "failed"),
        ({"steps": [StepView("unverified", "unknown")]}, "unverified"),
        ({"steps": [StepView("indeterminate", "unknown")]}, "unverified"),
        ({"steps": [OK], "finding_codes": ["claim_unverified"]}, "unverified"),
        ({"steps": [], "root_claim": "completed", "has_tool_record": False}, "unverified"),
        ({"steps": [OK], "finding_codes": ["credential_forwarded"]}, "flagged"),
        ({"steps": [OK], "root_claim": "completed"}, "verified"),
        ({"steps": [], "root_claim": None, "has_tool_record": False}, "verified"),
        # first match wins: failed beats a claim_unverified finding
        ({"steps": [StepView("contradicted", "denied")], "finding_codes": ["claim_unverified"]}, "failed"),
    ],
)
def test_run_status_order(kwargs, expected) -> None:
    args = {"settled": True, "steps": [], "root_claim": "completed", "finding_codes": [], "has_tool_record": True}
    assert run_status(**(args | kwargs)) == expected
