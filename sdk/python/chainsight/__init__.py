"""ChainSight SDK. The agent surface: ``import chainsight as cs`` (sdk-design §3.1).

The tool surface is ``import chainsight.tool as cst``.
"""

__version__ = "0.1.0"

from .agent import (
    Hop,
    async_http_client,
    claim,
    credential,
    current_credential,
    exchange,
    flush,
    headers,
    hop,
    http_client,
    init,
    instrument_a2a,
    record_exchange,
    serve,
    shutdown,
    start_run,
    step,
)

__all__ = [
    "Hop",
    "async_http_client",
    "claim",
    "credential",
    "current_credential",
    "exchange",
    "flush",
    "headers",
    "hop",
    "http_client",
    "init",
    "instrument_a2a",
    "record_exchange",
    "serve",
    "shutdown",
    "start_run",
    "step",
]
