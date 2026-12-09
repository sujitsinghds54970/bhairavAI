from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.tenant_context import current_tenant_id
from src.db.models.subscription_plan import SubscriptionPlan
from src.schemas.billing import SubscriptionPlanRead, SubscriptionPlanWrite


class SubscriptionPlanService:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self.session_factory = session_factory

    async def list_for_tenant(
        self,
        tenant_id: UUID,
        *,
        active_only: bool,
    ) -> list[SubscriptionPlanRead]:
        context_token = current_tenant_id.set(tenant_id)
        try:
            async with self.session_factory() as session:
                statement = select(SubscriptionPlan).where(
                    SubscriptionPlan.tenant_id == tenant_id
                )
                if active_only:
                    statement = statement.where(SubscriptionPlan.is_active.is_(True))
                rows = await session.scalars(statement.order_by(SubscriptionPlan.price_cents))
                return [SubscriptionPlanRead.model_validate(row) for row in rows]
        finally:
            current_tenant_id.reset(context_token)

    async def create(
        self,
        tenant_id: UUID,
        values: SubscriptionPlanWrite,
    ) -> SubscriptionPlanRead:
        context_token = current_tenant_id.set(tenant_id)
        try:
            async with self.session_factory() as session, session.begin():
                record = SubscriptionPlan(tenant_id=tenant_id, **values.model_dump())
                session.add(record)
                await session.flush()
                await session.refresh(record)
                return SubscriptionPlanRead.model_validate(record)
        except IntegrityError as exc:
            raise ValueError("A plan with this name or Stripe Price ID already exists.") from exc
        finally:
            current_tenant_id.reset(context_token)

    async def update(
        self,
        tenant_id: UUID,
        plan_id: UUID,
        values: SubscriptionPlanWrite,
    ) -> SubscriptionPlanRead:
        context_token = current_tenant_id.set(tenant_id)
        try:
            async with self.session_factory() as session, session.begin():
                record = await session.scalar(
                    select(SubscriptionPlan).where(
                        SubscriptionPlan.id == plan_id,
                        SubscriptionPlan.tenant_id == tenant_id,
                    )
                )
                if record is None:
                    raise ValueError("Subscription plan was not found.")
                for key, value in values.model_dump().items():
                    setattr(record, key, value)
                await session.flush()
                await session.refresh(record)
                return SubscriptionPlanRead.model_validate(record)
        except IntegrityError as exc:
            raise ValueError("A plan with this name or Stripe Price ID already exists.") from exc
        finally:
            current_tenant_id.reset(context_token)

    async def deactivate(self, tenant_id: UUID, plan_id: UUID) -> None:
        context_token = current_tenant_id.set(tenant_id)
        try:
            async with self.session_factory() as session, session.begin():
                record = await session.scalar(
                    select(SubscriptionPlan).where(
                        SubscriptionPlan.id == plan_id,
                        SubscriptionPlan.tenant_id == tenant_id,
                    )
                )
                if record is None:
                    raise ValueError("Subscription plan was not found.")
                record.is_active = False
        finally:
            current_tenant_id.reset(context_token)
