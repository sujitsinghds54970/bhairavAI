#!/usr/bin/env python3
"""Generate a short-lived JWT for an active Bhairav API user."""

import argparse
import asyncio
import secrets
import sys
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import select

ROOT = Path(__file__).resolve().parents[1]
API_ROOT = ROOT / "apps" / "api"
sys.path.insert(0, str(API_ROOT))

from src.core.config import Settings, get_settings
from src.core.security import create_access_token
from src.db.models.user import User
from src.db.session import create_database_engine, create_session_factory

MOCK_USER_EMAIL = "super-ceo@bhairav.local"


async def resolve_user_id(
    settings: Settings,
    *,
    user_id: UUID | None,
    create_user: bool,
) -> UUID:
    engine = create_database_engine(settings.database_url)
    session_factory = create_session_factory(engine)
    try:
        async with session_factory() as session:
            if user_id is not None:
                user = await session.get(User, user_id)
                if user is None or not user.is_active:
                    raise ValueError(f"Active API user not found: {user_id}")
                return user.id

            if not create_user:
                raise ValueError("Provide --user-id or opt in to --create-user.")
            if settings.environment != "development":
                raise ValueError("--create-user is allowed only in development.")

            user = await session.scalar(
                select(User).where(User.email == MOCK_USER_EMAIL)
            )
            if user is not None:
                if not user.is_active:
                    raise ValueError(f"Mock user exists but is inactive: {MOCK_USER_EMAIL}")
                return user.id

            user = User(
                id=uuid4(),
                email=MOCK_USER_EMAIL,
                full_name="Super CEO (Local Test User)",
                password_hash=f"disabled${secrets.token_urlsafe(32)}",
                is_active=True,
                is_superuser=True,
            )
            session.add(user)
            await session.commit()
            return user.id
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    identity = parser.add_mutually_exclusive_group(required=True)
    identity.add_argument(
        "--user-id",
        type=UUID,
        help="UUID of an existing active API user",
    )
    identity.add_argument(
        "--create-user",
        action="store_true",
        help="Create/reuse a local Super CEO user (development only)",
    )
    args = parser.parse_args()

    settings = get_settings()
    user_id = asyncio.run(
        resolve_user_id(
            settings,
            user_id=args.user_id,
            create_user=args.create_user,
        )
    )
    token = create_access_token(
        subject=str(user_id),
        claims={"user_id": str(user_id), "roles": ["admin"]},
        settings=settings,
    )
    print(token)
    print(
        f"Token subject: {user_id}; expires in "
        f"{settings.access_token_expire_minutes} minutes.",
        file=sys.stderr,
    )


if __name__ == "__main__":
    main()
