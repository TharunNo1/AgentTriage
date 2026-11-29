import argparse
import asyncio
import re
import secrets
from datetime import UTC, datetime, timedelta

from app.api.auth import VALID_SCOPES, generate_api_key, hash_api_key
from app.core.settings import get_settings
from app.db.console import ConsoleRepository
from app.db.console_models import Invitation
from app.db.models import ApiClient
from app.db.repositories import ApiClientRepository
from app.db.session import create_engine, create_sessionmaker, transaction


async def _create(name: str, scopes: list[str]) -> None:
    """Print the new key once its digest and scopes have committed successfully."""
    engine = create_engine(get_settings())
    try:
        async with transaction(create_sessionmaker(engine)) as session:
            repo = ApiClientRepository(session)
            if await repo.get_by_name(name):
                raise SystemExit(f"API client '{name}' already exists")
            key = generate_api_key()
            repo.add(ApiClient(name=name, key_hash=hash_api_key(key), scopes=scopes, active=True))
        print(f"Created API client '{name}' with scopes {scopes}. Store this key now; it is not shown again:\n{key}")
    finally:
        await engine.dispose()


async def _set_active(name: str, active: bool) -> None:
    engine = create_engine(get_settings())
    try:
        async with transaction(create_sessionmaker(engine)) as session:
            client = await ApiClientRepository(session).get_by_name(name)
            if client is None:
                raise SystemExit(f"API client '{name}' not found")
            client.active = active
        print(f"API client '{name}' {'activated' if active else 'revoked'}")
    finally:
        await engine.dispose()


async def _list() -> None:
    engine = create_engine(get_settings())
    try:
        async with create_sessionmaker(engine)() as session:
            for c in await ApiClientRepository(session).all():
                print(f"{c.name}\tscopes={','.join(c.scopes)}\tactive={c.active}\tcreated={c.created_at:%Y-%m-%d}")
    finally:
        await engine.dispose()


async def _invite(args: argparse.Namespace) -> None:
    engine = create_engine(get_settings())
    code = secrets.token_urlsafe(32)
    try:
        async with transaction(create_sessionmaker(engine)) as session:
            invite = Invitation(
                digest=hash_api_key(code),
                email=args.email.strip().casefold(),
                can_write=args.role == "write",
                can_configure=args.configure,
                expires_at=datetime.now(UTC) + timedelta(hours=args.hours),
            )
            await ConsoleRepository(session).invite(invite, args.service, args.application or args.service)
        print(f"Invitation for {args.email}, valid for {args.hours} hours. Share privately:\n{code}")
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(prog="agent-triage")
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create-api-key", help="Create an API client and print its key once")
    create.add_argument("--name", required=True)
    create.add_argument("--scopes", default="ingest", help=f"Comma-separated: {','.join(sorted(VALID_SCOPES))}")
    revoke = sub.add_parser("revoke-api-key")
    revoke.add_argument("--name", required=True)
    sub.add_parser("list-api-keys")
    invite = sub.add_parser("invite-operator", help="Register a service and issue an email-bound application invitation")
    invite.add_argument("--service", required=True, help="Canonical alert service name")
    invite.add_argument("--application", help="Display name when registering the application")
    invite.add_argument("--email", required=True)
    invite.add_argument("--role", choices=["read", "write"], default="read")
    invite.add_argument("--configure", action="store_true")
    invite.add_argument("--hours", type=int, default=24)
    args = parser.parse_args()

    if args.command == "invite-operator":
        if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,254}", args.service):
            parser.error("--service must be a lowercase service identifier")
        if not 1 <= args.hours <= 168 or (args.configure and args.role != "write"):
            parser.error("Invitations last 1-168 hours. Configuration requires the write role.")
        if not re.fullmatch(r"[^@\s]+@[^@\s]+", args.email) or len(args.email) > 254 or len(args.application or "") > 255:
            parser.error("Invalid email or application name")
        asyncio.run(_invite(args))
    elif args.command == "create-api-key":
        scopes = sorted({s.strip() for s in args.scopes.split(",") if s.strip()})
        if not scopes or not set(scopes) <= VALID_SCOPES:
            parser.error(f"scopes must be a subset of {sorted(VALID_SCOPES)}")
        asyncio.run(_create(args.name, scopes))
    elif args.command == "revoke-api-key":
        asyncio.run(_set_active(args.name, False))
    else:
        asyncio.run(_list())


if __name__ == "__main__":
    main()
