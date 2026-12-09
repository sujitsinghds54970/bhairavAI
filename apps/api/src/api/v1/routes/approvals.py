from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from langgraph.types import Command
from sqlalchemy.ext.asyncio import async_sessionmaker

from src.api.dependencies import get_current_tenant, get_current_user, require_role
from src.schemas.approval import ApprovalDecisionRequest, ApprovalRead
from src.services.approval_service import decide_approval, list_approvals

router = APIRouter(dependencies=[Depends(get_current_tenant)])
ApprovalUser = Annotated[UUID, Depends(require_role("OWNER", "ADMIN"))]
AuthenticatedUser = Annotated[UUID, Depends(get_current_user)]


@router.get("", response_model=list[ApprovalRead], summary="List approvals")
async def get_approvals(
    request: Request,
    user: AuthenticatedUser,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[ApprovalRead]:
    session_factory: async_sessionmaker = request.app.state.session_factory
    async with session_factory() as session:
        approvals = await list_approvals(
            session,
            user_id=user,
            tenant_id=request.state.tenant_id,
            limit=limit,
            offset=offset,
        )
        return [ApprovalRead.model_validate(approval) for approval in approvals]


@router.post("/{approval_id}/decision", response_model=ApprovalRead)
async def post_approval_decision(
    approval_id: UUID,
    body: ApprovalDecisionRequest,
    request: Request,
    user: ApprovalUser,
) -> ApprovalRead:
    session_factory: async_sessionmaker = request.app.state.session_factory
    async with session_factory() as session:
        approval, graph_thread_id = await decide_approval(
            session,
            approval_id=approval_id,
            user_id=user,
            tenant_id=request.state.tenant_id,
            decision=body.decision,
            reason=body.reason,
        )

    graph_config = {
        "configurable": {
            "thread_id": graph_thread_id,
            "session_factory": session_factory,
            "actor_user_id": str(user),
            "conversation_id": str(approval.conversation_id),
            "business_id": "",
            "tenant_id": str(request.state.tenant_id),
        }
    }
    await request.app.state.graph.ainvoke(
        Command(
            resume={
                "approval_id": str(approval.id),
                "decision": body.decision,
            }
        ),
        config=graph_config,
    )
    return ApprovalRead.model_validate(approval)
