from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.exceptions import AuthenticationError, ConflictError
from src.core.rbac import UserRole
from src.db.models.user import User
from src.services.auth_service import hash_password, verify_password


async def get_owner_profile(
    session_factory: async_sessionmaker[AsyncSession],
    user_id: UUID,
) -> User:
    async with session_factory() as session:
        user = await session.get(User, user_id)
    if user is None or not user.is_active or user.role is not UserRole.OWNER:
        raise AuthenticationError("Owner account is not active")
    return user


async def update_owner_profile(
    session_factory: async_sessionmaker[AsyncSession],
    user_id: UUID,
    *,
    email: str,
    username: str,
) -> User:
    normalized_email = email.casefold().strip()
    normalized_username = username.casefold().strip()
    try:
        async with session_factory() as session, session.begin():
            user = await session.get(User, user_id)
            if user is None or not user.is_active or user.role is not UserRole.OWNER:
                raise AuthenticationError("Owner account is not active")
            user.email = normalized_email
            user.username = normalized_username
            await session.flush()
    except IntegrityError as exc:
        raise ConflictError("That email or username is already in use") from exc
    return user


async def change_owner_password(
    session_factory: async_sessionmaker[AsyncSession],
    user_id: UUID,
    *,
    current_password: str,
    new_password: str,
) -> None:
    async with session_factory() as session, session.begin():
        user = await session.get(User, user_id)
        if user is None or not user.is_active or user.role is not UserRole.OWNER:
            raise AuthenticationError("Owner account is not active")
        if not await verify_password(current_password, user.password_hash):
            raise AuthenticationError("Current password is incorrect")
        user.password_hash = await hash_password(new_password)
