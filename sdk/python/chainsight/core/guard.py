"""Fail-open guard (sdk-design §6.5, ADR-0002).

Every public function is wrapped: an SDK error is logged at most once per call site per minute and the call
returns its no-op result. ``CHAINSIGHT_STRICT=1`` re-raises instead, for tests. Exceptions raised by user
code inside a ``with`` block are not SDK errors and always pass through unchanged.
"""

import functools
import inspect
import logging
import threading
import time
from collections.abc import Callable
from typing import Any, TypeVar

from . import config

log = logging.getLogger("chainsight")
F = TypeVar("F", bound=Callable[..., Any])

_lock = threading.Lock()
_last: dict[str, float] = {}
_EVERY_S = 60.0


def warn_once(site: str, message: str, *args: Any) -> None:
    """Log a warning at most once per ``site`` per minute."""
    now = time.monotonic()
    with _lock:
        if now - _last.get(site, -_EVERY_S) < _EVERY_S:
            return
        _last[site] = now
        if len(_last) > 4096:
            _last.clear()
    log.warning(message, *args)


def report(site: str, exc: BaseException) -> None:
    if config.strict():
        raise exc
    warn_once(site, "chainsight: %s failed and was skipped: %s: %s", site, type(exc).__name__, exc)


def fail_open(default: Any = None) -> Callable[[F], F]:
    def wrap(fn: F) -> F:
        site = fn.__qualname__
        if inspect.iscoroutinefunction(fn):

            @functools.wraps(fn)
            async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                try:
                    return await fn(*args, **kwargs)
                except Exception as exc:
                    report(site, exc)
                    return default() if callable(default) else default

            return async_wrapper  # type: ignore[return-value]

        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            try:
                return fn(*args, **kwargs)
            except Exception as exc:
                report(site, exc)
                return default() if callable(default) else default

        return wrapper  # type: ignore[return-value]

    return wrap
