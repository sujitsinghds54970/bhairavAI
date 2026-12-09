from datetime import UTC, datetime, timedelta
from uuid import UUID

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from src.core.tenant_context import current_tenant_id
from src.db.models.stripe_subscription import StripeSubscription

PUBLIC_CHAT_LIMIT = 5
PUBLIC_CHAT_WINDOW_SECONDS = 60 * 60
REGISTERED_PUBLIC_CHAT_LIMIT = 100
PUBLIC_IMAGE_WINDOW_SECONDS = 60 * 60 * 24


async def enforce_public_chat_limit(redis: Redis, key: str) -> None:
    redis_key = f"public:chat:{key}"
    count = await redis.incr(redis_key)
    if count == 1:
        await redis.expire(redis_key, PUBLIC_CHAT_WINDOW_SECONDS)
    if count > PUBLIC_CHAT_LIMIT:
        raise PublicQuotaExceeded("Free accounts can send 5 chats per hour.")


async def enforce_registered_public_chat_limit(redis: Redis, user_id: str) -> None:
    now = datetime.now(UTC)
    next_day = datetime.combine(now.date() + timedelta(days=1), datetime.min.time(), tzinfo=UTC)
    seconds_until_reset = int((next_day - now).total_seconds())
    redis_key = f"public:chat:registered:{user_id}:{now.date().isoformat()}"
    count = await redis.incr(redis_key)
    if count == 1:
        await redis.expire(redis_key, seconds_until_reset)
    if count > REGISTERED_PUBLIC_CHAT_LIMIT:
        raise PublicQuotaExceeded(
            "Registered public accounts can send 100 chats per day."
        )


async def has_active_pro_subscription(
    session_factory: async_sessionmaker,
    *,
    user_id: UUID,
    tenant_id: UUID,
) -> bool:
    context_token = current_tenant_id.set(tenant_id)
    try:
        async with session_factory() as session:
            subscription = await session.scalar(
                select(StripeSubscription).where(
                    StripeSubscription.user_id == user_id,
                    StripeSubscription.tenant_id == tenant_id,
                )
            )
        return bool(
            subscription
            and subscription.plan.casefold() != "free"
            and subscription.status in {"active", "trialing", "manual"}
        )
    finally:
        current_tenant_id.reset(context_token)


class PublicQuotaExceeded(Exception):
    pass
