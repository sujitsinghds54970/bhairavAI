from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.exceptions import AuthenticationError, AuthorizationError, ConflictError
from src.core.rbac import UserRole
from src.db.models.user import User
from src.services.auth_service import hash_password, verify_password


def _require_public_account(user: User | None) -> User:
    if user is None or not user.is_active:
        raise AuthenticationError("User account is not active")
    if user.role not in {UserRole.MEMBER, UserRole.PUBLIC}:
        raise AuthorizationError("Public account settings are not available for this account")
    return user


async def get_public_account_profile(
    session_factory: async_sessionmaker[AsyncSession],
    user_id: UUID,
) -> User:
    async with session_factory() as session:
        user = _require_public_account(await session.get(User, user_id))
    return user


async def update_public_account_profile(
    session_factory: async_sessionmaker[AsyncSession],
    user_id: UUID,
    *,
    full_name: str,
    email: str | None,
    username: str | None,
) -> User:
    normalized_name = full_name.strip()
    normalized_email = email.casefold().strip() if email else None
    normalized_username = username.casefold().strip() if username else None
    try:
        async with session_factory() as session, session.begin():
            user = _require_public_account(await session.get(User, user_id))
            if not normalized_email and not normalized_username and not user.phone_number:
                raise ConflictError(
                    "Keep at least one email, username, or phone number for signing in"
                )
            user.full_name = normalized_name
            user.email = normalized_email
            user.username = normalized_username
            await session.flush()
    except IntegrityError as exc:
        raise ConflictError("That email or username is already in use") from exc
    return user


async def change_public_account_password(
    session_factory: async_sessionmaker[AsyncSession],
    user_id: UUID,
    *,
    current_password: str,
    new_password: str,
) -> None:
    async with session_factory() as session, session.begin():
        user = _require_public_account(await session.get(User, user_id))
        if not await verify_password(current_password, user.password_hash):
            raise AuthenticationError("Current password is incorrect")
        user.password_hash = await hash_password(new_password)
