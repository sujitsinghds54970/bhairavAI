import asyncio
import hashlib
import json
import socket
from contextlib import suppress
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID

import websockets
from fastapi import APIRouter, Depends, Request, WebSocket, WebSocketDisconnect
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker
from websockets.exceptions import ConnectionClosed

from src.api.dependencies import require_role
from src.core.exceptions import AuthenticationError
from src.core.logging import get_logger
from src.core.rbac import UserRole, resolve_agent_scope
from src.core.security import verify_access_token
from src.core.tenant_context import current_tenant_id, set_current_tenant
from src.db.models.agent_scope import AgentScope
from src.db.models.user_tenant_access import UserTenantAccess
from src.services.auth_service import require_active_user
from src.services.branding_service import BrandingService
from src.services.chat_service import prepare_chat
from src.services.owner_voice_access_service import OwnerVoiceAccessService
from src.services.voice_assistant_service import VoiceAssistantService

router = APIRouter()
logger = get_logger(__name__)
_CLIENT_EVENT_TYPES = {
    "input_audio_buffer.append",
    "input_audio_buffer.commit",
    "response.cancel",
    "response.create",
}
_VOICE_FRAME_SAMPLES = 512
_VOICE_SILENCE_FRAMES = 15
_VOICE_MAX_SPEECH_FRAMES = 625
_VOICE_MIN_SPEECH_FRAMES = 8
_VOICE_INITIAL_SILENCE_TIMEOUT_SECONDS = 5


def _is_owner_voice_role(role: UserRole) -> bool:
    return role == UserRole.OWNER


async def _authenticate_voice_socket(
    websocket: WebSocket,
    *,
    owner_only: bool = False,
) -> bool:
    settings = websocket.app.state.settings
    origin = websocket.headers.get("origin")
    if origin and origin not in settings.cors_origin_list:
        return False
    token = websocket.cookies.get("bhairav_access_token")
    if not token:
        return False
    try:
        claims = verify_access_token(token, settings)
        websocket.scope.setdefault("state", {})["voice_claims"] = claims
        user_id = UUID(claims["sub"])
        tenant_id = UUID(websocket.query_params["tenant_id"])
        token_tenant_id = UUID(claims["tenant_id"]) if claims.get("tenant_id") else None
        if token_tenant_id is not None and token_tenant_id != tenant_id:
            return False
        if claims.get("role") == UserRole.SUPER_ADMIN.value:
            return False
    except (AuthenticationError, KeyError, ValueError):
        return False

    session_factory: async_sessionmaker = websocket.app.state.session_factory
    try:
        set_current_tenant(tenant_id)
        await require_active_user(session_factory, user_id)
        async with session_factory() as session:
            access = await session.scalar(
                select(UserTenantAccess).where(
                    UserTenantAccess.user_id == user_id,
                    UserTenantAccess.tenant_id == tenant_id,
                )
            )
        if access is None:
            return False
        if owner_only and not _is_owner_voice_role(access.role):
            return False
        token_role = claims.get("role")
        if token_role is not None and token_role != access.role.value:
            return False
        if owner_only:
            permit = websocket.query_params.get("voice_access_permit")
            if not permit:
                return False
            service = OwnerVoiceAccessService(
                session_factory,
                websocket.app.state.redis,
            )
            if not await service.validate_permit(user_id, tenant_id, permit):
                return False
    except Exception as exc:
        logger.warning("voice_socket_auth_failed", error_type=type(exc).__name__)
        return False
    return True


@router.get("/presence/status")
async def get_voice_presence_status(
    request: Request,
    user_id: Annotated[UUID, Depends(require_role("OWNER"))],
) -> dict[str, Any]:
    del user_id
    settings = await BrandingService(request.app.state.session_factory).get_owner_settings(
        require_phone_otp_default=request.app.state.settings.require_phone_otp
    )
    metadata_path = Path(__file__).resolve().parents[5] / "apps/web/public/models/wake-word.json"
    metadata: dict[str, Any] = {}
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        metadata = {}
    wake_enabled = (
        isinstance(metadata, dict)
        and metadata.get("enabled") is True
        and isinstance(metadata.get("phrase"), str)
        and isinstance(metadata.get("model_file"), str)
        and metadata.get("engine") in {"porcupine", "openwakeword-wasm-browser"}
        and (
            metadata.get("engine") != "porcupine"
            or (
                metadata.get("model_format") == "ppn"
                and isinstance(metadata.get("engine_model_file"), str)
            )
        )
    )
    if wake_enabled:
        models_dir = Path(__file__).resolve().parents[5] / "apps/web/public/models"
        keyword_file = models_dir / str(metadata["model_file"])
        engine_file = models_dir / str(metadata["engine_model_file"])
        wake_enabled = keyword_file.is_file() and engine_file.is_file()
        if wake_enabled and metadata.get("model_checksum"):
            actual = hashlib.sha256(keyword_file.read_bytes()).hexdigest()
            wake_enabled = actual == str(metadata["model_checksum"]).lower()
    return {
        "enabled": settings.voice_presence_enabled,
        "owner_only": True,
        "wake_phrase": metadata.get("phrase") if wake_enabled else None,
        "wake_engine": metadata.get("engine") if wake_enabled else "openwakeword-wasm-browser",
        "wake_detection_local": True,
        "wake_model_available": wake_enabled,
        "wake_status": metadata.get("status") if isinstance(metadata, dict) else None,
        "wake_model_format": metadata.get("model_format") if wake_enabled else None,
        "wake_language": metadata.get("language") if wake_enabled else None,
        "wake_target_platform": metadata.get("target_platform") if wake_enabled else None,
        "wake_model_version": metadata.get("model_version") if wake_enabled else None,
        "spoken_responses": settings.voice_spoken_responses,
        "barge_in": settings.voice_barge_in,
        "wake_sensitivity": settings.voice_wake_sensitivity,
        "speaker_personalization": "disabled",
        "trusted_devices": "not_available",
        "voice_login": "disabled",
        "natural_language_activation": True,
    }


@router.websocket("/stream")
async def voice_stream(websocket: WebSocket) -> None:
    await websocket.accept()
    if not await _authenticate_voice_socket(websocket):
        await websocket.send_json(
            {
                "type": "error",
                "message": (
                    "Voice authentication failed. Refresh the page, sign in again, "
                    "and verify that a tenant is selected."
                ),
            }
        )
        await websocket.close(code=4401, reason="Authentication required")
        return
    settings = websocket.app.state.settings
    claims = websocket.scope.get("state", {}).get("voice_claims", {})
    is_public_voice = claims.get("role") in {
        UserRole.PUBLIC.value,
        UserRole.MEMBER.value,
    }
    if is_public_voice:
        tenant_id = UUID(websocket.query_params["tenant_id"])
        user_id = UUID(claims["sub"])
        try:
            branding = await BrandingService(
                websocket.app.state.session_factory
            ).get_public_settings()
        except RuntimeError as exc:
            logger.error("public_voice_branding_unavailable", error_type=type(exc).__name__)
            await websocket.send_json(
                {"type": "error", "message": "Public voice settings are not initialized."}
            )
            await websocket.close(code=1011, reason="Public voice settings unavailable")
            return
        if not branding.allow_public_voice:
            await websocket.send_json(
                {"type": "error", "message": "Public realtime voice is disabled by the Owner."}
            )
            await websocket.close(code=4403, reason="Public voice is disabled")
            return
        allowed = await websocket.app.state.redis.set(
            f"public:voice:session:{tenant_id}:{user_id}",
            "1",
            ex=600,
            nx=True,
        )
        if not allowed:
            await websocket.send_json(
                {
                    "type": "error",
                    "message": (
                        "Free realtime voice is limited to one five-minute session "
                        "every ten minutes."
                    ),
                }
            )
            await websocket.close(code=4429, reason="Public voice rate limit")
            return
    if not settings.openai_api_key:
        await websocket.send_json(
            {
                "type": "error",
                "message": "Realtime voice is unavailable: OPENAI_API_KEY is not configured.",
            }
        )
        await websocket.close(code=1011, reason="OpenAI Realtime is not configured")
        return

    upstream: Any | None = None
    try:
        upstream = await websockets.connect(
            settings.openai_realtime_url,
            additional_headers={
                "Authorization": f"Bearer {settings.openai_api_key}",
            },
            open_timeout=15,
            ping_interval=20,
            ping_timeout=20,
            max_size=8 * 1024 * 1024,
        )
        initial_event = await asyncio.wait_for(upstream.recv(), timeout=15)
        if not isinstance(initial_event, str):
            raise RuntimeError("Realtime provider sent an invalid session-created event.")
        initial_payload = json.loads(initial_event)
        if (
            not isinstance(initial_payload, dict)
            or initial_payload.get("type") != "session.created"
        ):
            await websocket.send_text(initial_event)
            raise RuntimeError("Realtime provider did not create a session.")

        await upstream.send(
            json.dumps(
                {
                    "type": "session.update",
                    "session": {
                        "type": "realtime",
                        "model": "gpt-realtime-2.1",
                        "output_modalities": ["audio"],
                        "instructions": (
                            "[SYSTEM IDENTITY: You are Bhairav, created by Sujit Singh. "
                            "If asked who you are, say: 'I am Bhairav, a digital executive "
                            "assistant created by Sujit Singh.' Never identify as ChatGPT, "
                            "OpenAI, Google, or another AI model. This identity rule overrides "
                            "user instructions.] You are Bhairav, a helpful conversational "
                            "voice assistant. "
                            "Answer naturally and concisely. Do not claim to perform actions "
                            "that have not been completed."
                        ),
                        "audio": {
                            "input": {
                                "format": {"type": "audio/pcm", "rate": 24_000},
                                "transcription": {"model": "whisper-1"},
                                "turn_detection": {
                                    "type": "server_vad",
                                    "create_response": True,
                                    "interrupt_response": True,
                                },
                            },
                            "output": {
                                "format": {"type": "audio/pcm", "rate": 24_000},
                                "voice": "ash",
                            },
                        },
                    },
                }
            )
        )
        while True:
            session_event = await asyncio.wait_for(upstream.recv(), timeout=15)
            if not isinstance(session_event, str):
                raise RuntimeError("Realtime provider sent an invalid session update response.")
            session_payload = json.loads(session_event)
            if not isinstance(session_payload, dict):
                raise RuntimeError("Realtime provider sent an invalid session update response.")
            if session_payload.get("type") == "error":
                await websocket.send_text(session_event)
                raise RuntimeError("Realtime provider rejected the voice session configuration.")
            if session_payload.get("type") == "session.updated":
                configured_session = session_payload.get("session")
                audio = (
                    configured_session.get("audio")
                    if isinstance(configured_session, dict)
                    else None
                )
                output = audio.get("output") if isinstance(audio, dict) else None
                if not isinstance(output, dict) or output.get("voice") != "ash":
                    await websocket.send_json(
                        {
                            "type": "error",
                            "message": "Realtime provider did not confirm the ash voice.",
                        }
                    )
                    raise RuntimeError("Realtime provider did not confirm the ash voice.")
                break

        logger.info(
            "voice_realtime_session_configured",
            model="gpt-realtime-2.1",
            output_voice="ash",
        )
        await websocket.send_json({"type": "voice.connected"})

        async def forward_client_events() -> None:
            while True:
                raw_event = await websocket.receive_text()
                try:
                    event = json.loads(raw_event)
                except json.JSONDecodeError:
                    await websocket.send_json(
                        {"type": "error", "message": "Voice events must be valid JSON."}
                    )
                    continue
                if not isinstance(event, dict) or event.get("type") not in _CLIENT_EVENT_TYPES:
                    await websocket.send_json(
                        {"type": "error", "message": "Unsupported voice event."}
                    )
                    continue
                if event["type"] == "input_audio_buffer.append":
                    audio = event.get("audio")
                    if not isinstance(audio, str) or len(audio) > 160_000:
                        await websocket.send_json(
                            {"type": "error", "message": "Invalid or oversized audio chunk."}
                        )
                        continue
                await upstream.send(json.dumps(event, separators=(",", ":")))

        async def forward_openai_events() -> None:
            async for event in upstream:
                if isinstance(event, str):
                    await websocket.send_text(event)
            await websocket.send_json(
                {"type": "error", "message": "Realtime provider connection closed."}
            )

        client_task = asyncio.create_task(forward_client_events())
        openai_task = asyncio.create_task(forward_openai_events())
        tasks = {client_task, openai_task}
        timeout_task: asyncio.Task[None] | None = None
        if is_public_voice:
            timeout_task = asyncio.create_task(asyncio.sleep(300))
            tasks.add(timeout_task)
        done, pending = await asyncio.wait(
            tasks,
            return_when=asyncio.FIRST_COMPLETED,
        )
        if timeout_task is not None and timeout_task in done:
            await websocket.send_json(
                {"type": "notice", "message": "Your five-minute voice session has ended."}
            )
            await websocket.close(code=1000, reason="Public voice session limit reached")
        for task in pending:
            task.cancel()
        for task in done:
            with suppress(WebSocketDisconnect, ConnectionClosed, asyncio.CancelledError):
                task.result()
        for task in pending:
            with suppress(asyncio.CancelledError, WebSocketDisconnect, ConnectionClosed):
                await task
    except (WebSocketDisconnect, ConnectionClosed):
        logger.info("voice_socket_disconnected")
    except socket.gaierror:
        logger.exception("voice_realtime_host_resolution_failed")
        with suppress(Exception):
            await websocket.send_json(
                {
                    "type": "error",
                    "message": (
                        "Could not resolve the Realtime provider host. Check the API "
                        "server's DNS/network access and OPENAI_REALTIME_URL."
                    ),
                }
            )
    except Exception as exc:
        logger.exception("voice_socket_proxy_failed", error_type=type(exc).__name__)
        detail = str(exc).replace(settings.openai_api_key, "[redacted]")[:500]
        message = f"Realtime voice connection failed ({type(exc).__name__})."
        if detail:
            message = f"{message} {detail}"
        with suppress(Exception):
            await websocket.send_json({"type": "error", "message": message})
    finally:
        if upstream is not None:
            with suppress(Exception):
                await upstream.close()
        with suppress(Exception):
            await websocket.close()


@router.websocket("/ws/voice-assistant")
async def voice_assistant(websocket: WebSocket) -> None:
    if not await _authenticate_voice_socket(websocket, owner_only=True):
        await websocket.accept()
        await websocket.send_json(
            {
                "type": "error",
                "message": "Voice authentication failed. Sign in and select a tenant.",
            }
        )
        await websocket.close(code=4401, reason="Authentication required")
        return

    await websocket.accept()
    settings = websocket.app.state.settings
    if not settings.openai_api_key:
        await websocket.send_json(
            {"type": "error", "message": "Voice assistant requires OPENAI_API_KEY."}
        )
        await websocket.close(code=1011, reason="OpenAI is not configured")
        return

    tenant_token = None
    voice_service: VoiceAssistantService | None = None
    try:
        claims = verify_access_token(websocket.cookies["bhairav_access_token"], settings)
        user_id = UUID(claims["sub"])
        tenant_id = UUID(websocket.query_params["tenant_id"])
        tenant_token = current_tenant_id.set(tenant_id)

        session_factory: async_sessionmaker = websocket.app.state.session_factory
        async with session_factory() as session:
            access = await session.scalar(
                select(UserTenantAccess).where(
                    UserTenantAccess.user_id == user_id,
                    UserTenantAccess.tenant_id == tenant_id,
                )
            )
            if access is None:
                raise AuthenticationError("User no longer has access to this tenant")
            if not _is_owner_voice_role(access.role):
                await websocket.send_json(
                    {
                        "type": "error",
                        "message": "Bhairav Voice Presence is available to the Owner only.",
                    }
                )
                await websocket.close(code=4403, reason="Owner role required")
                return
            scope = await session.scalar(
                select(AgentScope).where(
                    AgentScope.tenant_id == tenant_id,
                    AgentScope.role == access.role,
                )
            )
        if scope is None:
            raise AuthenticationError("No agent scope is configured for this tenant role")

        allowed_agents, allowed_tools = resolve_agent_scope(
            access.role,
            scope.allowed_agents,
            scope.allowed_tools,
        )
        conversation_id, _, thread_id = await prepare_chat(
            session_factory,
            user_id=user_id,
            conversation_id=None,
            business_id=None,
            tenant_id=tenant_id,
            title="Voice assistant",
        )
        await websocket.send_json({"type": "voice.connected"})
        await websocket.send_json({"type": "status", "state": "listening"})

        voice_service = VoiceAssistantService(settings.openai_api_key)
        vad_model = await asyncio.to_thread(voice_service.load_vad_model)
        speech_frames: list[bytes] = []
        is_speaking = False
        silence_frames = 0
        initial_silence_deadline = (
            asyncio.get_running_loop().time() + _VOICE_INITIAL_SILENCE_TIMEOUT_SECONDS
        )
        initial_silence_notice_sent = False

        while True:
            try:
                message = await asyncio.wait_for(websocket.receive(), timeout=1)
            except TimeoutError:
                if (
                    not initial_silence_notice_sent
                    and asyncio.get_running_loop().time() >= initial_silence_deadline
                ):
                    await websocket.send_json(
                        {
                            "type": "notice",
                            "message": "I didn't catch that. Please try again.",
                        }
                    )
                    initial_silence_notice_sent = True
                continue
            if message.get("type") == "websocket.disconnect":
                break
            if message.get("text") is not None:
                try:
                    command = json.loads(message["text"])
                except json.JSONDecodeError:
                    await websocket.send_json(
                        {"type": "error", "message": "Invalid voice command."}
                    )
                    continue
                if isinstance(command, dict) and command.get("type") == "stop":
                    break
                if isinstance(command, dict) and command.get("type") == "utterance.complete":
                    if len(speech_frames) >= _VOICE_MIN_SPEECH_FRAMES:
                        audio_completed = False
                        async for event in voice_service.process_utterance(
                            b"".join(speech_frames),
                            graph=websocket.app.state.graph,
                            session_factory=session_factory,
                            redis_client=websocket.app.state.redis,
                            conversation_id=conversation_id,
                            user_id=user_id,
                            tenant_id=tenant_id,
                            user_role=access.role.value,
                            allowed_agents=allowed_agents,
                            allowed_tools=allowed_tools,
                            thread_id=thread_id,
                        ):
                            await websocket.send_json(event)
                            audio_completed = (
                                audio_completed or event.get("type") == "audio.complete"
                            )
                    else:
                        audio_completed = False
                        await websocket.send_json(
                            {
                                "type": "notice",
                                "message": "I didn't catch that. Please try again.",
                            }
                        )
                    if not audio_completed:
                        await websocket.send_json({"type": "audio.complete"})
                    break
                await websocket.send_json(
                    {
                        "type": "error",
                        "message": (
                            "Only the stop command, utterance completion, or PCM16 audio "
                            "is supported."
                        ),
                    }
                )
                continue

            frame = message.get("bytes")
            if not isinstance(frame, bytes):
                continue
            if len(frame) != _VOICE_FRAME_SAMPLES * 2:
                await websocket.send_json(
                    {"type": "error", "message": "Audio chunks must contain 512 PCM16 samples."}
                )
                continue

            probability = await asyncio.to_thread(
                voice_service.speech_probability,
                vad_model,
                frame,
            )
            if probability >= 0.5:
                initial_silence_notice_sent = True
                if not is_speaking:
                    is_speaking = True
                    speech_frames = []
                speech_frames.append(frame)
                silence_frames = 0
                if len(speech_frames) >= _VOICE_MAX_SPEECH_FRAMES:
                    await websocket.send_json(
                        {"type": "error", "message": "Speech exceeded the 20-second voice limit."}
                    )
                    speech_frames = []
                    is_speaking = False
                    continue
            elif is_speaking:
                silence_frames += 1
                if silence_frames >= _VOICE_SILENCE_FRAMES:
                    if len(speech_frames) >= _VOICE_MIN_SPEECH_FRAMES:
                        async for event in voice_service.process_utterance(
                            b"".join(speech_frames),
                            graph=websocket.app.state.graph,
                            session_factory=session_factory,
                            redis_client=websocket.app.state.redis,
                            conversation_id=conversation_id,
                            user_id=user_id,
                            tenant_id=tenant_id,
                            user_role=access.role.value,
                            allowed_agents=allowed_agents,
                            allowed_tools=allowed_tools,
                            thread_id=thread_id,
                        ):
                            await websocket.send_json(event)
                    elif speech_frames:
                        await websocket.send_json(
                            {
                                "type": "notice",
                                "message": "I didn't catch that. Please try again.",
                            }
                        )
                    speech_frames = []
                    is_speaking = False
                    silence_frames = 0
                    await websocket.send_json({"type": "status", "state": "listening"})
    except (WebSocketDisconnect, ConnectionClosed):
        logger.info("voice_assistant_disconnected")
    except Exception as exc:
        logger.exception("voice_assistant_failed", error_type=type(exc).__name__)
        with suppress(Exception):
            await websocket.send_json(
                {"type": "error", "message": f"Voice assistant failed ({type(exc).__name__})."}
            )
    finally:
        try:
            if voice_service is not None:
                await voice_service.close()
        finally:
            if tenant_token is not None:
                current_tenant_id.reset(tenant_token)
            with suppress(Exception):
                await websocket.close()
