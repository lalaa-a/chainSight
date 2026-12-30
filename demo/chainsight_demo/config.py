"""Where the demo's processes find each other."""

import os
from urllib.parse import urlsplit

PORTS = {"token-service": 9001, "orders-db": 9002, "orders-agent": 9003, "billing-agent": 9004, "support-agent": 9005}


def url(service: str) -> str:
    """``DEMO_ORDERS_DB_URL`` and so on; default: the service's port on this machine."""
    variable = f"DEMO_{service.upper().replace('-', '_')}_URL"
    return os.environ.get(variable, f"http://127.0.0.1:{PORTS[service]}").rstrip("/")


def port(service: str) -> int:
    return urlsplit(url(service)).port or PORTS[service]


def refund_timeout_s() -> float:
    """How long orders-agent waits for a refund. S4 and S5 are slower than this on purpose."""
    return float(os.environ.get("DEMO_REFUND_TIMEOUT_S", "2"))
