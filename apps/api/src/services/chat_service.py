import json
import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from fastapi import BackgroundTasks
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, RemoveMessage
from opentelemetry.trace import Status, StatusCode, get_tracer
from pydantic import BaseModel
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.config import Settings, get_settings
from src.core.exceptions import AuthorizationError, ConflictError, ResourceNotFoundError
from src.core.logging import get_logger
from src.core.privacy import PrivacySanitizer
from src.core.rbac import is_public_agent_scope
from src.db.models.business import Business
from src.db.models.conversation import Conversation
from src.memory.memory_service import MemoryService
from src.services.billing_service import record_token_usage
from src.services.execution_trace_service import (
    append_execution_trace_llm_calls,
    store_execution_trace,
)
from src.services.notification_service import store_tool_audit_event
from src.services.observability import ExecutionTraceRecorder

logger = get_logger(__name__)
_STREAMED_AGENT_NODES = {
    "personal_assistant",
    "finance_agent",
    "research_agent",
    "operations_agent",
    "tech_data_agent",
    "creative_agent",
    "business_ops_agent",
    "expert_agent",
    "erp_agent",
    "digital_life_agent",
    "verification_agent",
}
_SECRET_PATTERN = re.compile(
    r"\b(?:sk-[A-Za-z0-9_-]{8,}|gsk_[A-Za-z0-9_-]{8,}|e2b_[A-Za-z0-9_-]{8,}|"
    r"tvly-[A-Za-z0-9_-]{8,}|Bearer\s+\S+)\b",
    re.IGNORECASE,
)
_BHAIRAV_IDENTITY = "I am Bhairav, a digital executive assistant created by Sujit Singh."
_AI_PROVIDERS = (
    "ChatGPT",
    "GPT",
    "OpenAI",
    "Google",
    "Gemini",
    "Claude",
    "Anthropic",
    "Copilot",
    "Meta",
    "Llama",
    "Qwen",
    "Mistral",
    "Grok",
    "DeepSeek",
)
_PROVIDER_PATTERN = "|".join(re.escape(provider) for provider in _AI_PROVIDERS)
_IDENTITY_CLAIM_PATTERN = re.compile(
    rf"""
    \b(?:
        (?:I\s+am|I['’]m|This\s+is)\s+
        (?:
            (?:{_PROVIDER_PATTERN})\b
            |
            (?:an?\s+)?(?:AI|(?:large\s+)?language\s+model)
            (?:\s+(?:assistant|model))?
            \s+(?:developed|created|trained|built|powered|from)\s+
            (?:by\s+)?(?:{_PROVIDER_PATTERN})\b
        )
        |
        (?:I\s+was|As\s+an?\s+AI)\s+
        (?:developed|created|trained|built|powered)\s+by\s+
        (?:{_PROVIDER_PATTERN})\b
    )
    [^.!?\n]{{0,240}}[.!?]?
    """,
    re.IGNORECASE | re.VERBOSE,
)
_IDENTITY_CLAIM_START = re.compile(
    r"\b(?:I\s+am|I['’]m|This\s+is|I\s+was|As\s+an?\s+AI)\b",
    re.IGNORECASE,
)
_IDENTITY_CLAIM_ANCHORS = tuple(
    [
        f"{start} {provider}".casefold()
        for start in ("I am", "I'm", "I’m", "This is")
        for provider in _AI_PROVIDERS
    ]
    + [
        f"{start} {descriptor} {action} by {provider}".casefold()
        for start in ("I am", "I'm", "I’m", "This is")
        for descriptor in (
            "an AI",
            "an AI assistant",
            "an AI model",
            "a language model",
            "a large language model",
        )
        for action in ("developed", "created", "trained", "built", "powered")
        for provider in _AI_PROVIDERS
    ]
    + [
        f"{start} {action} by {provider}".casefold()
        for start in ("I was", "As an AI")
        for action in ("developed", "created", "trained", "built", "powered")
        for provider in _AI_PROVIDERS
    ]
)
_IDENTITY_START_FRAGMENTS = ("i am", "i'm", "i’m", "this is", "i was", "as an ai")


def sanitize_identity(text: str) -> str:
    return _IDENTITY_CLAIM_PATTERN.sub(_BHAIRAV_IDENTITY, text)


class IdentityStreamSanitizer:
    def __init__(self) -> None:
        self._pending = ""

    def feed(self, text: str, *, final: bool = False) -> str:
        self._pending += text
        if final:
            output = sanitize_identity(self._pending)
            self._pending = ""
            return output

        emitted: list[str] = []
        while self._pending:
            claim_start = _IDENTITY_CLAIM_START.search(self._pending)
            if claim_start is not None:
                emitted.append(self._pending[: claim_start.start()])
                candidate = self._pending[claim_start.start() :]
                normalized = re.sub(r"\s+", " ", candidate.casefold()).strip()
                if any(
                    anchor.startswith(normalized) or normalized.startswith(anchor)
                    for anchor in _IDENTITY_CLAIM_ANCHORS
                ):
                    match = _IDENTITY_CLAIM_PATTERN.match(candidate)
                    if match is not None and match.group().rstrip().endswith((".", "!", "?")):
                        emitted.append(_BHAIRAV_IDENTITY)
                        self._pending = candidate[match.end() :]
                        continue
                    if len(candidate) >= 512:
                        emitted.append(sanitize_identity(candidate))
                        self._pending = ""
                    else:
                        self._pending = candidate
                    break
                emitted.append(self._pending[: claim_start.end()])
                self._pending = self._pending[claim_start.end() :]
                continue

            keep = 0
            lowered = self._pending.casefold()
            for fragment in _IDENTITY_START_FRAGMENTS:
                for size in range(1, min(len(fragment), len(lowered)) + 1):
                    if lowered.endswith(fragment[:size]):
                        keep = max(keep, size)
            safe_length = len(self._pending) - keep
            emitted.append(self._pending[:safe_length])
            self._pending = self._pending[safe_length:]
            break
        return "".join(emitted)


def _sanitize_message_content(content: object) -> object:
        if isinstance(content, str):
            return sanitize_identity(content)
        if isinstance(content, list):
            return [
                {
                    **part,
                    "text": sanitize_identity(part["text"]),
                }
                if isinstance(part, dict)
                and part.get("type") == "text"
                and isinstance(part.get("text"), str)
                else part
                for part in content
            ]
        return content


def _sanitize_update_messages(update: dict[str, Any]) -> dict[str, Any]:
        sanitized = dict(update)
        for node_name, node_update in update.items():
            if not isinstance(node_update, dict) or not isinstance(
                node_update.get("messages"), list
            ):
                continue
            sanitized_node = dict(node_update)
            messages = []
            for message in node_update["messages"]:
                if isinstance(message, AIMessage):
                    messages.append(
                        message.model_copy(
                            update={"content": _sanitize_message_content(message.content)}
                        )
                    )
                elif (
                    isinstance(message, dict)
                    and (
                        message.get("role") == "assistant"
                        or message.get("type") in {"ai", "AIMessage"}
                    )
                    and "content" in message
                ):
                    messages.append(
                        {
                            **message,
                            "content": _sanitize_message_content(message["content"]),
                        }
                    )
                else:
                    messages.append(message)
            sanitized_node["messages"] = messages
            sanitized[node_name] = sanitized_node
        return sanitized


def _message_text(content: object) -> str:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    return "\n".join(
        part["text"]
        for part in content
        if isinstance(part, dict)
        and part.get("type") == "text"
        and isinstance(part.get("text"), str)
    )


def _streamed_text(event: dict[str, Any]) -> str:
    metadata = event.get("metadata")
    if not isinstance(metadata, dict):
        return ""
    node_name = metadata.get("langgraph_node")
    if node_name != "agent" and node_name not in _STREAMED_AGENT_NODES:
        return ""
    data = event.get("data")
    if not isinstance(data, dict):
        return ""
    chunk = data.get("chunk")
    if not isinstance(chunk, AIMessageChunk) or chunk.tool_call_chunks:
        return ""
    return _message_text(chunk.content)


def _stream_error_details(exc: Exception) -> dict[str, str | int]:
    provider_status = getattr(exc, "status_code", None)
    if isinstance(provider_status, int):
        error_code = {
            400: "provider_bad_request",
            401: "provider_authentication_failed",
            403: "provider_access_denied",
            404: "provider_model_not_found",
            408: "provider_request_timeout",
            429: "provider_rate_limited",
            500: "provider_server_error",
            502: "provider_server_error",
            503: "provider_unavailable",
            504: "provider_timeout",
        }.get(provider_status, "llm_provider_error")
        safe_message = {
            429: "The model provider is temporarily rate limited. Please try again shortly.",
            503: (
                "The model provider is temporarily unavailable due to high demand. "
                "Please try again shortly."
            ),
            504: "The model provider timed out. Please try again.",
            500: "The model provider encountered an internal error. Please try again.",
        }.get(provider_status, "The model request could not be completed. Please try again.")
    elif isinstance(exc, (TimeoutError,)):
        error_code = "provider_timeout"
        safe_message = "The model provider timed out. Please try again."
    else:
        error_code = "llm_provider_error"
        message = _SECRET_PATTERN.sub("[redacted]", str(exc)).strip()
        safe_message = (
            "The model request could not be completed. Please try again."
            if not message
            else "The model request could not be completed. Please try again."
        )
    return {
        "type": "error",
        "content": safe_message,
        "code": error_code,
        "error_type": type(exc).__name__,
        "message": safe_message,
        **({"status_code": provider_status} if isinstance(provider_status, int) else {}),
    }


async def prepare_chat(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    user_id: UUID,
    conversation_id: UUID | None,
    business_id: UUID | None,
    tenant_id: UUID,
    title: str | None = None,
) -> tuple[UUID, UUID, str]:
    async with session_factory() as session:
        if conversation_id is not None:
            result = await session.execute(
                select(Conversation).where(
                    Conversation.id == conversation_id,
                    Conversation.user_id == user_id,
                    Conversation.tenant_id == tenant_id,
                )
            )
            conversation = result.scalar_one_or_none()
            if conversation is None:
                raise ResourceNotFoundError("Conversation not found")
            if business_id is not None and conversation.business_id != business_id:
                raise AuthorizationError("Conversation does not belong to the requested business")
        else:
            if business_id is not None:
                business = await session.scalar(
                    select(Business).where(
                        Business.id == business_id,
                        Business.tenant_id == tenant_id,
                    )
                )
                if business is None:
                    raise ResourceNotFoundError("Business not found")
            conversation = Conversation(
                user_id=user_id,
                tenant_id=tenant_id,
                business_id=business_id,
                title="New conversation",
            )
            session.add(conversation)
            await session.flush()

        if title and conversation.title in (None, "New conversation"):
            conversation.title = title.strip()[:300] or "New conversation"
        graph_thread_id = conversation.extra_data.get("graph_thread_id")
        if not isinstance(graph_thread_id, str):
            graph_thread_id = str(uuid4())
            conversation.extra_data = {
                **conversation.extra_data,
                "graph_thread_id": graph_thread_id,
            }
        if not graph_thread_id:
            raise RuntimeError("Could not establish a graph thread for this conversation")
        await session.commit()
        return conversation.id, user_id, str(graph_thread_id)


async def edit_chat_message(
    graph: Any,
    session_factory: async_sessionmaker[AsyncSession],
    *,
    user_id: UUID,
    tenant_id: UUID,
    conversation_id: UUID,
    message_id: str,
    message: str,
    image_data: str | None,
) -> str:
    async with session_factory() as session:
        conversation = await session.scalar(
            select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.user_id == user_id,
                Conversation.tenant_id == tenant_id,
            )
        )
        if conversation is None:
            raise ResourceNotFoundError("Conversation not found")
        previous_thread_id = conversation.extra_data.get("graph_thread_id")
        if not isinstance(previous_thread_id, str) or not previous_thread_id:
            raise ResourceNotFoundError("Conversation history not found")

    previous_config = {"configurable": {"thread_id": previous_thread_id}}
    snapshot = await graph.aget_state(previous_config)
    values = snapshot.values if snapshot is not None else {}
    if snapshot is None or snapshot.next:
        raise ConflictError("Resolve the pending approval before editing this conversation.")
    messages = values.get("messages", [])
    if not isinstance(messages, list):
        raise ResourceNotFoundError("Conversation history is unavailable")
    message_index = next(
        (
            index
            for index, item in enumerate(messages)
            if isinstance(item, HumanMessage) and str(item.id) == str(message_id)
        ),
        None,
    )
    if message_index is None:
        raise ResourceNotFoundError("User message not found")
    messages_to_remove = messages[message_index:]
    if any(item.id is None for item in messages_to_remove):
        raise ConflictError("This conversation contains messages that cannot be safely edited.")

    updated_message = HumanMessage(
        content=(
            [
                {
                    "type": "text",
                    "text": f"{message}\n\nAnalyze the attached image when answering.",
                },
                {"type": "image_url", "image_url": {"url": image_data}},
            ]
            if image_data
            else message
        ),
        id=str(message_id),
    )
    await graph.aupdate_state(
        previous_config,
        {
            "messages": [
                *(RemoveMessage(id=str(item.id)) for item in messages_to_remove),
                updated_message,
            ],
            "requires_approval": False,
            "pending_action": {},
            "approval_id": "",
            "approval_decision": "",
            "risk_level": "low",
        },
    )
    return previous_thread_id


async def stream_chat(
    graph: Any,
    *,
    session_factory: async_sessionmaker[AsyncSession],
    conversation_id: UUID,
    user_id: UUID,
    business_id: UUID | None,
    tenant_id: UUID,
    user_role: str,
    allowed_agents: list[str],
    allowed_tools: list[str],
    graph_thread_id: str,
    task: str,
    image_data: str | None = None,
    memory_context: str = "",
    background_tasks: BackgroundTasks | None = None,
    settings: Settings | None = None,
    redis_client: Redis | None = None,
    dataset_files: list[dict[str, str]] | None = None,
    public_pro: bool = False,
    allow_public_paid_models: bool = False,
    agent_identity: dict[str, str] | None = None,
    preferred_model: str | None = None,
    message_id: str | None = None,
) -> AsyncIterator[str]:
    privacy = (
        PrivacySanitizer(enabled=bool(settings.enable_pii_masking))
        if settings
        else PrivacySanitizer()
    )
    sanitized_task = privacy.sanitize_prompt(task)
    task_for_model = sanitized_task if isinstance(sanitized_task, str) else task
    conversation_payload = json.dumps(
        {"conversation_id": str(conversation_id), "thread_id": graph_thread_id},
        sort_keys=True,
    )
    public_mode = is_public_agent_scope(allowed_agents, allowed_tools)
    yield (f"event: conversation\ndata: {conversation_payload}\n\n")
    human_message = (
        HumanMessage(
            content=[
                {
                    "type": "text",
                    "text": f"{task_for_model}\n\nAnalyze the attached image when answering.",
                },
                {"type": "image_url", "image_url": {"url": image_data}},
            ],
            id=str(message_id) if message_id else None,
        )
        if image_data
        else HumanMessage(content=task_for_model, id=str(message_id) if message_id else None)
    )
    graph_input = {
        "messages": [human_message],
        "artifacts": [],
        "task": task_for_model,
        "image_data": image_data or "",
        "business_id": str(business_id) if business_id is not None else "",
        "tenant_id": str(tenant_id),
        "user_id": str(user_id),
        "conversation_id": str(conversation_id),
        "user_role": user_role,
        "preferred_model": preferred_model,
        "agent_identity": agent_identity or {},
        "public_mode": public_mode,
        "dataset_files": dataset_files or [],
        "allowed_agents": allowed_agents,
        "allowed_tools": allowed_tools,
        "risk_level": "low",
        "requires_approval": False,
        "pending_action": {},
        "approval_id": "",
        "memory_context": memory_context,
        "tool_results": [],
        "audit_trail": [],
    }
    started_at = datetime.now(UTC)

    async def record_usage(tokens_used: int) -> None:
        await record_token_usage(
            session_factory,
            user_id=user_id,
            tenant_id=tenant_id,
            tokens_used=tokens_used,
        )

    trace_recorder = ExecutionTraceRecorder(record_usage)
    config = {
        "configurable": {
            "thread_id": graph_thread_id,
            "session_factory": session_factory,
            "actor_user_id": str(user_id),
            "conversation_id": str(conversation_id),
            "business_id": str(business_id) if business_id is not None else "",
            "tenant_id": str(tenant_id),
            "redis_client": redis_client,
            "settings": settings or get_settings(),
            "public_mode": public_mode,
            "public_pro": public_pro,
            "allow_public_paid_models": allow_public_paid_models,
            "public_rate_limit_key": str(user_id),
        },
        "callbacks": [trace_recorder],
        "recursion_limit": 15,
    }
    final_answer: str | None = None
    identity_stream = IdentityStreamSanitizer()
    was_interrupted = False
    reasoning_steps: list[dict[str, Any]] = []
    trace_status = "completed"
    trace_error: str | None = None
    stream_error: dict[str, str | int] = {}
    trace_persistence_error = False
    execution_trace_id: UUID | None = None
    try:
        with get_tracer(__name__).start_as_current_span(
            "langgraph.execution",
            attributes={
                "tenant.id": str(tenant_id),
                "conversation.id": str(conversation_id),
                "user.id": str(user_id),
            },
        ) as execution_span:
            try:
                async for event in graph.astream_events(
                    graph_input,
                    config=config,
                    version="v2",
                    stream_mode="updates",
                ):
                    if not isinstance(event, dict):
                        continue
                    if event.get("event") == "on_chat_model_stream":
                        token = _streamed_text(event)
                        if token:
                            token = privacy.restore_prompt(token)
                            token = identity_stream.feed(token)
                            if token:
                                yield (
                                    "event: token\n"
                                    f"data: {json.dumps({'text': token}, ensure_ascii=False)}\n\n"
                                )
                        continue
                    if event.get("event") != "on_chain_stream":
                        continue
                    data = event.get("data")
                    update = data.get("chunk") if isinstance(data, dict) else None
                    if isinstance(update, tuple) and len(update) == 2:
                        stream_mode, update = update
                        if stream_mode != "updates":
                            continue
                    if not isinstance(update, dict) or not any(
                        key in update
                        for key in (*_STREAMED_AGENT_NODES, "supervisor", "__interrupt__")
                    ):
                        continue
                    if "__interrupt__" in update:
                        was_interrupted = True
                        for item in update["__interrupt__"]:
                            interrupt_value = getattr(item, "value", None)
                            if (
                                isinstance(interrupt_value, dict)
                                and interrupt_value.get("type") == "approval_required"
                            ):
                                yield (
                                    "event: approval_required\n"
                                    f"data: {_json_dumps(interrupt_value)}\n\n"
                                )
                    for agent_name, node_update in update.items():
                        if not isinstance(node_update, dict):
                            continue
                        plan = node_update.get("plan", [])
                        if isinstance(plan, list):
                            reasoning_steps.extend(
                                {"agent": agent_name, "step": str(step)}
                                for step in plan
                                if isinstance(step, str)
                            )
                        audit_events = node_update.get("audit_trail", [])
                        if isinstance(audit_events, list):
                            for event in audit_events:
                                if not isinstance(event, dict):
                                    continue
                                event_name = event.get("event")
                                tool_name = event.get("tool")
                                if (
                                    agent_name != "execute_action"
                                    and event_name
                                    in {"tool_execution_requested", "tool_execution_completed"}
                                    and isinstance(tool_name, str)
                                ):
                                    audit_details: dict[str, Any] = {}
                                    action_input = event.get("input")
                                    if (
                                        tool_name == "whatsapp_send"
                                        and event_name == "tool_execution_completed"
                                        and isinstance(action_input, dict)
                                    ):
                                        phone = str(action_input.get("phone", ""))
                                        audit_details = {
                                            "phone": f"***{phone[-4:]}",
                                            "text": str(action_input.get("text", ""))[:4_000],
                                        }
                                    await store_tool_audit_event(
                                        session_factory,
                                        tenant_id=tenant_id,
                                        actor_user_id=user_id,
                                        conversation_id=conversation_id,
                                        agent=str(event.get("agent", agent_name)),
                                        tool=tool_name,
                                        event_type=event_name,
                                        details=audit_details,
                                    )
                                step: dict[str, Any] = {
                                    "agent": agent_name,
                                    "event": event_name,
                                }
                                for field in (
                                    "agent",
                                    "tool",
                                    "risk_level",
                                    "checks",
                                    "reason",
                                    "specialist",
                                    "evidence_count",
                                ):
                                    if field in event:
                                        step[field] = event[field]
                                reasoning_steps.append(step)
                        messages = node_update.get("messages", [])
                        if not isinstance(messages, list):
                            continue
                        for message in messages:
                            if isinstance(message, AIMessage) and not message.tool_calls:
                                final_answer = sanitize_identity(_message_text(message.content))
                    safe_update = _sanitize_update_messages(update)
                    yield f"event: update\ndata: {_json_dumps(safe_update)}\n\n"
            except Exception as exc:
                execution_span.record_exception(exc)
                execution_span.set_status(Status(StatusCode.ERROR, str(exc)))
                raise
    except Exception as exc:
        trace_status = "failed"
        trace_error = type(exc).__name__
        stream_error = _stream_error_details(exc)
        logger.exception(
            "chat_graph_execution_failed",
            conversation_id=str(conversation_id),
            tenant_id=str(tenant_id),
            exception_type=trace_error,
        )
    finally:
        completed_at = datetime.now(UTC)
        if was_interrupted and trace_status == "completed":
            trace_status = "interrupted"
        try:
            execution_trace_id = await store_execution_trace(
                session_factory,
                tenant_id=tenant_id,
                conversation_id=conversation_id,
                requested_by_id=user_id,
                status=trace_status,
                started_at=started_at,
                completed_at=completed_at,
                llm_calls=trace_recorder.llm_calls,
                tool_calls=trace_recorder.tool_calls,
                reasoning_steps=reasoning_steps,
                final_outcome=final_answer,
                error_message=trace_error,
            )
        except Exception:
            trace_persistence_error = True
            logger.exception(
                "execution_trace_persistence_failed",
                conversation_id=str(conversation_id),
                tenant_id=str(tenant_id),
            )

    if trace_persistence_error:
        yield (
            "event: error\n"
            'data: {"type":"error","content":"Could not store the execution trace.",'
            '"code":"trace_persistence_failed",'
            '"message":"Could not store the execution trace."}\n\n'
        )

    if trace_status == "failed":
        yield (f"event: error\ndata: {json.dumps(stream_error, ensure_ascii=True)}\n\n")

    pending_identity_text = identity_stream.feed("", final=True)
    if pending_identity_text:
        yield (
            "event: token\n"
            f"data: {json.dumps({'text': pending_identity_text}, ensure_ascii=False)}\n\n"
        )

    if final_answer and not was_interrupted and trace_status != "failed":
        final_answer = sanitize_identity(
            privacy.restore_prompt(final_answer)
        )
        yield (
            "event: complete\n"
            f"data: {json.dumps({'message': final_answer}, ensure_ascii=False)}\n\n"
        )
        async with session_factory() as session:
            conversation = await session.get(Conversation, conversation_id)
            if conversation is not None and conversation.user_id == user_id:
                conversation.last_message_at = datetime.now(UTC)
                await session.commit()
        if background_tasks is not None:
            background_tasks.add_task(
                _summarize_episode_background,
                session_factory,
                settings,
                task,
                final_answer,
                str(business_id) if business_id is not None else None,
                tenant_id,
                user_id,
                conversation_id,
                execution_trace_id,
                "PUBLIC" if public_mode else user_role,
            )
        else:
            # Direct callers without a response lifecycle keep the legacy persistence behavior.
            try:
                await MemoryService(session_factory, settings).add_memory(
                    f"User request: {task}\nAssistant response: {final_answer}",
                    str(business_id),
                    {
                        "kind": "conversation_turn",
                        "conversation_id": str(conversation_id),
                        "tenant_id": str(tenant_id),
                        "participants": [str(user_id)],
                    },
                    tenant_id=tenant_id,
                )
            except Exception:
                logger.exception(
                    "conversation_memory_persistence_failed",
                    conversation_id=str(conversation_id),
                    business_id=str(business_id) if business_id is not None else None,
                )
                yield (
                    "event: error\n"
                    'data: {"type":"error",'
                    '"content":"Could not store this conversation in long-term memory.",'
                    '"code":"memory_persistence_failed",'
                    '"message":"Could not store this conversation in long-term memory."}\n\n'
                )


async def _summarize_episode_background(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings | None,
    task: str,
    outcome: str,
    business_id: str | None,
    tenant_id: UUID,
    user_id: UUID,
    conversation_id: UUID,
    execution_trace_id: UUID | None,
    user_role: str,
) -> None:
    async def record_usage(tokens_used: int) -> None:
        await record_token_usage(
            session_factory,
            user_id=user_id,
            tenant_id=tenant_id,
            tokens_used=tokens_used,
        )

    recorder = ExecutionTraceRecorder(record_usage)
    try:
        await MemoryService(session_factory, settings).summarize_and_store_episode(
            task=task,
            outcome=outcome,
            business_id=business_id,
            tenant_id=tenant_id,
            participant_ids=[user_id],
            conversation_id=conversation_id,
            user_role=user_role,
            callbacks=[recorder],
        )
    except Exception:
        logger.exception(
            "episodic_memory_summary_failed",
            conversation_id=str(conversation_id),
            tenant_id=str(tenant_id),
        )
    finally:
        if execution_trace_id is not None:
            try:
                await append_execution_trace_llm_calls(
                    session_factory,
                    tenant_id=tenant_id,
                    trace_id=execution_trace_id,
                    llm_calls=recorder.llm_calls,
                )
            except Exception:
                logger.exception(
                    "episodic_memory_trace_persistence_failed",
                    conversation_id=str(conversation_id),
                    tenant_id=str(tenant_id),
                )


def _json_dumps(value: Any) -> str:
    def encode(item: Any) -> Any:
        if isinstance(item, BaseModel):
            return item.model_dump(mode="json")
        if isinstance(item, UUID):
            return str(item)
        if hasattr(item, "value") and item.__class__.__name__ == "Interrupt":
            return {"value": item.value}
        if hasattr(item, "model_dump"):
            return item.model_dump(mode="json")
        if isinstance(item, (set, tuple)):
            return list(item)
        raise TypeError(f"Cannot encode {type(item).__name__} in the chat event stream")

    return json.dumps(value, default=encode, ensure_ascii=False)
