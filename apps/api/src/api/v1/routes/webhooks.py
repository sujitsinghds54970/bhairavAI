import hashlib
import hmac
import json
import re
from typing import Any
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request, Response
from langchain_core.messages import HumanMessage
from sqlalchemy import select

from src.core.config import Settings
from src.core.logging import get_logger
from src.core.rbac import UserRole, resolve_agent_scope
from src.core.tenant_context import current_tenant_id
from src.db.models.agent_scope import AgentScope
from src.db.models.notification import VIPContact
from src.db.models.user_tenant_access import UserTenantAccess
from src.services.chat_service import prepare_chat
from src.services.notification_service import create_notification
from src.services.stripe_service import (
    parse_stripe_event,
    sync_subscription_event,
    verify_stripe_signature,
)

router = APIRouter()
logger = get_logger(__name__)


@router.post("/stripe")
async def receive_stripe_webhook(request: Request) -> dict[str, bool]:
    settings: Settings = request.app.state.settings
    raw_body = await request.body()
    if len(raw_body) > MAX_WEBHOOK_BODY_BYTES:
        raise HTTPException(status_code=413, detail="Stripe webhook payload is too large.")
    signature = request.headers.get("stripe-signature", "")
    if not verify_stripe_signature(raw_body, signature, settings.stripe_webhook_secret):
        raise HTTPException(status_code=400, detail="Invalid Stripe webhook signature.")
    try:
        event = parse_stripe_event(raw_body)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    event_type = event.get("type")
    data = event.get("data")
    obj = data.get("object") if isinstance(data, dict) else None
    if (
        event_type in {
            "checkout.session.completed",
            "customer.subscription.created",
            "customer.subscription.updated",
            "customer.subscription.deleted",
        }
        and isinstance(obj, dict)
    ):
        await sync_subscription_event(
            request.app.state.session_factory,
            event_type,
            obj,
        )
    return {"received": True}
MAX_WEBHOOK_BODY_BYTES = 1_000_000


@router.get("/whatsapp")
async def verify_whatsapp_webhook(
    request: Request,
    mode: str | None = Query(default=None, alias="hub.mode"),
    token: str | None = Query(default=None, alias="hub.verify_token"),
    challenge: str | None = Query(default=None, alias="hub.challenge"),
) -> str:
    settings: Settings = request.app.state.settings
    if mode != "subscribe" or not settings.meta_verify_token:
        raise HTTPException(status_code=403, detail="WhatsApp webhook verification failed.")
    if not hmac.compare_digest(token or "", settings.meta_verify_token):
        raise HTTPException(status_code=403, detail="WhatsApp webhook verification failed.")
    return challenge or ""


@router.post("/whatsapp")
async def receive_whatsapp_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
) -> dict[str, object]:
    settings: Settings = request.app.state.settings
    raw_body = await request.body()
    if len(raw_body) > MAX_WEBHOOK_BODY_BYTES:
        raise HTTPException(status_code=413, detail="WhatsApp webhook payload is too large.")
    if not _is_authorized(request, settings, raw_body):
        raise HTTPException(status_code=403, detail="Invalid WhatsApp webhook signature.")
    try:
        payload = json.loads(raw_body)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="Webhook payload must be valid JSON.") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Webhook payload must be an object.")
    messages = _extract_messages(payload)
    if not messages:
        return {"received": True, "processed": 0}
    if not settings.whatsapp_tenant_id or not settings.whatsapp_user_id:
        return {"received": True, "processed": 0, "reason": "WhatsApp tenant binding is not set."}

    tenant_id = UUID(settings.whatsapp_tenant_id)
    user_id = UUID(settings.whatsapp_user_id)
    context_token = current_tenant_id.set(tenant_id)
    processed = 0
    try:
        factory = request.app.state.session_factory
        async with factory() as session:
            automation_access = await session.scalar(
                select(UserTenantAccess).where(
                    UserTenantAccess.user_id == user_id,
                    UserTenantAccess.tenant_id == tenant_id,
                )
            )
        if automation_access is None or automation_access.role not in {
            UserRole.OWNER,
            UserRole.ADMIN,
        }:
            raise HTTPException(
                status_code=403,
                detail="WhatsApp automation must be bound to a tenant Owner or Admin.",
            )
        for message in messages:
            phone = message["from"]
            async with factory() as session:
                contacts = list(
                    await session.scalars(
                        select(VIPContact).where(VIPContact.tenant_id == tenant_id)
                    )
                )
                vip = next(
                    (
                        contact
                        for contact in contacts
                        if re.sub(r"\D", "", contact.phone_number) == phone
                    ),
                    None,
                )
            priority = "high" if vip is not None else "standard"
            body = message.get("text", "")
            await create_notification(
                factory,
                tenant_id=tenant_id,
                category="whatsapp_inbound",
                severity="high" if vip is not None else "info",
                title=(
                    f"HIGH PRIORITY: WhatsApp from {vip.name}"
                    if vip is not None
                    else "WhatsApp message received"
                ),
                message=(
                    "Inbound WhatsApp message awaits a drafted response and human approval."
                ),
                details={
                    "priority": priority,
                    "requires_approval": True,
                    "phone": _mask_phone(phone),
                    "message_type": message["type"],
                    "message_preview": body[:500],
                    "vip_contact_id": str(vip.id) if vip is not None else None,
                    "external_reply_enabled": not settings.whatsapp_mock_mode,
                },
                actor_user_id=user_id,
            )
            if vip is not None:
                background_tasks.add_task(
                    _run_vip_reply_flow,
                    request,
                    tenant_id,
                    user_id,
                    phone,
                    body,
                    priority,
                )
            processed += 1
    finally:
        current_tenant_id.reset(context_token)
    return {"received": True, "processed": processed}


@router.post("/twilio", name="receive_twilio_webhook")
async def receive_twilio_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
) -> Response:
    settings: Settings = request.app.state.settings
    content_length = request.headers.get("content-length")
    if content_length and content_length.isdigit() and int(content_length) > 64_000:
        raise HTTPException(status_code=413, detail="Twilio webhook payload is too large.")
    if len(await request.body()) > 64_000:
        raise HTTPException(status_code=413, detail="Twilio webhook payload is too large.")
    form = await request.form()
    fields = {key: str(value) for key, value in form.items()}
    if not _is_valid_twilio_request(request, settings, fields):
        raise HTTPException(status_code=403, detail="Invalid Twilio webhook signature.")

    speech = fields.get("SpeechResult", "").strip()
    caller = fields.get("From", "").strip()
    if speech:
        if not caller:
            raise HTTPException(status_code=400, detail="Twilio speech request has no caller.")
        tenant_id, user_id = _twilio_binding(settings)
        call_id = fields.get("CallSid", "")
        if call_id and not await request.app.state.redis.set(
            f"webhook:twilio:voice:{call_id}:speech",
            "1",
            nx=True,
            ex=24 * 60 * 60,
        ):
            from twilio.twiml.voice_response import VoiceResponse

            twiml = VoiceResponse()
            twiml.say("Your request has already been recorded.")
            twiml.hangup()
            return Response(content=str(twiml), media_type="application/xml")
        await create_notification(
            request.app.state.session_factory,
            tenant_id=tenant_id,
            category="twilio_voice_inbound",
            severity="info",
            title="Incoming Twilio call",
            message="A caller's request was received and sent to Digital Life for a draft.",
            details={
                "phone": _mask_phone(re.sub(r"\D", "", caller)),
                "speech_preview": speech[:300],
            },
            actor_user_id=user_id,
        )
        background_tasks.add_task(
            _process_twilio_inbound,
            request,
            caller,
            speech,
            "voice",
        )
        from twilio.twiml.voice_response import VoiceResponse

        twiml = VoiceResponse()
        twiml.say("Thank you. Your request has been recorded for review.")
        twiml.hangup()
        return Response(content=str(twiml), media_type="application/xml")

    if fields.get("CallSid"):
        from twilio.twiml.voice_response import Gather, VoiceResponse

        callback_url = settings.twilio_webhook_url or str(request.url)
        twiml = VoiceResponse()
        gather = Gather(
            input="speech",
            action=callback_url,
            method="POST",
            speech_timeout="auto",
            timeout=8,
        )
        gather.say("Please tell Bhairav what you need.")
        twiml.append(gather)
        twiml.say("I did not receive a request. Goodbye.")
        twiml.hangup()
        return Response(content=str(twiml), media_type="application/xml")

    body = fields.get("Body", "").strip()
    if caller and body:
        tenant_id, user_id = _twilio_binding(settings)
        message_id = fields.get("MessageSid", "")
        if message_id and not await request.app.state.redis.set(
            f"webhook:twilio:sms:{message_id}",
            "1",
            nx=True,
            ex=24 * 60 * 60,
        ):
            return Response(content="<Response></Response>", media_type="application/xml")
        await create_notification(
            request.app.state.session_factory,
            tenant_id=tenant_id,
            category="twilio_sms_inbound",
            severity="info",
            title="Incoming SMS received",
            message="An incoming SMS is being prepared for review.",
            details={
                "phone": _mask_phone(re.sub(r"\D", "", caller)),
                "message_preview": body[:300],
            },
            actor_user_id=user_id,
        )
        background_tasks.add_task(
            _process_twilio_inbound,
            request,
            caller,
            body,
            "sms",
        )

    return Response(content="<Response></Response>", media_type="application/xml")


def _is_valid_twilio_request(
    request: Request,
    settings: Settings,
    fields: dict[str, str],
) -> bool:
    if not settings.twilio_auth_token:
        client_host = request.client.host if request.client else ""
        return settings.mock_mode and client_host in {"127.0.0.1", "::1", "testclient"}
    if settings.environment == "production" and not settings.twilio_webhook_url:
        logger.error("twilio_webhook_url_required_for_production")
        return False
    from twilio.request_validator import RequestValidator

    signature = request.headers.get("X-Twilio-Signature", "")
    url = settings.twilio_webhook_url or str(request.url)
    return RequestValidator(settings.twilio_auth_token).validate(url, fields, signature)


def _twilio_binding(settings: Settings) -> tuple[UUID, UUID]:
    if not settings.twilio_tenant_id or not settings.twilio_user_id:
        raise HTTPException(
            status_code=503,
            detail="Configure TWILIO_TENANT_ID and TWILIO_USER_ID for Twilio routing.",
        )
    tenant, user = settings.twilio_tenant_id, settings.twilio_user_id
    try:
        return UUID(tenant), UUID(user)
    except ValueError as exc:
        raise HTTPException(status_code=503, detail="Twilio tenant binding is invalid.") from exc


async def _process_twilio_inbound(
    request: Request,
    phone: str,
    message: str,
    channel: str,
) -> None:
    settings: Settings = request.app.state.settings
    tenant_id, user_id = _twilio_binding(settings)
    factory = request.app.state.session_factory
    tenant_token = current_tenant_id.set(tenant_id)
    try:
        async with factory() as session:
            access = await session.scalar(
                select(UserTenantAccess).where(
                    UserTenantAccess.user_id == user_id,
                    UserTenantAccess.tenant_id == tenant_id,
                )
            )
            if access is None or access.role not in {UserRole.OWNER, UserRole.ADMIN}:
                raise RuntimeError("Twilio automation must be bound to a tenant Owner or Admin.")
            scope = await session.scalar(
                select(AgentScope).where(
                    AgentScope.tenant_id == tenant_id,
                    AgentScope.role == access.role,
                )
            )
        if scope is None:
            raise RuntimeError("No agent scope is configured for Twilio automation.")
        allowed_agents, allowed_tools = resolve_agent_scope(
            access.role,
            scope.allowed_agents,
            scope.allowed_tools,
        )
        conversation_id, _, thread_id = await prepare_chat(
            factory,
            user_id=user_id,
            conversation_id=None,
            business_id=None,
            tenant_id=tenant_id,
            title=f"Twilio {channel} from {phone[-4:]}",
        )
        task = f"Draft a reply to the incoming Twilio {channel} from {phone}."
        await request.app.state.graph.ainvoke(
            {
                "messages": [HumanMessage(content=task)],
                "task": task,
                "image_data": "",
                "business_id": "",
                "tenant_id": str(tenant_id),
                "user_id": str(user_id),
                "conversation_id": str(conversation_id),
                "user_role": access.role.value,
                "allowed_agents": allowed_agents,
                "allowed_tools": allowed_tools,
                "risk_level": "low",
                "requires_approval": False,
                "pending_action": {},
                "approval_id": "",
                "memory_context": "",
                "tool_results": [],
                "audit_trail": [],
                "artifacts": [],
                "twilio_inbound": {
                    "phone": phone,
                    "message": message,
                    "channel": channel,
                },
            },
            config={
                "configurable": {
                    "thread_id": thread_id,
                    "session_factory": factory,
                    "actor_user_id": str(user_id),
                    "conversation_id": str(conversation_id),
                    "business_id": "",
                    "tenant_id": str(tenant_id),
                }
            },
        )
    except Exception:
        logger.exception("twilio_inbound_routing_failed", tenant_id=str(tenant_id))
    finally:
        current_tenant_id.reset(tenant_token)


async def _run_vip_reply_flow(
    request: Request,
    tenant_id: UUID,
    user_id: UUID,
    phone: str,
    message: str,
    priority: str,
) -> None:
    try:
        await _trigger_vip_reply_flow(
            request,
            tenant_id=tenant_id,
            user_id=user_id,
            phone=phone,
            message=message,
            priority=priority,
        )
    except Exception:
        logger.exception("whatsapp_vip_reply_approval_failed", tenant_id=str(tenant_id))


async def _trigger_vip_reply_flow(
    request: Request,
    *,
    tenant_id: UUID,
    user_id: UUID,
    phone: str,
    message: str,
    priority: str,
) -> None:
    factory = request.app.state.session_factory
    conversation_id, _, thread_id = await prepare_chat(
        factory,
        user_id=user_id,
        conversation_id=None,
        business_id=None,
        tenant_id=tenant_id,
        title=f"WhatsApp VIP {phone[-4:]}",
    )
    async with factory() as session:
        access = await session.scalar(
            select(UserTenantAccess).where(
                UserTenantAccess.user_id == user_id,
                UserTenantAccess.tenant_id == tenant_id,
            )
        )
        if access is None:
            raise HTTPException(
                status_code=403,
                detail="WhatsApp automation user has no access to the configured tenant.",
            )
        scope = await session.scalar(
            select(AgentScope).where(
                AgentScope.tenant_id == tenant_id,
                AgentScope.role == access.role,
            )
        )
    if scope is None:
        raise HTTPException(status_code=403, detail="No agent scope is configured for WhatsApp.")
    allowed_agents, allowed_tools = resolve_agent_scope(
        access.role,
        scope.allowed_agents,
        scope.allowed_tools,
    )
    task = f"Draft a reply to the incoming WhatsApp message from {phone}."
    graph_input = {
        "messages": [HumanMessage(content=task)],
        "task": task,
        "image_data": "",
        "business_id": "",
        "tenant_id": str(tenant_id),
        "user_id": str(user_id),
        "conversation_id": str(conversation_id),
        "user_role": access.role.value,
        "allowed_agents": allowed_agents,
        "allowed_tools": allowed_tools,
        "risk_level": "low",
        "requires_approval": False,
        "pending_action": {},
        "approval_id": "",
        "memory_context": "",
        "tool_results": [],
        "audit_trail": [],
        "artifacts": [],
        "whatsapp_inbound": {
            "phone": phone,
            "message": message,
            "priority": priority,
        },
    }
    await request.app.state.graph.ainvoke(
        graph_input,
        config={
            "configurable": {
                "thread_id": thread_id,
                "session_factory": factory,
                "actor_user_id": str(user_id),
                "conversation_id": str(conversation_id),
                "business_id": "",
                "tenant_id": str(tenant_id),
            }
        },
    )


def _is_authorized(request: Request, settings: Settings, body: bytes) -> bool:
    signature = request.headers.get("X-Hub-Signature-256", "")
    if settings.meta_app_secret:
        expected = "sha256=" + hmac.new(
            settings.meta_app_secret.encode(),
            body,
            hashlib.sha256,
        ).hexdigest()
        return hmac.compare_digest(signature, expected)
    client_host = request.client.host if request.client else ""
    return (
        settings.whatsapp_mock_mode
        and client_host in {"127.0.0.1", "::1", "testclient"}
        and bool(settings.meta_verify_token)
    )


def _extract_messages(payload: dict[str, Any]) -> list[dict[str, str]]:
    messages: list[dict[str, str]] = []
    entries = payload.get("entry", [])
    if not isinstance(entries, list):
        return messages
    for entry in entries:
        changes = entry.get("changes", []) if isinstance(entry, dict) else []
        if not isinstance(changes, list):
            continue
        for change in changes:
            value = change.get("value", {}) if isinstance(change, dict) else {}
            incoming = value.get("messages", []) if isinstance(value, dict) else []
            if not isinstance(incoming, list):
                continue
            for message in incoming:
                if not isinstance(message, dict) or not isinstance(message.get("from"), str):
                    continue
                message_type = message.get("type", "unknown")
                text = ""
                if message_type == "text":
                    text_value = message.get("text", {})
                    text = text_value.get("body", "") if isinstance(text_value, dict) else ""
                elif message_type in {"image", "audio"}:
                    media = message.get(message_type, {})
                    text = (
                        f"[{message_type} media id: {media.get('id', 'unknown')}]"
                        if isinstance(media, dict)
                        else f"[{message_type} message]"
                    )
                messages.append(
                    {
                        "from": re.sub(r"\D", "", message["from"]),
                        "type": str(message_type),
                        "text": str(text),
                    }
                )
    return messages


def _mask_phone(phone: str) -> str:
    return f"***{phone[-4:]}"
