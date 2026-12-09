from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import func, select, text

from src.core.config import get_settings
from src.core.exceptions import AuthorizationError
from src.core.rbac import UserRole
from src.core.tenant_context import current_tenant_id
from src.db.models.agent_scope import AgentScope
from src.db.models.document_chunk import DocumentChunk
from src.db.models.execution_trace import ExecutionTrace
from src.db.models.tenant import Tenant
from src.db.models.user import User
from src.db.models.user_tenant_access import UserTenantAccess
from src.db.session import create_database_engine, create_session_factory
from src.services.rbac_service import (
    create_tenant_for_owner,
    invite_tenant_user,
    revoke_tenant_user_access,
    update_tenant_user_role,
)


@pytest.mark.asyncio
async def test_invite_api_service_rejects_owner_role() -> None:
    engine = create_database_engine(get_settings().database_url)
    try:
        with pytest.raises(AuthorizationError, match="OWNER"):
            await invite_tenant_user(
                create_session_factory(engine),
                email="blocked@example.com",
                role=UserRole.OWNER,
                tenant_id=uuid4(),
            )
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_rls_limits_business_rows_to_the_active_tenant() -> None:
    engine = create_database_engine(get_settings().database_url)
    session_factory = create_session_factory(engine)
    async with session_factory() as session:
        default_tenant_id = await session.scalar(
            select(Tenant.id).where(Tenant.slug == "default-company")
        )
        owner_id = await session.scalar(
            select(UserTenantAccess.user_id)
            .where(UserTenantAccess.role == UserRole.OWNER)
            .limit(1)
        )
    assert default_tenant_id is not None
    assert owner_id is not None
    test_tenant = Tenant(name="RLS test tenant", slug=f"rls-test-{uuid4().hex}")
    try:
        async with session_factory() as session:
            session.add(test_tenant)
            await session.commit()

        context_token = current_tenant_id.set(test_tenant.id)
        try:
            async with session_factory() as session:
                session.add(
                    DocumentChunk(
                        tenant_id=test_tenant.id,
                        business_id=str(uuid4()),
                        content="isolated tenant content",
                        embedding=[0.0] * 1536,
                        extra_metadata={"source": "rls-test"},
                    )
                )
                session.add(
                    ExecutionTrace(
                        tenant_id=test_tenant.id,
                        requested_by_id=owner_id,
                        status="completed",
                        started_at=datetime.now(UTC),
                        llm_calls=[],
                        tool_calls=[],
                        reasoning_steps=[],
                    )
                )
                await session.commit()
        finally:
            current_tenant_id.reset(context_token)

        default_context = current_tenant_id.set(default_tenant_id)
        try:
            async with session_factory() as session:
                active_role = await session.scalar(text("SELECT current_user"))
                visible_rows = await session.scalar(
                    select(func.count(DocumentChunk.id)).where(
                        DocumentChunk.tenant_id == test_tenant.id
                    )
                )
            assert active_role == "bhairav_app"
            assert visible_rows == 0
            async with session_factory() as session:
                visible_traces = await session.scalar(
                    select(func.count(ExecutionTrace.id)).where(
                        ExecutionTrace.tenant_id == test_tenant.id
                    )
                )
            assert visible_traces == 0
        finally:
            current_tenant_id.reset(default_context)

        tenant_context = current_tenant_id.set(test_tenant.id)
        try:
            async with session_factory() as session:
                visible_rows = await session.scalar(
                    select(func.count(DocumentChunk.id)).where(
                        DocumentChunk.tenant_id == test_tenant.id
                    )
                )
            assert visible_rows == 1
            async with session_factory() as session:
                visible_traces = await session.scalar(
                    select(func.count(ExecutionTrace.id)).where(
                        ExecutionTrace.tenant_id == test_tenant.id
                    )
                )
            assert visible_traces == 1
        finally:
            current_tenant_id.reset(tenant_context)
    finally:
        cleanup_context = current_tenant_id.set(test_tenant.id)
        try:
            async with session_factory() as session:
                tenant = await session.get(Tenant, test_tenant.id)
                if tenant is not None:
                    await session.delete(tenant)
                    await session.commit()
        finally:
            current_tenant_id.reset(cleanup_context)
            await engine.dispose()


@pytest.mark.asyncio
async def test_owner_can_create_tenant_with_default_agent_scopes() -> None:
    engine = create_database_engine(get_settings().database_url)
    session_factory = create_session_factory(engine)
    async with session_factory() as session:
        owner_id = await session.scalar(
            select(UserTenantAccess.user_id)
            .where(UserTenantAccess.role == UserRole.OWNER)
            .limit(1)
        )
    assert owner_id is not None
    tenant = None
    try:
        tenant = await create_tenant_for_owner(
            session_factory,
            owner_id=owner_id,
            name="Scoped integration test",
            domain=f"{uuid4().hex}.example.test",
        )
        assert tenant.domain is not None
        scope_context = current_tenant_id.set(tenant.id)
        try:
            async with session_factory() as session:
                scope_count = await session.scalar(
                    select(func.count())
                    .select_from(AgentScope)
                    .where(AgentScope.tenant_id == tenant.id)
                )
            assert scope_count == 5
        finally:
            current_tenant_id.reset(scope_context)
    finally:
        if tenant is not None:
            cleanup_context = current_tenant_id.set(tenant.id)
            try:
                async with session_factory() as session:
                    created_tenant = await session.get(Tenant, tenant.id)
                    if created_tenant is not None:
                        await session.delete(created_tenant)
                        await session.commit()
            finally:
                current_tenant_id.reset(cleanup_context)
        await engine.dispose()


@pytest.mark.asyncio
async def test_tenant_user_roles_can_be_managed_without_owner_escalation() -> None:
    engine = create_database_engine(get_settings().database_url)
    session_factory = create_session_factory(engine)
    async with session_factory() as session:
        tenant_id = await session.scalar(
            select(Tenant.id).where(Tenant.slug == "default-company")
        )
        owner_id = await session.scalar(
            select(UserTenantAccess.user_id)
            .where(UserTenantAccess.role == UserRole.OWNER)
            .limit(1)
        )
    assert tenant_id is not None
    assert owner_id is not None
    context_token = current_tenant_id.set(tenant_id)
    email = f"tenant-user-{uuid4().hex}@example.test"
    invited_user_id = None
    try:
        invitation = await invite_tenant_user(
            session_factory,
            email=email,
            role=UserRole.MEMBER,
            tenant_id=tenant_id,
        )
        invited_user_id = invitation.user_id
        assert invitation.temporary_password

        updated_role = await update_tenant_user_role(
            session_factory,
            actor_user_id=owner_id,
            user_id=invitation.user_id,
            tenant_id=tenant_id,
            role=UserRole.ADMIN,
        )
        assert updated_role is UserRole.ADMIN
        with pytest.raises(AuthorizationError, match="OWNER"):
            await update_tenant_user_role(
                session_factory,
                actor_user_id=owner_id,
                user_id=invitation.user_id,
                tenant_id=tenant_id,
                role=UserRole.OWNER,
            )

        await revoke_tenant_user_access(
            session_factory,
            actor_user_id=owner_id,
            user_id=invitation.user_id,
            tenant_id=tenant_id,
        )
        async with session_factory() as session:
            access = await session.scalar(
                select(UserTenantAccess).where(
                    UserTenantAccess.user_id == invitation.user_id,
                    UserTenantAccess.tenant_id == tenant_id,
                )
            )
            invited_user = await session.get(User, invitation.user_id)
        assert access is None
        assert invited_user is not None and not invited_user.is_active
    finally:
        if invited_user_id is not None:
            async with session_factory() as session:
                invited_user = await session.get(User, invited_user_id)
                if invited_user is not None:
                    await session.delete(invited_user)
                    await session.commit()
        current_tenant_id.reset(context_token)
        await engine.dispose()
