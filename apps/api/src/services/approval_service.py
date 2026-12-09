from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.agents.tools.registry import get_tool
from src.core.exceptions import ConflictError, ResourceNotFoundError
from src.db.models.approval import Approval
from src.db.models.conversation import Conversation

ApprovalDecision = Literal["approved", "rejected"]


async def list_approvals(
    session: AsyncSession,
    *,
    user_id: UUID,
    tenant_id: UUID,
    limit: int = 50,
    offset: int = 0,
) -> list[Approval]:
    result = await session.execute(
        select(Approval)
        .join(Conversation, Approval.conversation_id == Conversation.id)
        .where(
            Conversation.tenant_id == tenant_id,
            Approval.tenant_id == tenant_id,
        )
        .order_by(Approval.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(result.scalars().all())


async def decide_approval(
    session: AsyncSession,
    *,
    approval_id: UUID,
    user_id: UUID,
    tenant_id: UUID,
    decision: ApprovalDecision,
    reason: str | None,
) -> tuple[Approval, str]:
    result = await session.execute(
        select(Approval)
        .join(Conversation, Approval.conversation_id == Conversation.id)
        .where(
            Approval.id == approval_id,
            Approval.tenant_id == tenant_id,
            Conversation.tenant_id == tenant_id,
        )
        .with_for_update()
    )
    approval = result.scalar_one_or_none()
    if approval is None:
        raise ResourceNotFoundError("Approval not found")
    graph_thread_id = approval.payload.get("__graph_thread_id")
    if not isinstance(graph_thread_id, str) or not graph_thread_id:
        raise RuntimeError("Approval record has no associated graph thread")
    if approval.status != "pending":
        if approval.status == decision and approval.decided_by_id == user_id:
            return approval, graph_thread_id
        raise ConflictError(f"Approval is already {approval.status}")
    if decision == "approved":
        action_data = {
            key: value
            for key, value in approval.payload.items()
            if not key.startswith("__") and key not in {"tool_name", "risk_level"}
        }
        try:
            get_tool(approval.action_type).input_schema.model_validate(action_data)
        except ValidationError as exc:
            missing = sorted(
                str(error["loc"][0])
                for error in exc.errors()
                if error["type"] == "missing" and error["loc"]
            )
            reason = (
                f"Missing required action details: {', '.join(missing)}"
                if missing
                else ("The proposed action has invalid details")
            )
            raise ConflictError(reason) from exc

    approval.status = decision
    approval.decided_by_id = user_id
    approval.decision_reason = reason
    approval.decided_at = datetime.now(UTC)
    await session.commit()
    await session.refresh(approval)
    return approval, graph_thread_id
