from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select

from src.api.dependencies import get_current_tenant, require_role
from src.db.models.execution_trace import ExecutionTrace
from src.schemas.audit import ExecutionTraceRead

router = APIRouter(dependencies=[Depends(get_current_tenant)])


@router.get("/traces", response_model=list[ExecutionTraceRead])
async def list_execution_traces(
    request: Request,
    _user_id: Annotated[UUID, Depends(require_role("OWNER", "ADMIN"))],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[ExecutionTraceRead]:
    statement = (
        select(ExecutionTrace)
        .where(ExecutionTrace.tenant_id == request.state.tenant_id)
        .order_by(ExecutionTrace.created_at.desc())
        .limit(limit)
    )
    async with request.app.state.session_factory() as session:
        traces = (await session.scalars(statement)).all()
    return [ExecutionTraceRead.model_validate(trace) for trace in traces]
