"""Operator commands: `python -m chainsight_server.admin <command>` (backend-design §14).

There is no public signup in v1; the first user, project and keys come from here.

    create-user --email E --name N          password from a prompt (or one line on stdin)
    create-project --slug S --name N --owner E
    create-key --project S --role agent|tool --name N [--tool T]
"""

import argparse
import asyncio
import getpass
import sys
import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from .auth.keys import create_api_key
from .auth.passwords import WeakPassword
from .auth.sessions import add_member, create_user
from .db.engine import create_engine
from .db.projects import create_project
from .settings import Settings, get_settings


def _password() -> str:
    if sys.stdin.isatty():
        first = getpass.getpass("Password: ")
        if first != getpass.getpass("Repeat: "):
            raise SystemExit("The passwords do not match.")
        return first
    return sys.stdin.readline().rstrip("\n")


async def _user_id(conn: AsyncConnection, email: str) -> uuid.UUID:
    found = await conn.scalar(text("SELECT user_id FROM users WHERE email = :e"), {"e": email.strip().lower()})
    if found is None:
        raise SystemExit(f"No user with email {email}.")
    return found


async def _project_id(conn: AsyncConnection, slug: str) -> uuid.UUID:
    found = await conn.scalar(text("SELECT project_id FROM projects WHERE slug = :s"), {"s": slug})
    if found is None:
        raise SystemExit(f"No project {slug}.")
    return found


async def bootstrap_admin(conn: AsyncConnection, settings: Settings) -> bool:
    """Create the bootstrap user from the environment when the database has no users yet."""
    if not (settings.bootstrap_admin_email and settings.bootstrap_admin_password):
        return False
    await conn.execute(text("LOCK TABLE users IN SHARE ROW EXCLUSIVE MODE"))  # two replicas starting at once
    if await conn.scalar(text("SELECT EXISTS (SELECT 1 FROM users)")):
        return False
    await create_user(conn, settings.bootstrap_admin_email, "Admin", settings.bootstrap_admin_password)
    return True


async def run(args: argparse.Namespace, settings: Settings) -> str:
    engine = create_engine(settings)
    try:
        async with engine.begin() as conn:
            if args.command == "create-user":
                user_id = await create_user(conn, args.email, args.name, _password())
                return f"Created user {args.email} ({user_id})."
            if args.command == "create-project":
                owner = await _user_id(conn, args.owner)
                project_id = await create_project(conn, args.slug, args.name)
                await add_member(conn, project_id, owner, "owner")
                return f"Created project {args.slug}, owned by {args.owner}."
            project_id = await _project_id(conn, args.project)
            key = await create_api_key(conn, project_id, args.role, args.name, bound_name=args.tool)
            return f"Created {args.role} key {key.prefix}. Copy it now; it is not shown again:\n{key.key}"
    finally:
        await engine.dispose()


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m chainsight_server.admin")
    sub = p.add_subparsers(dest="command", required=True)
    user = sub.add_parser("create-user")
    user.add_argument("--email", required=True)
    user.add_argument("--name", required=True)
    project = sub.add_parser("create-project")
    project.add_argument("--slug", required=True)
    project.add_argument("--name", required=True)
    project.add_argument("--owner", required=True, help="email of an existing user")
    key = sub.add_parser("create-key")
    key.add_argument("--project", required=True)
    key.add_argument("--role", required=True, choices=["agent", "tool"])
    key.add_argument("--name", required=True)
    key.add_argument("--tool", help="the tool a tool key is bound to")
    return p


def main() -> None:
    args = parser().parse_args()
    if args.command == "create-key" and (args.role == "tool") != bool(args.tool):
        raise SystemExit("A tool key needs --tool; an agent key takes none.")
    try:
        print(asyncio.run(run(args, get_settings())))
    except WeakPassword as exc:
        raise SystemExit(str(exc)) from None


if __name__ == "__main__":
    main()
