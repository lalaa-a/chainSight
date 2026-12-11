"""Configuration from ``init(...)`` arguments and environment variables (sdk-design §8).

Explicit arguments win over the environment.
"""

import math
import os
from dataclasses import dataclass, field

DEFAULT_INGEST_URL = "http://localhost:8000"  # Proposed: replaced by the hosted URL at release


@dataclass(frozen=True)
class Config:
    api_key: str | None = field(repr=False)
    ingest_url: str
    disabled: bool
    flush_interval_s: float
    flush_batch: int
    queue_max: int
    timeout_s: float
    strict: bool


def _flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


def _number(name: str, default: float, low: float, high: float) -> float:
    try:
        value = float(os.environ.get(name, default))
    except ValueError:
        return default
    if not math.isfinite(value):
        return default
    return min(max(value, low), high)


def load(api_key: str | None = None, ingest_url: str | None = None, disabled: bool | None = None) -> Config:
    return Config(
        api_key=api_key or os.environ.get("CHAINSIGHT_API_KEY") or None,
        ingest_url=(ingest_url or os.environ.get("CHAINSIGHT_INGEST_URL") or DEFAULT_INGEST_URL).rstrip("/"),
        disabled=_flag("CHAINSIGHT_DISABLED") if disabled is None else disabled,
        flush_interval_s=_number("CHAINSIGHT_FLUSH_INTERVAL_S", 1.0, 0.05, 60.0),
        flush_batch=int(_number("CHAINSIGHT_FLUSH_BATCH", 200, 1, 500)),
        queue_max=int(_number("CHAINSIGHT_QUEUE_MAX", 10_000, 10, 1_000_000)),
        timeout_s=_number("CHAINSIGHT_TIMEOUT_S", 5.0, 0.1, 60.0),
        strict=_flag("CHAINSIGHT_STRICT"),
    )


def strict() -> bool:
    return _flag("CHAINSIGHT_STRICT")
