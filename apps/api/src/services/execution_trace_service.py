from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.tenant_context import current_tenant_id
from src.db.models.execution_trace import ExecutionTrace


async def store_execution_trace(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    tenant_id: UUID,
    conversation_id: UUID,
    requested_by_id: UUID,
    status: str,
    started_at: datetime,
    completed_at: datetime,
    llm_calls: list[dict[str, Any]],
    tool_calls: list[dict[str, Any]],
    reasoning_steps: list[dict[str, Any]],
    final_outcome: str | None,
    error_message: str | None = None,
) -> UUID:
    context_token = current_tenant_id.set(tenant_id)
    trace_id = uuid4()
    try:
        async with session_factory() as session:
            session.add(
                ExecutionTrace(
                    id=trace_id,
                    tenant_id=tenant_id,
                    conversation_id=conversation_id,
                    requested_by_id=requested_by_id,
                    status=status,
                    started_at=started_at,
                    completed_at=completed_at,
                    llm_calls=llm_calls,
                    tool_calls=tool_calls,
                    reasoning_steps=reasoning_steps,
                    final_outcome=final_outcome,
                    error_message=error_message,
                )
            )
            await session.commit()
        return trace_id
    finally:
        current_tenant_id.reset(context_token)


async def append_execution_trace_llm_calls(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    tenant_id: UUID,
    trace_id: UUID,
    llm_calls: list[dict[str, Any]],
) -> None:
    if not llm_calls:
        return
    context_token = current_tenant_id.set(tenant_id)
    try:
        async with session_factory() as session:
            trace_record = await session.scalar(
                select(ExecutionTrace).where(
                    ExecutionTrace.id == trace_id,
                    ExecutionTrace.tenant_id == tenant_id,
                )
            )
            if trace_record is None:
                raise RuntimeError("The execution trace is no longer available")
            trace_record.llm_calls = [*trace_record.llm_calls, *llm_calls]
            await session.commit()
    finally:
        current_tenant_id.reset(context_token)
