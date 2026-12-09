import asyncio
import math
from collections.abc import Mapping
from typing import Any
from uuid import UUID, uuid4

from passlib.context import CryptContext
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from webauthn import (
    base64url_to_bytes,
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    AuthenticatorTransport,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from src.core.config import Settings
from src.core.exceptions import AuthenticationError, ConflictError, ResourceNotFoundError
from src.core.rbac import PUBLIC_AGENT_ALLOWLIST, PUBLIC_TOOL_ALLOWLIST, UserRole
from src.db.models.agent_scope import AgentScope
from src.db.models.tenant import Tenant
from src.db.models.user import User
from src.db.models.user_tenant_access import UserTenantAccess
from src.db.models.voice_profile import VoiceProfile
from src.db.models.webauthn_credential import WebAuthnCredential
from src.services.rbac_service import build_default_agent_scopes
from src.services.voice_service import (
    ENCODER_NAME,
    MOCK_ENCODER_NAME,
    decrypt_embedding,
    encrypt_embedding,
    normalize_passphrase,
    verify_owner_voice,
)

_PASSWORD_CONTEXT = CryptContext(schemes=["argon2"], deprecated="auto")
_MOCK_OWNER_EMAIL = "super-ceo@bhairav.local"
_OWNER_EMAIL = "owner@bhairav.local"
_SETUP_LOCK_ID = 7_014_298_116
_VOICE_ENROLLMENT_UNAVAILABLE = "unavailable"


def _user_from_auth_row(row: Mapping[Any, Any]) -> User:
    values = dict(row)
    values["role"] = UserRole(values["role"])
    return User(**values)


def _validate_voice_embedding(voice_embedding: list[float]) -> None:
    if (
        not voice_embedding
        or any(not math.isfinite(value) for value in voice_embedding)
        or all(value == 0 for value in voice_embedding)
    ):
        raise ValueError("Voice enrollment did not produce a valid voice embedding")


async def owner_setup_required(session_factory: async_sessionmaker[AsyncSession]) -> bool:
    async with session_factory() as session:
        setup_state = (
            await session.execute(text("SELECT * FROM public.bhairav_auth_setup_state()"))
        ).one()
    return bool(setup_state.setup_allowed)


async def complete_owner_setup(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    master_password: str,
    voice_passphrase: str,
    voice_embedding: list[float],
    settings: Settings,
) -> User:
    if len(master_password) < 12:
        raise ValueError("Master password must contain at least 12 characters")
    normalized_passphrase = normalize_passphrase(voice_passphrase)
    if len(normalized_passphrase.split()) < 4:
        raise ValueError("Voice passphrase must contain at least four words")
    _validate_voice_embedding(voice_embedding)
    password_hash, passphrase_hash = await asyncio.gather(
        asyncio.to_thread(_PASSWORD_CONTEXT.hash, master_password),
        asyncio.to_thread(_PASSWORD_CONTEXT.hash, normalized_passphrase),
    )

    async with session_factory() as session, session.begin():
        await session.execute(
            text("SELECT pg_advisory_xact_lock(:lock_id)"),
            {"lock_id": _SETUP_LOCK_ID},
        )
        setup_state = (
            await session.execute(text("SELECT * FROM public.bhairav_auth_setup_state()"))
        ).one()
        if not setup_state.setup_allowed:
            raise AuthenticationError("Owner setup has already been completed")
        tenant = await session.scalar(select(Tenant).where(Tenant.slug == "default-company"))
        tenant_created = tenant is None
        if tenant is None:
            tenant = Tenant(name="Default Company", slug="default-company")
            session.add(tenant)
            await session.flush()
        await session.execute(
            text(
                "SELECT set_config('app.current_tenant', :tenant_id, true), "
                "set_config('app.current_tenant_id', :tenant_id, true)"
            ),
            {"tenant_id": str(tenant.id)},
        )
        if tenant_created:
            session.add_all(build_default_agent_scopes(tenant.id))
        placeholder_user_id = setup_state.placeholder_user_id
        if placeholder_user_id is None:
            owner = User(
                email=_OWNER_EMAIL,
                full_name="Bhairav Owner",
                password_hash=password_hash,
                tenant_id=tenant.id,
                is_active=True,
                is_superuser=True,
                role=UserRole.OWNER,
            )
            session.add(owner)
            await session.flush()
        else:
            owner = await session.get(User, placeholder_user_id)
            if owner is None:
                raise AuthenticationError("Owner setup account is no longer available")
            owner.email = _OWNER_EMAIL
            owner.full_name = "Bhairav Owner"
            owner.password_hash = password_hash
            owner.tenant_id = tenant.id
            owner.is_active = True
            owner.is_superuser = True
            owner.role = UserRole.OWNER

        existing_access = await session.scalar(
            select(UserTenantAccess).where(
                UserTenantAccess.user_id == owner.id,
                UserTenantAccess.tenant_id == tenant.id,
            )
        )
        if existing_access is None:
            session.add(
                UserTenantAccess(
                    user_id=owner.id,
                    tenant_id=tenant.id,
                    role=UserRole.OWNER,
                )
            )
        else:
            existing_access.role = UserRole.OWNER

        voice_profile = VoiceProfile(
            user_id=owner.id,
            encrypted_embedding=encrypt_embedding(voice_embedding, settings),
            passphrase_hash=passphrase_hash,
            encoder_name=ENCODER_NAME,
        )
        session.add(voice_profile)
        await session.flush()
        await session.refresh(owner)
        return owner


async def register_public_user(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    full_name: str,
    email: str,
    password: str,
) -> User:
    return await _register_public_user(
        session_factory,
        full_name=full_name,
        email=email,
        password=password,
        public_only=False,
    )


async def register_public_member(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    full_name: str,
    email: str,
    password: str,
    username: str | None = None,
) -> User:
    return await _register_public_user(
        session_factory,
        full_name=full_name,
        email=email,
        password=password,
        public_only=True,
        username=username,
    )


async def register_public_phone_member(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    username: str,
    phone_number: str,
    password: str,
) -> User:
    normalized_username = username.strip()
    if not normalized_username:
        raise ValueError("Username cannot be empty")
    return await _register_public_user(
        session_factory,
        full_name=normalized_username,
        email=None,
        username=normalized_username,
        phone_number=phone_number,
        password=password,
        public_only=True,
    )


async def _register_public_user(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    full_name: str,
    email: str | None,
    password: str,
    public_only: bool,
    username: str | None = None,
    phone_number: str | None = None,
) -> User:
    normalized_email = email.casefold().strip() if email else None
    normalized_username = username.casefold().strip() if username else None
    normalized_name = full_name.strip()
    if normalized_email is None and phone_number is None:
        raise ValueError("An email or phone number is required")
    if len(password) < 12:
        raise ValueError("Password must contain at least 12 characters")
    if not normalized_name:
        raise ValueError("Full name cannot be empty")
    password_hash = await asyncio.to_thread(_PASSWORD_CONTEXT.hash, password)
    user_id = uuid4()
    role = UserRole.MEMBER if public_only else UserRole.OWNER
    tenant = Tenant(
        id=user_id,
        name=f"{normalized_name}'s workspace",
        slug=f"personal-{user_id.hex}",
    )
    user = User(
        id=user_id,
        email=normalized_email,
        username=normalized_username,
        phone_number=phone_number,
        full_name=normalized_name,
        password_hash=password_hash,
        tenant_id=user_id,
        is_active=True,
        is_superuser=False,
        role=role,
    )
    try:
        async with session_factory() as session, session.begin():
            session.add(tenant)
            await session.flush()
            await session.execute(
                text(
                    "SELECT set_config('app.current_tenant', :tenant_id, true), "
                    "set_config('app.current_tenant_id', :tenant_id, true)"
                ),
                {"tenant_id": str(user_id)},
            )
            session.add(user)
            session.add(
                UserTenantAccess(
                    user_id=user_id,
                    tenant_id=user_id,
                    role=role,
                )
            )
            if public_only:
                session.add(
                    AgentScope(
                        tenant_id=user_id,
                        role=UserRole.MEMBER,
                        allowed_agents=list(PUBLIC_AGENT_ALLOWLIST),
                        allowed_tools=list(PUBLIC_TOOL_ALLOWLIST),
                    )
                )
            else:
                session.add_all(build_default_agent_scopes(user_id))
            await session.flush()
    except IntegrityError as exc:
        raise ConflictError(
            "An account with this email, username, or phone already exists"
        ) from exc
    return user


async def verify_user_password(
    session_factory: async_sessionmaker[AsyncSession],
    email: str | None,
    password: str,
) -> User:
    async with session_factory() as session:
        rows = (
            await session.execute(
                text("SELECT * FROM public.bhairav_auth_user_by_email(:email)"),
                {"email": email.casefold() if email else None},
            )
        ).mappings()
        users = [_user_from_auth_row(row) for row in rows]
    if len(users) != 1 or not users[0].is_active:
        raise AuthenticationError("Invalid master password")
    user = users[0]
    verified = await verify_password(password, user.password_hash)
    if not verified:
        raise AuthenticationError("Invalid master password")
    return user


async def verify_public_user_password(
    session_factory: async_sessionmaker[AsyncSession],
    identifier: str,
    password: str,
) -> User:
    normalized_identifier = identifier.strip()
    if not normalized_identifier:
        raise AuthenticationError("Invalid master password")
    if normalized_identifier.startswith("+"):
        normalized_identifier = normalized_identifier.replace(" ", "")
    else:
        normalized_identifier = normalized_identifier.casefold()
    async with session_factory() as session:
        rows = (
            await session.execute(
                text("SELECT * FROM public.bhairav_auth_user_by_public_identifier(:identifier)"),
                {"identifier": normalized_identifier},
            )
        ).mappings()
        users = [_user_from_auth_row(row) for row in rows]
    if len(users) != 1 or not users[0].is_active:
        raise AuthenticationError("Invalid master password")
    user = users[0]
    if not await verify_password(password, user.password_hash):
        raise AuthenticationError("Invalid master password")
    return user


async def hash_password(password: str) -> str:
    if not 12 <= len(password) <= 256:
        raise ValueError("Password must contain between 12 and 256 characters")
    return await asyncio.to_thread(_PASSWORD_CONTEXT.hash, password)


async def verify_password(password: str, password_hash: str) -> bool:
    try:
        return await asyncio.to_thread(_PASSWORD_CONTEXT.verify, password, password_hash)
    except (ValueError, TypeError):
        return False


async def verify_master_password(
    session_factory: async_sessionmaker[AsyncSession],
    password: str,
) -> User:
    return await verify_user_password(session_factory, None, password)


async def verify_voice(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    audio: bytes,
    passphrase: str,
    settings: Settings,
    user_id: UUID | None = None,
) -> User:
    statement = select(VoiceProfile).order_by(VoiceProfile.created_at)
    if user_id is not None:
        statement = statement.where(VoiceProfile.user_id == user_id)
    async with session_factory() as session:
        profile_rows = list((await session.scalars(statement)).all())
        profiles: list[tuple[VoiceProfile, User]] = []
        for profile in profile_rows:
            user_row = (
                (
                    await session.execute(
                        text("SELECT * FROM public.bhairav_auth_user_by_id(:user_id)"),
                        {"user_id": profile.user_id},
                    )
                )
                .mappings()
                .one_or_none()
            )
            if user_row is not None and user_row["is_active"] and user_row["is_superuser"]:
                profiles.append((profile, _user_from_auth_row(user_row)))
    if len(profiles) != 1:
        raise AuthenticationError("Voice verification is not configured")
    profile, owner = profiles[0]
    if profile.encoder_name == _VOICE_ENROLLMENT_UNAVAILABLE:
        raise AuthenticationError(
            "Voice verification is unavailable because voice enrollment failed"
        )
    if profile.encoder_name == MOCK_ENCODER_NAME:
        raise AuthenticationError(
            "Voice verification is unavailable for a mock development voice profile"
        )

    accepted = await verify_owner_voice(
        audio_bytes=audio,
        expected_text=passphrase,
        user_id=str(owner.id),
        expected_embedding=decrypt_embedding(profile.encrypted_embedding, settings),
        passphrase_hash=profile.passphrase_hash,
        similarity_threshold=max(settings.voice_similarity_threshold, 0.75),
    )
    if not accepted:
        raise AuthenticationError("Voice verification failed")
    return owner


def create_registration_options(
    user: User,
    credentials: list[WebAuthnCredential],
    settings: Settings,
) -> tuple[str, str]:
    options = generate_registration_options(
        rp_id=settings.webauthn_rp_id,
        rp_name=settings.webauthn_rp_name,
        user_id=user.id.bytes,
        user_name=user.email or user.username or user.phone_number or str(user.id),
        user_display_name=user.full_name,
        exclude_credentials=[
            PublicKeyCredentialDescriptor(id=credential.credential_id) for credential in credentials
        ],
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.PREFERRED,
            user_verification=UserVerificationRequirement.REQUIRED,
        ),
    )
    return options_to_json(options), options.challenge.hex()


async def save_registration(
    session: AsyncSession,
    *,
    user: User,
    credential: dict[str, Any],
    challenge: str,
    device_name: str,
    settings: Settings,
) -> WebAuthnCredential:
    verified = None
    last_exception: ValueError | TypeError | None = None
    for origin in settings.webauthn_origin_candidates:
        try:
            verified = verify_registration_response(
                credential=credential,
                expected_challenge=bytes.fromhex(challenge),
                expected_rp_id=settings.webauthn_rp_id,
                expected_origin=origin,
                require_user_verification=True,
            )
            break
        except (ValueError, TypeError) as exc:
            last_exception = exc
    if verified is None:
        raise AuthenticationError("Passkey registration could not be verified") from last_exception
    existing = await session.scalar(
        select(WebAuthnCredential).where(WebAuthnCredential.credential_id == verified.credential_id)
    )
    if existing is not None:
        raise AuthenticationError("This passkey is already registered")
    response = credential.get("response")
    transports = response.get("transports", []) if isinstance(response, dict) else []
    credential_record = WebAuthnCredential(
        user_id=user.id,
        credential_id=verified.credential_id,
        public_key=verified.credential_public_key,
        sign_count=verified.sign_count,
        transports=[transport for transport in transports if isinstance(transport, str)]
        if isinstance(transports, list)
        else [],
        device_name=device_name[:120] or "Passkey",
    )
    session.add(credential_record)
    await session.commit()
    await session.refresh(credential_record)
    return credential_record


async def create_authentication_options(
    session: AsyncSession,
    settings: Settings,
) -> tuple[str, str]:
    credentials = list(
        (
            await session.scalars(
                select(WebAuthnCredential).order_by(WebAuthnCredential.created_at)
            )
        ).all()
    )
    valid_transports = {transport.value for transport in AuthenticatorTransport}
    options = generate_authentication_options(
        rp_id=settings.webauthn_rp_id,
        allow_credentials=[
            PublicKeyCredentialDescriptor(
                id=credential.credential_id,
                transports=[
                    AuthenticatorTransport(transport)
                    for transport in credential.transports
                    if transport in valid_transports
                ],
            )
            for credential in credentials
        ],
        user_verification=UserVerificationRequirement.REQUIRED,
    )
    return options_to_json(options), options.challenge.hex()


async def verify_authentication(
    session: AsyncSession,
    *,
    credential: dict[str, Any],
    challenge: str,
    settings: Settings,
) -> User:
    credential_id = credential.get("id")
    if not isinstance(credential_id, str):
        raise AuthenticationError("Passkey credential is invalid")
    try:
        credential_id_bytes = base64url_to_bytes(credential_id)
    except ValueError as exc:
        raise AuthenticationError("Passkey credential is invalid") from exc

    record = await session.scalar(
        select(WebAuthnCredential).where(WebAuthnCredential.credential_id == credential_id_bytes)
    )
    if record is None:
        raise AuthenticationError("Passkey is not registered")
    verified = None
    last_exception: ValueError | TypeError | None = None
    for origin in settings.webauthn_origin_candidates:
        try:
            verified = verify_authentication_response(
                credential=credential,
                expected_challenge=bytes.fromhex(challenge),
                expected_rp_id=settings.webauthn_rp_id,
                expected_origin=origin,
                credential_public_key=record.public_key,
                credential_current_sign_count=record.sign_count,
                require_user_verification=True,
            )
            break
        except (ValueError, TypeError) as exc:
            last_exception = exc
    if verified is None:
        raise AuthenticationError("Passkey authentication failed") from last_exception
    user_row = (
        (
            await session.execute(
                text("SELECT * FROM public.bhairav_auth_user_by_id(:user_id)"),
                {"user_id": record.user_id},
            )
        )
        .mappings()
        .one_or_none()
    )
    if user_row is None or not user_row["is_active"]:
        raise AuthenticationError("User account is not active")
    user = _user_from_auth_row(user_row)
    record.sign_count = verified.new_sign_count
    await session.commit()
    return user


async def list_user_credentials(
    session: AsyncSession,
    user_id: UUID,
) -> list[WebAuthnCredential]:
    result = await session.scalars(
        select(WebAuthnCredential)
        .where(WebAuthnCredential.user_id == user_id)
        .order_by(WebAuthnCredential.created_at)
    )
    return list(result.all())


async def delete_user_credential(
    session_factory: async_sessionmaker[AsyncSession],
    user_id: UUID,
    credential_id: UUID,
) -> None:
    async with session_factory() as session, session.begin():
        credential = await session.scalar(
            select(WebAuthnCredential).where(
                WebAuthnCredential.id == credential_id,
                WebAuthnCredential.user_id == user_id,
            )
        )
        if credential is None:
            raise ResourceNotFoundError("Passkey credential not found")
        await session.delete(credential)


async def require_active_user(
    session_factory: async_sessionmaker,
    user_id: UUID,
) -> UUID:
    async with session_factory() as session:
        user = await session.get(User, user_id)
        if user is None or not user.is_active:
            raise AuthenticationError("User is not active or does not exist")
        return user.id
