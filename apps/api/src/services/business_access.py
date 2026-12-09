from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.exceptions import ResourceNotFoundError
from src.db.models.business import Business


async def require_business_access(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    user_id: UUID,
    business_id: str,
    tenant_id: UUID,
) -> str:
    try:
        parsed_business_id = UUID(business_id)
    except ValueError as exc:
        raise ResourceNotFoundError("Business not found") from exc

    async with session_factory() as session:
        business = await session.scalar(
            select(Business).where(
                Business.id == parsed_business_id,
                Business.tenant_id == tenant_id,
            )
        )
    if business is None:
        raise ResourceNotFoundError("Business not found")
    return str(business.id)
