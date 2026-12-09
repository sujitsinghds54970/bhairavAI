from typing import Annotated
from uuid import UUID

from fastapi import Cookie, Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi_nextauth_jwt import NextAuthJWTv4
from fastapi_nextauth_jwt.exceptions import NextAuthJWTException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from src.core.exceptions import AuthenticationError, AuthorizationError
from src.core.rbac import (
    PUBLIC_AGENT_ALLOWLIST,
    PUBLIC_TOOL_ALLOWLIST,
    UserRole,
    is_public_agent_scope,
    resolve_agent_scope,
)
from src.core.rbac import (
    require_role as create_role_dependency,
)
from src.core.rbac import (
    require_tenant_access as create_tenant_dependency,
)
from src.core.security import verify_access_token
from src.core.tenant_context import set_current_tenant
from src.db.models.agent_scope import AgentScope
from src.db.models.user import User
from src.db.models.user_tenant_access import UserTenantAccess
from src.services.auth_service import require_active_user


async def get_current_user(
    request: Request,
    credentials: Annotated[
        HTTPAuthorizationCredentials | None,
        Depends(HTTPBearer(auto_error=False)),
    ],
    access_token: Annotated[str | None, Cookie(alias="bhairav_access_token")] = None,
) -> UUID:
    token = access_token or (credentials.credentials if credentials is not None else None)
    if token is not None:
        payload = verify_access_token(token, request.app.state.settings)
    else:
        nextauth_token = request.cookies.get("bhairav_nextauth_session")
        nextauth_secret = request.app.state.settings.nextauth_secret
        if not nextauth_token or not nextauth_secret:
            raise AuthenticationError()
        verifier = NextAuthJWTv4(
            secret=nextauth_secret,
            cookie_name="bhairav_nextauth_session",
            csrf_prevention_enabled=False,
        )
        try:
            payload = verifier(request)
        except NextAuthJWTException as exc:
            raise AuthenticationError("Invalid or expired social login session") from exc
        if not isinstance(payload, dict):
            raise AuthenticationError("The social login session is invalid")
    request.state.auth_method = (
        payload.get("auth_method") if isinstance(payload.get("auth_method"), str) else None
    )
    request.state.auth_time = payload.get("iat") if isinstance(payload.get("iat"), int) else None
    try:
        user_id = UUID(payload["sub"])
    except (KeyError, TypeError, ValueError) as exc:
        raise AuthenticationError("Access token subject is not a valid user ID") from exc

    requested_tenant = request.headers.get("X-Tenant-ID")
    try:
        token_tenant_id = UUID(payload["tenant_id"]) if payload.get("tenant_id") else None
        header_tenant_id = UUID(requested_tenant) if requested_tenant else None
    except (TypeError, ValueError) as exc:
        raise AuthorizationError("The selected tenant ID is invalid") from exc
    if (
        header_tenant_id is not None
        and token_tenant_id is not None
        and header_tenant_id != token_tenant_id
    ):
        raise AuthorizationError("Update the active tenant session before accessing its data")
    tenant_id = header_tenant_id or token_tenant_id

    session_factory: async_sessionmaker = request.app.state.session_factory
    async with session_factory() as session:
        statement = select(UserTenantAccess).where(
            UserTenantAccess.user_id == user_id,
        )
        if tenant_id is not None:
            statement = statement.where(UserTenantAccess.tenant_id == tenant_id)
        access = await session.scalar(statement.order_by(UserTenantAccess.created_at).limit(1))
    if access is None:
        raise AuthorizationError("User has no access to the selected tenant")
    session_factory: async_sessionmaker = request.app.state.session_factory
    set_current_tenant(access.tenant_id)
    active_user = await require_active_user(session_factory, user_id)
    token_role = payload.get("role")
    if token_role == UserRole.SUPER_ADMIN.value:
        if not request.app.state.settings.is_saas_admin_email(
            (await _get_user_email(session_factory, active_user)).casefold()
        ):
            raise AuthenticationError("SaaS administrator access is not configured")
        request.state.tenant_id = access.tenant_id
        request.state.role = UserRole.SUPER_ADMIN
        request.state.allowed_agents = []
        request.state.allowed_tools = []
        return active_user
    if token_role is not None and token_role != access.role.value:
        raise AuthenticationError("Your tenant role changed; sign in again")
    async with session_factory() as session:
        scope = await session.scalar(
            select(AgentScope).where(
                AgentScope.tenant_id == access.tenant_id,
                AgentScope.role == access.role,
            )
        )
    if scope is None:
        raise AuthorizationError("No agent scope is configured for this tenant role")

    if access.role is UserRole.PUBLIC:
        allowed_agents = list(PUBLIC_AGENT_ALLOWLIST)
        allowed_tools = list(PUBLIC_TOOL_ALLOWLIST)
    else:
        allowed_agents, allowed_tools = resolve_agent_scope(
            access.role,
            scope.allowed_agents,
            scope.allowed_tools,
        )
    request.state.tenant_id = access.tenant_id
    request.state.role = access.role
    request.state.allowed_agents = allowed_agents
    request.state.allowed_tools = allowed_tools
    return active_user


async def _get_user_email(session_factory: async_sessionmaker, user_id: UUID) -> str:
    async with session_factory() as session:
        email = await session.scalar(select(User.email).where(User.id == user_id))
    if email is None:
        raise AuthenticationError("User is not active or does not exist")
    return email


async def get_current_tenant(
    request: Request,
    user_id: Annotated[UUID, Depends(get_current_user)],
) -> UUID:
    del user_id
    if request.state.role is UserRole.SUPER_ADMIN:
        raise AuthorizationError("SaaS administrators cannot access tenant data")
    tenant_id = getattr(request.state, "tenant_id", None)
    if not isinstance(tenant_id, UUID):
        raise AuthorizationError("The authenticated session has no tenant")
    return tenant_id


async def get_current_tenant_user(
    request: Request,
    user_id: Annotated[UUID, Depends(get_current_user)],
) -> UUID:
    await get_current_tenant(request, user_id)
    return user_id


async def require_personal_deployment(request: Request) -> None:
    if request.app.state.settings.deployment_mode == "saas":
        raise AuthorizationError("This integration is disabled in SaaS deployments")


async def require_private_tenant_user(
    request: Request,
    user_id: Annotated[UUID, Depends(get_current_user)],
) -> UUID:
    if getattr(request.state, "role", None) is UserRole.PUBLIC or is_public_agent_scope(
        getattr(request.state, "allowed_agents", []),
        getattr(request.state, "allowed_tools", []),
    ):
        raise AuthorizationError("Public accounts cannot access private tenant data")
    return user_id


def require_role(*required_roles: str):
    return create_role_dependency(
        *required_roles,
        user_dependency=get_current_user,
    )


def require_tenant_access(tenant_id: UUID | None = None):
    return create_tenant_dependency(
        tenant_id,
        user_dependency=get_current_user,
    )
