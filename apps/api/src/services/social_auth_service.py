import secrets

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from src.core.rbac import PUBLIC_AGENT_ALLOWLIST, PUBLIC_TOOL_ALLOWLIST, UserRole
from src.core.tenant_context import current_tenant_id
from src.db.models.agent_scope import AgentScope
from src.db.models.social_identity import SocialIdentity
from src.db.models.tenant import Tenant
from src.db.models.user import User
from src.db.models.user_tenant_access import UserTenantAccess


async def provision_social_user(
    session_factory: async_sessionmaker,
    *,
    provider: str,
    subject: str,
    email: str | None,
    email_verified: bool,
    full_name: str | None,
) -> dict[str, str]:
    if provider not in {"google", "apple"}:
        raise ValueError("Unsupported social identity provider.")
    if not subject or len(subject) > 255:
        raise ValueError("The social identity subject is invalid.")

    async with session_factory() as session:
        public_tenant_id = await session.scalar(
            select(Tenant.id).where(Tenant.slug == "public")
        )
    if public_tenant_id is None:
        raise RuntimeError("The public tenant has not been initialized.")

    context_token = current_tenant_id.set(public_tenant_id)
    try:
        async with session_factory() as session, session.begin():
            identity = await session.scalar(
                select(SocialIdentity).where(
                    SocialIdentity.provider == provider,
                    SocialIdentity.subject == subject,
                    SocialIdentity.tenant_id == public_tenant_id,
                )
            )
            user = None
            if identity is not None:
                user = await session.scalar(
                    select(User).where(
                        User.id == identity.user_id,
                        User.tenant_id == public_tenant_id,
                    )
                )
                if user is None:
                    raise RuntimeError("The social identity is not linked to an active user.")
            else:
                normalized_email = (email or "").strip().casefold()
                if not email_verified or not normalized_email:
                    raise ValueError("A verified email address is required for new accounts.")
                user = await session.scalar(
                    select(User).where(func.lower(User.email) == normalized_email)
                )
                if user is not None:
                    raise ValueError(
                        "This email already belongs to an account. "
                        "Sign in with that account instead."
                    )
                user = User(
                    email=normalized_email,
                    full_name=(full_name or normalized_email.split("@", 1)[0])[:200],
                    password_hash=f"disabled${secrets.token_urlsafe(32)}",
                    tenant_id=public_tenant_id,
                    role=UserRole.PUBLIC,
                )
                session.add(user)
                await session.flush()
                session.add(
                    UserTenantAccess(
                        user_id=user.id,
                        tenant_id=public_tenant_id,
                        role=UserRole.PUBLIC,
                    )
                )
                scope = await session.scalar(
                    select(AgentScope).where(
                        AgentScope.tenant_id == public_tenant_id,
                        AgentScope.role == UserRole.PUBLIC,
                    )
                )
                if scope is None:
                    session.add(
                        AgentScope(
                            tenant_id=public_tenant_id,
                            role=UserRole.PUBLIC,
                            allowed_agents=list(PUBLIC_AGENT_ALLOWLIST),
                            allowed_tools=list(PUBLIC_TOOL_ALLOWLIST),
                        )
                    )
                session.add(
                    SocialIdentity(
                        provider=provider,
                        subject=subject,
                        user_id=user.id,
                        tenant_id=public_tenant_id,
                    )
                )
                await session.flush()

            if user.role is not UserRole.PUBLIC or not user.is_active:
                raise ValueError("This social identity does not have public account access.")
            if user.email is None:
                raise RuntimeError("The social identity account is missing its email.")
            return {
                "id": str(user.id),
                "email": user.email,
                "full_name": user.full_name,
                "role": user.role.value,
                "tenant_id": str(public_tenant_id),
            }
    finally:
        current_tenant_id.reset(context_token)
