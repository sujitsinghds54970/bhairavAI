import asyncio
import re
import secrets
from uuid import UUID, uuid4

from passlib.context import CryptContext
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.exceptions import (
    AuthorizationError,
    ConflictError,
    ResourceNotFoundError,
)
from src.core.rbac import UserRole, default_agent_scope_policies
from src.db.models.agent_scope import AgentScope
from src.db.models.tenant import Tenant
from src.db.models.user import User
from src.db.models.user_tenant_access import UserTenantAccess
from src.schemas.rbac import (
    InvitedUserCredentials,
    TenantSummary,
    UserSummary,
)

_PASSWORD_CONTEXT = CryptContext(schemes=["argon2"], deprecated="auto")


def build_default_agent_scopes(tenant_id: UUID) -> list[AgentScope]:
    return [
        AgentScope(
            tenant_id=tenant_id,
            role=role,
            allowed_agents=agents,
            allowed_tools=tools,
        )
        for role, (agents, tools) in default_agent_scope_policies().items()
        if role is not UserRole.PUBLIC
    ]


async def create_tenant_for_owner(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    owner_id: UUID,
    name: str,
    domain: str | None = None,
) -> TenantSummary:
    normalized_name = name.strip()
    normalized_domain = domain.strip().casefold() if domain and domain.strip() else None
    slug_base = re.sub(r"[^a-z0-9]+", "-", normalized_name.casefold()).strip("-")
    if not slug_base:
        raise ValueError("Tenant name must contain letters or numbers")
    slug = f"{slug_base[:180]}-{uuid4().hex[:8]}"

    try:
        async with session_factory() as session, session.begin():
            tenant = Tenant(name=normalized_name, slug=slug, domain=normalized_domain)
            session.add(tenant)
            await session.flush()
            await session.execute(
                text(
                    "SELECT set_config('app.current_tenant', :tenant_id, true), "
                    "set_config('app.current_tenant_id', :tenant_id, true)"
                ),
                {"tenant_id": str(tenant.id)},
            )
            session.add_all(build_default_agent_scopes(tenant.id))
            session.add(
                UserTenantAccess(
                    user_id=owner_id,
                    tenant_id=tenant.id,
                    role=UserRole.OWNER,
                )
            )
            await session.flush()
            result = TenantSummary(
                id=tenant.id,
                name=tenant.name,
                domain=tenant.domain,
                role=UserRole.OWNER,
            )
        return result
    except IntegrityError as exc:
        if normalized_domain:
            raise ConflictError("A tenant with this domain already exists") from exc
        raise


async def invite_tenant_user(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    email: str,
    role: UserRole,
    tenant_id: UUID,
) -> InvitedUserCredentials:
    if role in {UserRole.OWNER, UserRole.SUPER_ADMIN, UserRole.PUBLIC}:
        raise AuthorizationError(
            "OWNER, SUPER_ADMIN, and PUBLIC roles cannot be assigned to tenant members"
        )
    normalized_email = email.casefold()

    async with session_factory() as session, session.begin():
        tenant = await session.scalar(
            select(Tenant).where(Tenant.id == tenant_id).with_for_update()
        )
        if tenant is None:
            raise ResourceNotFoundError("Tenant not found")
        user_row = (
            await session.execute(
                text("SELECT * FROM public.bhairav_auth_user_by_email(:email)"),
                {"email": normalized_email},
            )
        ).mappings().one_or_none()
        user_email = normalized_email
        if user_row is None:
            temporary_password = secrets.token_urlsafe(18)
            password_hash = await asyncio.to_thread(_PASSWORD_CONTEXT.hash, temporary_password)
            user = User(
                email=normalized_email,
                full_name=normalized_email.split("@", maxsplit=1)[0],
                password_hash=password_hash,
                tenant_id=tenant_id,
                role=role,
                is_active=True,
                is_superuser=False,
            )
            session.add(user)
            await session.flush()
            user_id = user.id
        else:
            user_id = user_row["id"]
            if user_row["is_superuser"]:
                raise ConflictError("The owner account cannot be invited as a delegated user")
            access = await session.scalar(
                select(UserTenantAccess).where(
                    UserTenantAccess.user_id == user_id,
                    UserTenantAccess.tenant_id == tenant_id,
                )
            )
            if access is not None:
                raise ConflictError("This user already has access to the selected tenant")
            temporary_password = None
        access = UserTenantAccess(user_id=user_id, tenant_id=tenant_id, role=role)
        session.add(access)
        await session.flush()
        if user_row is not None and not user_row["is_active"]:
            user = await session.get(User, user_id)
            if user is not None:
                user.is_active = True
        result = InvitedUserCredentials(
            user_id=user_id,
            email=user_email,
            role=role,
            tenant_id=tenant.id,
            temporary_password=temporary_password,
        )
    return result


async def update_tenant_user_role(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    actor_user_id: UUID,
    user_id: UUID,
    tenant_id: UUID,
    role: UserRole,
) -> UserRole:
    if actor_user_id == user_id:
        raise AuthorizationError("You cannot change your own role")
    if role in {UserRole.OWNER, UserRole.SUPER_ADMIN, UserRole.PUBLIC}:
        raise AuthorizationError("This role cannot be assigned to tenant members")
    async with session_factory() as session, session.begin():
        access = await session.scalar(
            select(UserTenantAccess)
            .where(
                UserTenantAccess.user_id == user_id,
                UserTenantAccess.tenant_id == tenant_id,
            )
            .with_for_update()
        )
        if access is None:
            raise ResourceNotFoundError("User does not have access to this tenant")
        if access.role is UserRole.OWNER:
            raise AuthorizationError("The OWNER tenant access cannot be changed")
        user = await session.get(User, user_id)
        if user is None or user.is_superuser:
            raise AuthorizationError("The owner account access cannot be changed")
        access.role = role
        await session.flush()
    return role


async def revoke_tenant_user_access(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    actor_user_id: UUID,
    user_id: UUID,
    tenant_id: UUID,
) -> None:
    if actor_user_id == user_id:
        raise AuthorizationError("You cannot revoke your own access")
    async with session_factory() as session, session.begin():
        access = await session.scalar(
            select(UserTenantAccess)
            .where(
                UserTenantAccess.user_id == user_id,
                UserTenantAccess.tenant_id == tenant_id,
            )
            .with_for_update()
        )
        if access is None:
            raise ResourceNotFoundError("User does not have access to this tenant")
        if access.role is UserRole.OWNER:
            raise AuthorizationError("The OWNER tenant access cannot be revoked")
        await session.delete(access)
        await session.flush()
        remaining_access = await session.scalar(
            select(UserTenantAccess.id)
            .where(UserTenantAccess.user_id == user_id)
            .limit(1)
        )
        if remaining_access is None:
            user = await session.get(User, user_id)
            if user is not None:
                user.is_active = False
        await session.flush()


async def list_tenant_users(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    tenant_id: UUID,
) -> list[UserSummary]:
    async with session_factory() as session:
        rows = (
            await session.execute(
                select(
                    User.id,
                    User.email,
                    User.full_name,
                    User.is_active,
                    Tenant.id,
                    Tenant.name,
                    Tenant.domain,
                    UserTenantAccess.role,
                )
                .join(UserTenantAccess, UserTenantAccess.user_id == User.id)
                .join(Tenant, Tenant.id == UserTenantAccess.tenant_id)
                .where(UserTenantAccess.tenant_id == tenant_id)
                .order_by(User.email)
            )
        ).all()
        summaries: list[UserSummary] = []
        for user_id, email, full_name, is_active, membership_tenant_id, name, domain, role in rows:
            tenant_summaries = [
                TenantSummary(
                    id=membership_tenant_id,
                    name=name,
                    domain=domain,
                    role=role,
                )
            ]
            summaries.append(
                UserSummary(
                    id=user_id,
                    email=email,
                    full_name=full_name,
                    role=role,
                    is_active=is_active,
                    tenants=tenant_summaries,
                )
            )
    return summaries


async def list_user_tenants(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    user_id: UUID,
) -> list[TenantSummary]:
    async with session_factory() as session:
        rows = (
            await session.execute(
                select(Tenant, UserTenantAccess.role)
                .join(UserTenantAccess, UserTenantAccess.tenant_id == Tenant.id)
                .where(UserTenantAccess.user_id == user_id)
                .order_by(Tenant.name)
            )
        ).all()
    return [
        TenantSummary(id=tenant.id, name=tenant.name, domain=tenant.domain, role=role)
        for tenant, role in rows
    ]


async def get_user_summary(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    user_id: UUID,
) -> UserSummary:
    async with session_factory() as session:
        user = await session.get(User, user_id)
        if user is None or not user.is_active:
            raise ResourceNotFoundError("User not found")
    tenants = await list_user_tenants(session_factory, user_id=user_id)
    if not tenants:
        raise AuthorizationError("User has no tenant access")
    return UserSummary(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=tenants[0].role,
        is_active=user.is_active,
        tenants=tenants,
    )
