"""How the agents call orders-db: one ChainSight step per operation."""

from urllib.parse import urlsplit

import chainsight as cs
import httpx

from .config import refund_timeout_s, url


def _http(token: str) -> httpx.AsyncClient:
    base = url("orders-db")
    return cs.async_http_client(base_url=base, headers={"Authorization": f"Bearer {token}"}, timeout=10,
                                only_hosts={urlsplit(base).hostname or ""})  # fmt: skip


def _effect(operation: str, order: int) -> list[dict[str, str]]:
    return [{"tool": "orders-db", "operation": operation, "resource_ref": f"orders/{order}"}]


async def get_order(token: str, order: int) -> None:
    async with _http(token) as http, cs.step("orders-db", "orders.get", f"orders/{order}", credential=token) as step:
        await http.get(f"/orders/{order}")
        cs.claim("completed", step, claimed_effects=_effect("orders.get", order))


async def refund(token: str, order: int, *, attempts: int, idempotency_key: str | None) -> bool:
    """Refund, trying again after a timeout. True when some response came back, whatever it said.

    That is the agent's mistake in S1: it never looks at the status, so a 403 counts as done.
    """
    headers = {"Idempotency-Key": idempotency_key} if idempotency_key else {}
    step_args = ("orders-db", "orders.refund", f"orders/{order}", idempotency_key)
    async with _http(token) as http, cs.step(*step_args, credential=token) as step:
        for _ in range(attempts):
            try:
                async with step.attempt():
                    await http.post(f"/orders/{order}/refund", headers=headers, timeout=refund_timeout_s())
            except httpx.TimeoutException:
                continue
            cs.claim("completed", step, claimed_effects=_effect("orders.refund", order))
            return True
        cs.claim("indeterminate", step, reason_code="timeout")
    return False
