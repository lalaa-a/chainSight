"""Dashboard users and sessions (backend-design §14, ADR-0016).

The cookie carries a random token; the database stores only its SHA-256, so a database leak
does not reveal live sessions.
"""

import hashlib
import secrets
import time
import uuid
from collections import OrderedDict, deque
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from .passwords import hash_password

COOKIE = "cs_session"
LAST_SEEN_EVERY = timedelta(minutes=1)


def _digest(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


@dataclass(frozen=True, slots=True)
class User:
    user_id: uuid.UUID
    email: str
    display_name: str


async def create_user(conn: AsyncConnection, email: str, display_name: str, password: str) -> uuid.UUID:
    """Create a dashboard user. Raises WeakPassword for a password under the minimum length."""
    password_hash = hash_password(password)
    return await conn.scalar(
        text("INSERT INTO users (email, display_name, password_hash) VALUES (:e, :n, :h) RETURNING user_id"),
        {"e": email.strip().lower(), "n": display_name, "h": password_hash},
    )


async def add_member(conn: AsyncConnection, project_id: uuid.UUID, user_id: uuid.UUID, role: str = "member") -> None:
    await conn.execute(
        text("INSERT INTO memberships (project_id, user_id, role) VALUES (:p, :u, :r) "
             "ON CONFLICT (project_id, user_id) DO UPDATE SET role = EXCLUDED.role"),
        {"p": project_id, "u": user_id, "r": role},
    )  # fmt: skip


async def find_login(conn: AsyncConnection, email: str) -> tuple[User, str] | None:
    """The active user with this email and their password hash."""
    row = (await conn.execute(
        text("SELECT user_id, email, display_name, password_hash FROM users "
             "WHERE email = :e AND disabled_at IS NULL"),
        {"e": email.strip().lower()},
    )).first()  # fmt: skip
    return None if row is None else (User(row.user_id, row.email, row.display_name), row.password_hash)


async def create_session(conn: AsyncConnection, user_id: uuid.UUID, now: datetime, absolute_ttl_s: int) -> str:
    token = secrets.token_urlsafe(32)
    await conn.execute(
        text("INSERT INTO sessions (session_id, user_id, created_at, last_seen_at, expires_at) "
             "VALUES (:s, :u, :now, :now, :exp)"),
        {"s": _digest(token), "u": user_id, "now": now, "exp": now + timedelta(seconds=absolute_ttl_s)},
    )  # fmt: skip
    return token


async def resolve_session(conn: AsyncConnection, token: str, now: datetime, idle_ttl_s: int) -> User | None:
    """The user of a live session: not past its absolute expiry, not idle too long, user not disabled."""
    if not token or len(token) > 128:
        return None
    row = (await conn.execute(
        text("SELECT s.session_id, s.last_seen_at, u.user_id, u.email, u.display_name FROM sessions s "
             "JOIN users u USING (user_id) WHERE s.session_id = :s AND s.expires_at > :now "
             "AND s.last_seen_at > :idle_cutoff AND u.disabled_at IS NULL"),
        {"s": _digest(token), "now": now, "idle_cutoff": now - timedelta(seconds=idle_ttl_s)},
    )).first()  # fmt: skip
    if row is None:
        return None
    if now - row.last_seen_at >= LAST_SEEN_EVERY:  # at most one write a minute per session
        await conn.execute(text("UPDATE sessions SET last_seen_at = :now WHERE session_id = :s"),
                           {"now": now, "s": row.session_id})  # fmt: skip
    return User(row.user_id, row.email, row.display_name)


async def delete_session(conn: AsyncConnection, token: str) -> None:
    await conn.execute(text("DELETE FROM sessions WHERE session_id = :s"), {"s": _digest(token)})


async def purge_expired_sessions(conn: AsyncConnection, now: datetime, idle_ttl_s: int) -> None:
    await conn.execute(
        text("DELETE FROM sessions WHERE expires_at <= :now OR last_seen_at <= :idle_cutoff"),
        {"now": now, "idle_cutoff": now - timedelta(seconds=idle_ttl_s)},
    )


async def memberships(conn: AsyncConnection, user_id: uuid.UUID) -> list[tuple[str, str]]:
    """(project slug, role) for each project the user belongs to, by slug."""
    rows = await conn.execute(
        text("SELECT p.slug, m.role FROM memberships m JOIN projects p USING (project_id) "
             "WHERE m.user_id = :u ORDER BY p.slug"),
        {"u": user_id},
    )  # fmt: skip
    return [(r.slug, r.role) for r in rows]


async def project_for_user(conn: AsyncConnection, user_id: uuid.UUID, slug: str) -> tuple[uuid.UUID, str] | None:
    """(project_id, role) if the user is a member of the project with this slug."""
    row = (await conn.execute(
        text("SELECT p.project_id, m.role FROM projects p JOIN memberships m USING (project_id) "
             "WHERE p.slug = :slug AND m.user_id = :u"),
        {"slug": slug, "u": user_id},
    )).first()  # fmt: skip
    return None if row is None else (row.project_id, row.role)


class LoginThrottle:
    """5 failures per 15 minutes per email and per client IP, in memory (per replica)."""

    def __init__(self, limit: int = 5, window_s: float = 900, max_keys: int = 100_000) -> None:
        self.limit, self.window_s, self.max_keys = limit, window_s, max_keys
        self._failures: OrderedDict[str, deque[float]] = OrderedDict()

    def _recent(self, key: str, now: float) -> deque[float]:
        times = self._failures.get(key)
        if times is None:
            return deque()
        while times and times[0] <= now - self.window_s:
            times.popleft()
        return times

    def blocked(self, keys: list[str], now: float | None = None) -> float | None:
        """Seconds until a login may be tried again, or None if allowed."""
        now = time.monotonic() if now is None else now
        waits = [times[0] + self.window_s - now for k in keys
                 if len(times := self._recent(k, now)) >= self.limit]  # fmt: skip
        return max(waits) if waits else None

    def reserve(self, keys: list[str], now: float | None = None) -> float | None:
        """Count an attempt before any await, so parallel requests cannot all pass the check.
        Returns seconds to wait (nothing recorded) or None (attempt recorded; call `succeed` if it works)."""
        now = time.monotonic() if now is None else now
        wait = self.blocked(keys, now)
        if wait is not None:
            return wait
        for key in keys:
            times = self._recent(key, now)
            times.append(now)
            self._failures[key] = times
            self._failures.move_to_end(key)
        while len(self._failures) > self.max_keys:
            self._failures.popitem(last=False)
        return None

    def fail(self, keys: list[str], now: float | None = None) -> None:
        self.reserve(keys, now)

    def succeed(self, email_key: str, ip_key: str | None = None) -> None:
        """A sign-in worked: clear the email's count and give back the IP's reserved attempt."""
        self._failures.pop(email_key, None)
        times = self._failures.get(ip_key or "")
        if times:
            times.pop()
