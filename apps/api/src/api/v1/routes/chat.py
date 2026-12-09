from collections.abc import AsyncIterator
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from openai import APIError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from src.agents.models import ModelRouter
from src.agents.tools.dataset_analysis import list_uploaded_datasets
from src.api.dependencies import get_current_tenant, get_current_user
from src.api.sse import with_sse_heartbeats as _with_sse_heartbeats
from src.core.exceptions import ResourceNotFoundError
from src.core.logging import get_logger
from src.core.rbac import is_public_agent_scope
from src.db.models.conversation import Conversation
from src.memory.memory_service import MemoryService
from src.schemas.chat import ChatMessageEdit, ChatRequest
from src.services.branding_service import BrandingService
from src.services.chat_service import edit_chat_message, prepare_chat, stream_chat
from src.services.model_config_service import (
    preferred_model_for_chat,
    preferred_pii_masking_for_chat,
)
from src.services.public_limits import (
    PublicQuotaExceeded,
    enforce_registered_public_chat_limit,
    has_active_pro_subscription,
)

router = APIRouter(dependencies=[Depends(get_current_tenant)])
AuthenticatedUser = Annotated[UUID, Depends(get_current_user)]
logger = get_logger(__name__)


async def _build_memory_context(
    memory_service: MemoryService,
    message: str,
    business_id: str | None,
    tenant_id: UUID,
) -> str:
    try:
        memories = await memory_service.search_memory(
            message,
            business_id,
            tenant_id=tenant_id,
            limit=5,
            include_tenant_memory=business_id is not None,
        )
    except APIError as exc:
        logger.warning(
            "chat_memory_search_unavailable",
            provider_error=type(exc).__name__,
            provider_status=getattr(exc, "status_code", None),
            provider_code=getattr(exc, "code", None),
        )
        return ""
    return "\n\n".join(
        f"[Memory {index}]\n{result['content']}"
        for index, result in enumerate(memories, start=1)
    )


@router.post("", summary="Stream a chat response")
async def create_chat_message(
    body: ChatRequest,
    request: Request,
    user: AuthenticatedUser,
    background_tasks: BackgroundTasks,
) -> StreamingResponse:
    if body.image_data and not ModelRouter(request.app.state.settings).has_vision_model():
        raise HTTPException(
            status_code=422,
            detail="Image understanding requires a configured OpenAI or Gemini model.",
        )
    public_mode = is_public_agent_scope(
        request.state.allowed_agents,
        request.state.allowed_tools,
    )
    preferred_model = await preferred_model_for_chat(
        request.app.state.session_factory,
        request.state.tenant_id,
        "PUBLIC" if public_mode else request.state.role.value,
    )
    pii_enabled = await preferred_pii_masking_for_chat(
        request.app.state.session_factory,
        request.state.tenant_id,
        request.app.state.settings.enable_pii_masking,
    )
    chat_settings = request.app.state.settings.model_copy(
        update={"enable_pii_masking": pii_enabled}
    )
    public_pro = False
    if public_mode:
        public_pro = await has_active_pro_subscription(
            request.app.state.session_factory,
            user_id=user,
            tenant_id=request.state.tenant_id,
        )
        if not public_pro:
            try:
                await enforce_registered_public_chat_limit(request.app.state.redis, str(user))
            except PublicQuotaExceeded as exc:
                raise HTTPException(status_code=429, detail=str(exc)) from exc
    session_factory: async_sessionmaker = request.app.state.session_factory
    conversation_id, user_id, thread_id = await prepare_chat(
        session_factory,
        user_id=user,
        conversation_id=body.conversation_id,
        business_id=body.business_id,
        tenant_id=request.state.tenant_id,
        title=body.message,
    )
    memory_context = (
        ""
        if public_mode
        else await _build_memory_context(
            MemoryService(session_factory, request.app.state.settings),
            body.message,
            str(body.business_id) if body.business_id is not None else None,
            request.state.tenant_id,
        )
    )
    dataset_files = (
        []
        if public_mode
        else await list_uploaded_datasets(
            request.app.state.redis,
            tenant_id=request.state.tenant_id,
            user_id=user_id,
            conversation_id=conversation_id,
        )
    )
    try:
        identity = await BrandingService(session_factory).get_public_settings(
            require_phone_otp_default=request.app.state.settings.require_phone_otp
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    events: AsyncIterator[str] = stream_chat(
        request.app.state.graph,
        session_factory=session_factory,
        conversation_id=conversation_id,
        user_id=user_id,
        business_id=body.business_id,
        tenant_id=request.state.tenant_id,
        user_role=request.state.role.value,
        allowed_agents=request.state.allowed_agents,
        allowed_tools=request.state.allowed_tools,
        graph_thread_id=thread_id,
        task=body.message,
        image_data=body.image_data,
        memory_context=memory_context,
        background_tasks=background_tasks,
        settings=chat_settings,
        redis_client=request.app.state.redis,
        dataset_files=dataset_files,
        public_pro=public_pro,
        allow_public_paid_models=identity.allow_public_paid_models,
        preferred_model=preferred_model,
        message_id=body.message_id,
        agent_identity=identity.model_dump(
            exclude={
                "allow_public_paid_models",
                "require_phone_otp",
                "logo_url",
                "favicon_url",
            }
        ),
    )
    return StreamingResponse(
        _with_sse_heartbeats(events),
        media_type="text/event-stream",
        background=background_tasks,
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.patch("/message/{message_id}")
async def update_chat_message(
    message_id: str,
    body: ChatMessageEdit,
    request: Request,
    user_id: AuthenticatedUser,
) -> dict[str, str]:
    thread_id = await edit_chat_message(
        request.app.state.graph,
        request.app.state.session_factory,
        user_id=user_id,
        tenant_id=request.state.tenant_id,
        conversation_id=body.conversation_id,
        message_id=message_id,
        message=body.message,
        image_data=body.image_data,
    )
    return {
        "conversation_id": str(body.conversation_id),
        "thread_id": thread_id,
        "message_id": str(message_id),
    }


@router.get("/history")
async def list_chat_history(
    request: Request,
    user_id: AuthenticatedUser,
) -> list[dict[str, object]]:
    session_factory: async_sessionmaker = request.app.state.session_factory
    async with session_factory() as session:
        conversations = (
            await session.scalars(
                select(Conversation)
                .where(
                    Conversation.user_id == user_id,
                    Conversation.tenant_id == request.state.tenant_id,
                )
                .order_by(
                    Conversation.last_message_at.desc().nullslast(),
                    Conversation.created_at.desc(),
                )
                .limit(100)
            )
        ).all()
    history: list[dict[str, object]] = []
    for conversation in conversations:
        thread_id = conversation.extra_data.get("graph_thread_id")
        if not isinstance(thread_id, str):
            continue
        history.append({
            "conversation_id": str(conversation.id),
            "thread_id": thread_id,
            "title": conversation.title or "New conversation",
            "created_at": conversation.created_at,
        })
    return history


async def _owned_conversation_for_thread(
    session_factory: async_sessionmaker,
    *,
    user_id: UUID,
    tenant_id: UUID,
    thread_id: str,
) -> Conversation:
    async with session_factory() as session:
        conversation = await session.scalar(
            select(Conversation).where(
                Conversation.user_id == user_id,
                Conversation.tenant_id == tenant_id,
                Conversation.extra_data["graph_thread_id"].as_string() == thread_id,
            )
        )
        if conversation is None:
            raise ResourceNotFoundError("Conversation not found")
        return conversation


@router.get("/history/{thread_id}")
async def get_chat_history(
    thread_id: str,
    request: Request,
    user_id: AuthenticatedUser,
) -> dict[str, object]:
    if len(thread_id) > 200:
        raise HTTPException(status_code=404, detail="Conversation not found")
    session_factory: async_sessionmaker = request.app.state.session_factory
    conversation = await _owned_conversation_for_thread(
        session_factory,
        user_id=user_id,
        tenant_id=request.state.tenant_id,
        thread_id=thread_id,
    )
    snapshot = await request.app.state.graph.aget_state(
        {"configurable": {"thread_id": thread_id}}
    )
    values = snapshot.values if snapshot is not None else {}
    messages: list[dict[str, str]] = []
    for message in values.get("messages", []):
        if not isinstance(message, (HumanMessage, AIMessage, SystemMessage)):
            continue
        if isinstance(message, AIMessage) and message.tool_calls:
            continue
        content = message.content
        image_data = ""
        if isinstance(content, list):
            text_parts: list[str] = []
            for block in content:
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "text" and isinstance(block.get("text"), str):
                    text_parts.append(block["text"])
                image_url = block.get("image_url")
                if isinstance(image_url, dict) and isinstance(image_url.get("url"), str):
                    if image_url["url"].startswith("data:image/"):
                        image_data = image_url["url"]
            content_text = "\n".join(text_parts)
        else:
            content_text = str(content)
        if content_text.strip():
            item = {
                "id": str(message.id or len(messages)),
                "role": "user" if isinstance(message, HumanMessage) else "assistant",
                "content": content_text,
            }
            if image_data:
                item["image_data"] = image_data
            messages.append(item)
    artifacts = values.get("artifacts", [])
    return {
        "conversation_id": str(conversation.id),
        "thread_id": thread_id,
        "messages": messages,
        "artifacts": artifacts if isinstance(artifacts, list) else [],
    }


@router.delete("/history/{thread_id}", status_code=204)
async def delete_chat_history(
    thread_id: str,
    request: Request,
    user_id: AuthenticatedUser,
) -> None:
    if len(thread_id) > 200:
        raise HTTPException(status_code=404, detail="Conversation not found")
    session_factory: async_sessionmaker = request.app.state.session_factory
    conversation = await _owned_conversation_for_thread(
        session_factory,
        user_id=user_id,
        tenant_id=request.state.tenant_id,
        thread_id=thread_id,
    )
    await request.app.state.checkpointer.adelete_thread(thread_id)
    async with session_factory() as session, session.begin():
        record = await session.get(Conversation, conversation.id)
        if (
            record is not None
            and record.user_id == user_id
            and record.tenant_id == request.state.tenant_id
        ):
            await session.delete(record)
