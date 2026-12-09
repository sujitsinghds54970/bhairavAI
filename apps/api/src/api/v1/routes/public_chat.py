import base64
import binascii
import ipaddress
import json
import re
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Annotated, Any
from uuid import uuid4

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import MemorySaver
from slowapi.util import get_remote_address
from sqlalchemy import select

from src.agents.graph import build_public_graph
from src.api.sse import with_sse_heartbeats
from src.api.v1.routes.auth import limiter
from src.core.logging import get_logger
from src.core.privacy import PrivacySanitizer
from src.core.rbac import PUBLIC_AGENT_ALLOWLIST, PUBLIC_TOOL_ALLOWLIST
from src.db.models.tenant import Tenant
from src.schemas.chat import PublicChatArtifact, PublicChatRequest
from src.services.branding_service import BrandingService
from src.services.chat_service import (
    IdentityStreamSanitizer,
    _stream_error_details,
    _streamed_text,
    sanitize_identity,
)
from src.services.model_config_service import (
    preferred_model_for_chat,
    preferred_pii_masking_for_chat,
)
from src.services.public_document_service import PublicDocumentService
from src.services.public_limits import (
    PublicQuotaExceeded,
    enforce_public_chat_limit,
)
from src.services.voice_service import VoiceBiometricsService

router = APIRouter()
logger = get_logger(__name__)
_PUBLIC_ARTIFACT_MIME_TYPES = {
    "image/png",
    "image/jpeg",
    "image/webp",
    "video/mp4",
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "text/plain",
}
_MAX_ARTIFACT_DATA_LENGTH = 10_000_000
_MAX_PUBLIC_DOCUMENT_BYTES = 25 * 1024 * 1024
_MAX_PUBLIC_DOCUMENT_TEXT = 12_000
_MAX_PUBLIC_AUDIO_BYTES = 10 * 1024 * 1024


def _client_ip(request: Request) -> str:
    real_ip = request.headers.get("x-real-ip")
    if real_ip:
        try:
            return str(ipaddress.ip_address(real_ip.strip()))
        except (binascii.Error, ValueError):
            logger.warning("public_chat_invalid_forwarded_ip")
    return get_remote_address(request)


def _message_text(content: object) -> str:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    text_parts: list[str] = []
    for block in content:
        if isinstance(block, str):
            text_parts.append(block)
        elif (
            isinstance(block, dict)
            and block.get("type") == "text"
            and isinstance(block.get("text"), str)
        ):
            text_parts.append(block["text"])
    return "\n".join(text_parts)


async def _stream_public_chat(
    graph: Any,
    graph_input: dict[str, Any],
    config: dict[str, Any],
) -> AsyncIterator[str]:
    settings = config.get("settings")
    privacy = PrivacySanitizer(enabled=bool(getattr(settings, "enable_pii_masking", True)))
    task = graph_input.get("task")
    sanitized_task = privacy.sanitize_prompt(task)
    if isinstance(sanitized_task, str):
        graph_input["task"] = sanitized_task
        for index, message in enumerate(graph_input.get("messages", [])):
            if hasattr(message, "content") and hasattr(message, "model_copy"):
                graph_input["messages"][index] = message.model_copy(
                    update={"content": sanitized_task}
                )
    answer = ""
    final_answer = ""
    identity_stream = IdentityStreamSanitizer()
    tool_results: list[dict[str, Any]] = []
    generated_artifacts: list[dict[str, Any]] = []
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
                        answer += token
                        yield (
                            "event: token\n"
                            f"data: {json.dumps({'text': token}, ensure_ascii=False)}\n\n"
                        )
                continue
            if event.get("event") == "on_chain_end":
                data = event.get("data")
                output = data.get("output") if isinstance(data, dict) else None
                if isinstance(output, dict):
                    messages = output.get("messages", [])
                    if isinstance(messages, list):
                        for message in reversed(messages):
                            if not isinstance(message, AIMessage) or message.tool_calls:
                                continue
                            final_answer = _message_text(message.content)
                            if final_answer:
                                break
                    artifacts = output.get("artifacts", [])
                    if isinstance(artifacts, list):
                        generated_artifacts = [
                            artifact for artifact in artifacts if isinstance(artifact, dict)
                        ]
                    results = output.get("tool_results", [])
                    if isinstance(results, list):
                        tool_results = [
                            item for item in results if isinstance(item, dict)
                        ]
                continue
            if event.get("event") != "on_chain_stream":
                continue
            data = event.get("data")
            update = data.get("chunk") if isinstance(data, dict) else None
            if isinstance(update, tuple) and len(update) == 2:
                stream_mode, update = update
                if stream_mode != "updates":
                    continue
            if not isinstance(update, dict):
                continue
            for node_update in update.values():
                if not isinstance(node_update, dict):
                    continue
                node_results = node_update.get("tool_results", [])
                if isinstance(node_results, list):
                    tool_results.extend(
                        item for item in node_results if isinstance(item, dict)
                    )
                node_artifacts = node_update.get("artifacts", [])
                if isinstance(node_artifacts, list):
                    generated_artifacts.extend(
                        item for item in node_artifacts if isinstance(item, dict)
                    )
        streamed_answer = answer
        answer = sanitize_identity(
            privacy.restore_prompt(final_answer or answer)
        )
        pending_identity_text = identity_stream.feed("", final=True)
        if pending_identity_text:
            answer += pending_identity_text if not final_answer else ""
            streamed_answer += pending_identity_text
            yield (
                "event: token\n"
                f"data: {json.dumps({'text': pending_identity_text}, ensure_ascii=False)}\n\n"
            )
        if not answer:
            raise HTTPException(
                status_code=502,
                detail="The public assistant did not return a response.",
            )
        if not streamed_answer:
            yield (
                "event: token\n"
                f"data: {json.dumps({'text': answer}, ensure_ascii=False)}\n\n"
            )
        artifacts = [
            artifact.model_dump(mode="json")
            for artifact in _artifacts_from_results(tool_results, generated_artifacts)
        ]
        completion = json.dumps(
            {"message": answer, "artifacts": artifacts},
            ensure_ascii=False,
        )
        yield (
            "event: complete\n"
            f"data: {completion}\n\n"
        )
    except Exception as exc:
        logger.exception("public_chat_execution_failed", error_type=type(exc).__name__)
        payload = _stream_error_details(exc)
        yield f"event: error\ndata: {json.dumps(payload, ensure_ascii=True)}\n\n"


def _artifacts_from_results(
    tool_results: list[dict[str, object]],
    generated_artifacts: list[dict[str, object]],
) -> list[PublicChatArtifact]:
    artifacts: list[PublicChatArtifact] = []
    total_data_length = 0
    results: list[dict[str, object]] = []
    for artifact in generated_artifacts:
        results.append({"result": json.dumps(artifact, ensure_ascii=True)})
    for tool_result in [*tool_results, *results]:
        raw_result = tool_result.get("result")
        if not isinstance(raw_result, str):
            continue
        try:
            result = json.loads(raw_result)
        except json.JSONDecodeError:
            continue
        if not isinstance(result, dict):
            continue
        candidates = result.get("artifacts", [])
        if not isinstance(candidates, list):
            candidates = []
        if "filename" in result:
            candidates = [*candidates, result]
        for candidate in candidates:
            if not isinstance(candidate, dict):
                continue
            filename = candidate.get("filename")
            mime_type = candidate.get("mime_type")
            encoded = candidate.get("data_base64")
            if (
                not isinstance(filename, str)
                or not isinstance(mime_type, str)
                or mime_type not in _PUBLIC_ARTIFACT_MIME_TYPES
                or not isinstance(encoded, str)
                or not encoded
                or len(encoded) > _MAX_ARTIFACT_DATA_LENGTH
                or total_data_length + len(encoded) > _MAX_ARTIFACT_DATA_LENGTH
            ):
                continue
            safe_filename = re.split(r"[/\\]", filename)[-1][:120]
            if not safe_filename:
                continue
            try:
                base64.b64decode(encoded, validate=True)
            except ValueError:
                continue
            artifacts.append(
                PublicChatArtifact(
                    filename=safe_filename,
                    mime_type=mime_type,
                    data_base64=encoded,
                )
            )
            total_data_length += len(encoded)
    return artifacts


@router.post("")
@limiter.limit("3/minute", key_func=_client_ip)
async def create_public_chat_message(
    body: PublicChatRequest,
    request: Request,
) -> StreamingResponse:
    session_factory = request.app.state.session_factory
    async with session_factory() as session:
        public_tenant_id = await session.scalar(
            select(Tenant.id).where(Tenant.slug == "public")
        )
    if public_tenant_id is None:
        raise HTTPException(
            status_code=503,
            detail="Public chat is not initialized. Apply the latest database migration.",
        )
    try:
        await enforce_public_chat_limit(
            request.app.state.redis,
            f"ip:{_client_ip(request)}",
        )
    except PublicQuotaExceeded as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc

    preferred_model = await preferred_model_for_chat(
        session_factory,
        public_tenant_id,
        "PUBLIC",
    )
    pii_enabled = await preferred_pii_masking_for_chat(
        session_factory,
        public_tenant_id,
        request.app.state.settings.enable_pii_masking,
    )
    public_settings = request.app.state.settings.model_copy(
        update={"enable_pii_masking": pii_enabled}
    )
    graph = build_public_graph(
        MemorySaver(),
        settings=public_settings,
    )
    try:
        identity = await BrandingService(session_factory).get_public_settings(
            require_phone_otp_default=request.app.state.settings.require_phone_otp
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    request_id = str(uuid4())
    human_message = (
        HumanMessage(
            content=[
                {"type": "text", "text": f"{body.message}\n\nAnalyze the attached image."},
                {"type": "image_url", "image_url": {"url": body.image_data}},
            ]
        )
        if body.image_data
        else HumanMessage(content=body.message)
    )
    graph_input = {
        "messages": [human_message],
        "task": body.message,
        "image_data": body.image_data or "",
        "agent_identity": identity.model_dump(
            exclude={
                "allow_public_paid_models",
                "require_phone_otp",
                "show_public_orb",
                "allow_public_voice",
                "logo_url",
                "favicon_url",
            }
        ),
        "tenant_id": str(public_tenant_id),
        "user_id": str(uuid4()),
        "conversation_id": request_id,
        "user_role": "MANAGER",
        "preferred_model": preferred_model,
        "public_mode": True,
        "allowed_agents": list(PUBLIC_AGENT_ALLOWLIST),
        "allowed_tools": list(PUBLIC_TOOL_ALLOWLIST),
        "memory_context": "",
        "tool_results": [],
        "artifacts": [],
    }
    graph_config = {
        "configurable": {
            "thread_id": request_id,
            "public_mode": True,
            "settings": public_settings,
            "public_pro": False,
            "allow_public_paid_models": identity.allow_public_paid_models,
            "public_rate_limit_key": f"ip:{_client_ip(request)}",
            "redis_client": request.app.state.redis,
        },
        "recursion_limit": 6,
    }
    events = _stream_public_chat(graph, graph_input, graph_config)
    return StreamingResponse(
        with_sse_heartbeats(events),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/documents")
@limiter.limit("3/minute", key_func=_client_ip)
async def extract_public_document(
    request: Request,
    file: Annotated[UploadFile, File()],
) -> dict[str, str]:
    filename = Path(file.filename or "document").name
    extension = Path(filename).suffix.casefold()
    if extension not in {".pdf", ".docx", ".txt"}:
        raise HTTPException(status_code=415, detail="Upload a PDF, DOCX, or TXT document.")
    content = await file.read(_MAX_PUBLIC_DOCUMENT_BYTES + 1)
    if len(content) > _MAX_PUBLIC_DOCUMENT_BYTES:
        raise HTTPException(status_code=413, detail="Document exceeds the 25 MB upload limit.")
    if not content:
        raise HTTPException(status_code=400, detail="The uploaded document is empty.")
    try:
        await enforce_public_chat_limit(
            request.app.state.redis,
            f"ip:{_client_ip(request)}",
        )
    except PublicQuotaExceeded as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc

    if extension == ".pdf" and not content.startswith(b"%PDF-"):
        raise HTTPException(status_code=415, detail="The uploaded file is not a valid PDF.")
    if extension == ".docx" and not content.startswith(b"PK"):
        raise HTTPException(status_code=415, detail="The uploaded file is not a valid DOCX.")

    try:
        extracted = await PublicDocumentService().extract_text(filename, content)
    except UnicodeDecodeError as exc:
        raise HTTPException(
            status_code=422,
            detail="TXT documents must use UTF-8 encoding.",
        ) from exc
    except Exception as exc:
        logger.exception(
            "public_document_extraction_failed",
            filename=filename,
            error_type=type(exc).__name__,
        )
        raise HTTPException(
            status_code=422,
            detail="Could not read the uploaded document. Check that the file is valid.",
        ) from exc
    if not extracted.strip():
        raise HTTPException(
            status_code=422,
            detail="The uploaded document contains no readable text.",
        )
    return {
        "filename": filename[:120],
        "text": extracted[:_MAX_PUBLIC_DOCUMENT_TEXT],
    }


@router.post("/transcribe")
@limiter.limit("5/hour", key_func=_client_ip)
async def transcribe_public_audio(
    request: Request,
    audio_file: Annotated[UploadFile, File()],
) -> dict[str, str]:
    audio = await audio_file.read(_MAX_PUBLIC_AUDIO_BYTES + 1)
    if len(audio) > _MAX_PUBLIC_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail="Audio exceeds the 10 MB limit.")
    if not audio:
        raise HTTPException(status_code=400, detail="The audio recording is empty.")
    try:
        await enforce_public_chat_limit(
            request.app.state.redis,
            f"ip:{_client_ip(request)}",
        )
    except PublicQuotaExceeded as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    try:
        transcript = await VoiceBiometricsService().transcribe(audio)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("public_voice_transcription_failed", error_type=type(exc).__name__)
        raise HTTPException(
            status_code=503,
            detail="Voice transcription is temporarily unavailable.",
        ) from exc
    if not transcript.strip():
        raise HTTPException(status_code=422, detail="No speech was detected in the recording.")
    return {"text": transcript}
