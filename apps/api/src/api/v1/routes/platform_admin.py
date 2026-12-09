from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select

from src.api.dependencies import require_role
from src.db.models.tenant import Tenant

router = APIRouter(dependencies=[Depends(require_role("SUPER_ADMIN"))])


@router.get("/overview")
async def get_platform_overview(request: Request) -> dict[str, int]:
    async with request.app.state.session_factory() as session:
        tenant_count = await session.scalar(select(func.count(Tenant.id)))
    return {"tenant_count": tenant_count or 0}
