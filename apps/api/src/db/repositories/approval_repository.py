from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from src.db.models.approval import Approval


async def get_or_create_pending_approval(
    *,
    session_factory: async_sessionmaker,
    conversation_id: UUID,
    requested_by_id: UUID,
    action_type: str,
    action: dict[str, object],
    graph_thread_id: str,
    action_id: str,
    tenant_id: UUID,
) -> UUID:
    async with session_factory() as session:
        result = await session.execute(
            select(Approval).where(
                Approval.conversation_id == conversation_id,
                Approval.requested_by_id == requested_by_id,
                Approval.action_type == action_type,
                Approval.tenant_id == tenant_id,
            )
        )
        for approval in result.scalars():
            if (
                approval.payload.get("__graph_thread_id") == graph_thread_id
                and approval.payload.get("__action_id") == action_id
            ):
                return approval.id

        payload = dict(action)
        payload["__graph_thread_id"] = graph_thread_id
        payload["__action_id"] = action_id
        approval = Approval(
            conversation_id=conversation_id,
            tenant_id=tenant_id,
            requested_by_id=requested_by_id,
            action_type=action_type,
            payload=payload,
            status="pending",
        )
        session.add(approval)
        await session.commit()
        await session.refresh(approval)
        return approval.id


async def get_approval_status(
    *,
    session_factory: async_sessionmaker,
    approval_id: UUID,
    graph_thread_id: str,
    action_id: str,
    tenant_id: UUID,
) -> str:
    async with session_factory() as session:
        approval = await session.scalar(
            select(Approval).where(
                Approval.id == approval_id,
                Approval.tenant_id == tenant_id,
            )
        )
        if approval is None:
            raise RuntimeError("Approval record no longer exists")
        if (
            approval.payload.get("__graph_thread_id") != graph_thread_id
            or approval.payload.get("__action_id") != action_id
        ):
            raise RuntimeError("Approval record does not match the resumed action")
        return approval.status
