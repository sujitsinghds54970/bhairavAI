from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from slowapi.util import get_remote_address

from src.api.v1.routes.auth import limiter
from src.schemas.branding import SharedConversationCreate, SharedConversationRead
from src.services.shared_conversation_service import SharedConversationService

router = APIRouter()


@router.post("", status_code=201)
@limiter.limit("3/hour", key_func=get_remote_address)
async def create_shared_conversation(
    body: SharedConversationCreate,
    request: Request,
) -> dict[str, str]:
    conversation_id = await SharedConversationService(request.app.state.session_factory).create(
        body
    )
    return {"id": str(conversation_id)}


@router.get("/{conversation_id}", response_model=SharedConversationRead)
async def get_shared_conversation(
    conversation_id: UUID,
    request: Request,
) -> SharedConversationRead:
    conversation = await SharedConversationService(request.app.state.session_factory).get(
        conversation_id
    )
    if conversation is None:
        raise HTTPException(status_code=404, detail="Shared conversation not found.")
    return conversation
