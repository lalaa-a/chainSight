"""Password hashing with argon2id (backend-design §14, ADR-0016).

Hashing is CPU-bound and deliberately slow, so it runs in a worker thread, never on the event loop.
"""

import asyncio
from functools import lru_cache

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

MIN_LENGTH = 12
MAX_LENGTH = 1024  # bounds the hashing work an attacker can ask for

_hasher = PasswordHasher()  # argon2id with the library's default cost parameters


class WeakPassword(ValueError):
    pass


def check_strength(password: str) -> None:
    if len(password) < MIN_LENGTH:
        raise WeakPassword(f"The password must be at least {MIN_LENGTH} characters.")
    if len(password) > MAX_LENGTH:
        raise WeakPassword(f"The password must be at most {MAX_LENGTH} characters.")


def hash_password(password: str) -> str:
    check_strength(password)
    return _hasher.hash(password)


@lru_cache(maxsize=1)
def _dummy_hash() -> str:
    return _hasher.hash("chainsight-dummy-password-for-timing")


def _verify(password_hash: str | None, password: str) -> bool:
    if len(password) > MAX_LENGTH:
        return False
    try:
        # An unknown user still costs one verification, so timing does not reveal which emails exist.
        return _hasher.verify(password_hash or _dummy_hash(), password) and password_hash is not None
    except (VerificationError, InvalidHashError):
        return False


# Each verification takes about 64 MiB and a CPU for a moment: cap how many run at once.
_VERIFY_SLOTS = asyncio.Semaphore(4)


async def verify_password(password_hash: str | None, password: str) -> bool:
    """True if `password` matches. `password_hash=None` (no such user) verifies a dummy hash and returns False."""
    async with _VERIFY_SLOTS:
        return await asyncio.to_thread(_verify, password_hash, password)


async def warm_up() -> None:
    """Compute the dummy hash at start, so the first unknown-email login is not slower than the rest."""
    await asyncio.to_thread(_dummy_hash)
