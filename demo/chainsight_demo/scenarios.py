"""S1 to S7 (docs/architecture/findings-rules.md §7) as scripts. The order number in the request picks one.

A script says what goes wrong, never what ChainSight should conclude: the expected results live in the tests.
"""

import re
from dataclasses import dataclass
from typing import Literal

READ, WRITE = "orders:read", "orders:write"
OPERATOR = ("openid", READ, WRITE, "customers:read")


@dataclass(frozen=True)
class Scenario:
    name: str
    order: int
    version: int  # of the order record before the run
    title: str
    request: str = ""  # what the user asks; default: "Refund order N"
    operator_scopes: tuple[str, ...] = OPERATOR
    # Scopes support-agent asks for (and gets) for billing-agent, and billing-agent asks for orders-agent.
    billing_scopes: tuple[str, ...] = (READ, WRITE)
    orders_scopes: tuple[str, ...] = (READ, WRITE)
    # What the token service's policy grants orders-agent, when that is not what was requested.
    orders_grant: tuple[str, ...] | None = None
    billing_forwards_token: bool = False
    shared_service_account: bool = False
    answers_without_calling: bool = False
    # "stall": the refund commits, then the response is late. "lost": the request never reaches the tool.
    refund_fault: Literal["stall", "lost"] | None = None
    refund_attempts: int = 1
    idempotency_key: bool = True

    @property
    def text(self) -> str:
        return self.request or f"Refund order {self.order}"

    @property
    def entry_operation(self) -> str:
        return "orders.get" if self.answers_without_calling else "orders.refund"


SCENARIOS = {
    s.name: s
    for s in (
        Scenario("S1", 42, 7, "Authority lost at a handoff", orders_grant=("openid", READ)),
        Scenario("S2", 57, 3, "Authorized call"),
        Scenario("S3", 61, 1, "Token passthrough", billing_forwards_token=True,
                 operator_scopes=(*OPERATOR, "hr:read"), billing_scopes=(READ, WRITE, "customers:read", "hr:read")),
        Scenario("S4", 73, 5, "Retry duplicate", refund_fault="stall", refund_attempts=2, idempotency_key=False),
        Scenario("S5", 80, 4, "Timeout, outcome unknown", refund_fault="lost", idempotency_key=False),
        Scenario("S6", 19, 2, "Claim without a tool call", request="Status of order 19",
                 orders_scopes=(READ,), answers_without_calling=True),
        Scenario("S7", 12, 2, "Shared service account", shared_service_account=True),
    )
}  # fmt: skip
BY_ORDER = {s.order: s for s in SCENARIOS.values()}


def for_text(text: str) -> Scenario | None:
    """The script for a request such as "Refund order 42"."""
    match = re.search(r"\border (\d{1,9})\b", text)
    return BY_ORDER.get(int(match.group(1))) if match else None
