from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request

from src.api.dependencies import get_current_tenant, get_current_user
from src.schemas.feedback import FeedbackCreate, FeedbackRead
from src.services.feedback_service import FeedbackService

router = APIRouter(dependencies=[Depends(get_current_tenant)])
AuthenticatedUser = Annotated[UUID, Depends(get_current_user)]


@router.post("", response_model=FeedbackRead, status_code=201)
async def submit_feedback(
    body: FeedbackCreate,
    request: Request,
    user_id: AuthenticatedUser,
) -> FeedbackRead:
    try:
        return await FeedbackService(request.app.state.session_factory).record(
            tenant_id=request.state.tenant_id,
            user_id=user_id,
            values=body,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
