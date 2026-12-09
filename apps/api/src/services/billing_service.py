from datetime import UTC, date, datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.tenant_context import current_tenant_id
from src.db.models.stripe_subscription import StripeSubscription
from src.db.models.user_usage import UserUsage

FREE_MONTHLY_TOKEN_LIMIT = 100_000


def _period_start() -> date:
    now = datetime.now(UTC)
    return date(now.year, now.month, 1)


async def record_token_usage(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    user_id: UUID,
    tenant_id: UUID,
    tokens_used: int,
) -> None:
    if tokens_used <= 0:
        return
    context_token = current_tenant_id.set(tenant_id)
    try:
        async with session_factory() as session:
            statement = insert(UserUsage).values(
                user_id=user_id,
                tenant_id=tenant_id,
                period_start=_period_start(),
                tokens_used=tokens_used,
            )
            await session.execute(
                statement.on_conflict_do_update(
                    constraint="uq_user_usage_user_tenant_period",
                    set_={
                        "tokens_used": UserUsage.tokens_used + statement.excluded.tokens_used,
                        "updated_at": func.now(),
                    },
                )
            )
            await session.commit()
    finally:
        current_tenant_id.reset(context_token)


async def get_usage_summary(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    user_id: UUID,
    tenant_id: UUID,
) -> dict[str, int | str]:
    context_token = current_tenant_id.set(tenant_id)
    try:
        async with session_factory() as session:
            tokens_used = await session.scalar(
                select(UserUsage.tokens_used).where(
                    UserUsage.user_id == user_id,
                    UserUsage.tenant_id == tenant_id,
                    UserUsage.period_start == _period_start(),
                )
            )
            subscription = await session.scalar(
                select(StripeSubscription).where(
                    StripeSubscription.user_id == user_id,
                    StripeSubscription.tenant_id == tenant_id,
                )
            )
    finally:
        current_tenant_id.reset(context_token)
    used = tokens_used or 0
    has_paid_plan = bool(
        subscription
        and subscription.plan.casefold() != "free"
        and subscription.status in {"active", "trialing", "manual"}
    )
    return {
        "plan": subscription.plan.title() if has_paid_plan and subscription else "Free",
        "period_start": _period_start().isoformat(),
        "tokens_used": used,
        "monthly_token_limit": 0 if has_paid_plan else FREE_MONTHLY_TOKEN_LIMIT,
        "tokens_remaining": 0 if has_paid_plan else max(FREE_MONTHLY_TOKEN_LIMIT - used, 0),
    }
