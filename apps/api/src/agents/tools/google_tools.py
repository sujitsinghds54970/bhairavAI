import asyncio
import base64
import json
from datetime import datetime, timedelta
from email.message import EmailMessage
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from src.core.config import Settings, get_settings

_GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
_GMAIL_API = "https://gmail.googleapis.com/gmail/v1"
_CALENDAR_API = "https://www.googleapis.com/calendar/v3"
_MOCK_EMAILS = [
    {
        "id": "mock-email-1",
        "from": "vendor@example.test",
        "subject": "Mock unread supplier update",
        "snippet": "Sample message for Digital Life Agent testing.",
    }
]
_MOCK_EVENTS = [
    {
        "id": "mock-event-1",
        "summary": "Mock planning meeting",
        "start": {"dateTime": "2026-11-02T10:00:00+05:30"},
        "end": {"dateTime": "2026-11-02T10:30:00+05:30"},
    }
]


def _has_google_credentials(settings: Settings) -> bool:
    return all(
        (
            settings.google_client_id,
            settings.google_client_secret,
            settings.google_refresh_token,
        )
    )


async def _access_token(settings: Settings) -> str:
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.post(
            _GOOGLE_TOKEN_URL,
            data={
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "refresh_token": settings.google_refresh_token,
                "grant_type": "refresh_token",
            },
        )
        response.raise_for_status()
        token = response.json().get("access_token")
    if not isinstance(token, str) or not token:
        raise RuntimeError("Google OAuth did not return an access token.")
    return token


async def _google_get(
    url: str,
    settings: Settings,
    *,
    params: dict[str, Any] | None = None,
    access_token: str | None = None,
) -> dict[str, Any]:
    token = access_token or await _access_token(settings)
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.get(
            url,
            params=params,
            headers={"Authorization": f"Bearer {token}"},
        )
        response.raise_for_status()
        payload = response.json()
    if not isinstance(payload, dict):
        raise RuntimeError("Google API returned an unexpected response.")
    return payload


async def get_unread_emails(settings: Settings | None = None) -> dict[str, Any]:
    active_settings = settings or get_settings()
    if not _has_google_credentials(active_settings):
        return {"source": "mock", "emails": _MOCK_EMAILS, "unread_count": len(_MOCK_EMAILS)}
    token = await _access_token(active_settings)
    result = await _google_get(
        f"{_GMAIL_API}/users/me/messages",
        active_settings,
        params={"labelIds": "UNREAD", "maxResults": "20"},
        access_token=token,
    )
    messages = result.get("messages", [])
    async def message_details(item: object) -> dict[str, str] | None:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            return None
        message = await _google_get(
            f"{_GMAIL_API}/users/me/messages/{item['id']}",
            active_settings,
            params={
                "format": "metadata",
                "metadataHeaders": ["From", "Subject"],
            },
            access_token=token,
        )
        headers = message.get("payload", {}).get("headers", [])
        if not isinstance(headers, list):
            headers = []
        return {
            "id": item["id"],
            "from": next(
                (header.get("value", "") for header in headers if header.get("name") == "From"),
                "",
            ),
            "subject": next(
                (
                    header.get("value", "")
                    for header in headers
                    if header.get("name") == "Subject"
                ),
                "",
            ),
            "snippet": message.get("snippet", ""),
        }

    details = await asyncio.gather(*(message_details(item) for item in messages[:20]))
    return {
        "source": "live",
        "emails": [message for message in details if message is not None],
        "unread_count": int(result.get("resultSizeEstimate", len(messages))),
    }


async def get_bank_alert_emails(settings: Settings | None = None) -> dict[str, Any]:
    active_settings = settings or get_settings()
    if active_settings.mock_mode:
        return {"source": "mock", "emails": []}
    if not _has_google_credentials(active_settings):
        return {"source": "mock", "emails": []}
    token = await _access_token(active_settings)
    result = await _google_get(
        f"{_GMAIL_API}/users/me/messages",
        active_settings,
        params={
            "q": "in:inbox {bank debit credited transaction payment}",
            "maxResults": "50",
        },
        access_token=token,
    )
    messages = result.get("messages", [])

    def decode_body(value: str) -> str:
        try:
            return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)).decode(
                "utf-8",
                errors="replace",
            )
        except (ValueError, UnicodeDecodeError):
            return ""

    async def message_details(item: object) -> dict[str, str] | None:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            return None
        message = await _google_get(
            f"{_GMAIL_API}/users/me/messages/{item['id']}",
            active_settings,
            params={"format": "full"},
            access_token=token,
        )
        payload = message.get("payload", {})
        body_parts: list[str] = []

        def collect(part: object) -> None:
            if not isinstance(part, dict):
                return
            body = part.get("body")
            data = body.get("data") if isinstance(body, dict) else None
            if isinstance(data, str):
                decoded = decode_body(data)
                if decoded:
                    body_parts.append(decoded)
            children = part.get("parts", [])
            if isinstance(children, list):
                for child in children:
                    collect(child)

        collect(payload)
        headers = payload.get("headers", []) if isinstance(payload, dict) else []
        if not isinstance(headers, list):
            headers = []
        subject = next(
            (header.get("value", "") for header in headers
             if isinstance(header, dict) and header.get("name") == "Subject"),
            "",
        )
        return {
            "id": item["id"],
            "subject": subject,
            "body": "\n".join(body_parts)[:20_000],
        }

    details = await asyncio.gather(*(message_details(item) for item in messages[:50]))
    return {"source": "live", "emails": [item for item in details if item is not None]}


async def get_upcoming_events(settings: Settings | None = None) -> dict[str, Any]:
    active_settings = settings or get_settings()
    if not _has_google_credentials(active_settings):
        return {"source": "mock", "events": _MOCK_EVENTS}
    today = datetime.now(ZoneInfo("Asia/Kolkata")).replace(
        hour=0,
        minute=0,
        second=0,
        microsecond=0,
    )
    tomorrow = today + timedelta(days=1)
    result = await _google_get(
        f"{_CALENDAR_API}/calendars/primary/events",
        active_settings,
        params={
            "timeMin": today.isoformat(),
            "timeMax": tomorrow.isoformat(),
            "singleEvents": "true",
            "orderBy": "startTime",
            "maxResults": "50",
        },
    )
    events = result.get("items", [])
    return {"source": "live", "events": events if isinstance(events, list) else []}


async def send_google_email(
    recipient: str,
    subject: str,
    body: str,
    settings: Settings | None = None,
) -> dict[str, Any]:
    active_settings = settings or get_settings()
    if not _has_google_credentials(active_settings):
        return {
            "source": "mock",
            "sent": False,
            "recipient": recipient,
            "subject": subject,
            "message": "Google OAuth credentials are missing; email was not sent.",
        }
    email = EmailMessage()
    email["To"] = recipient
    email["Subject"] = subject
    email.set_content(body)
    raw_message = base64.urlsafe_b64encode(email.as_bytes()).decode("ascii")
    token = await _access_token(active_settings)
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.post(
            f"{_GMAIL_API}/users/me/messages/send",
            headers={"Authorization": f"Bearer {token}"},
            json={"raw": raw_message},
        )
        response.raise_for_status()
        result = response.json()
    return {
        "source": "live",
        "sent": True,
        "message_id": result.get("id", ""),
        "recipient": recipient,
        "subject": subject,
    }


async def create_calendar_event(
    summary: str,
    start: str,
    end: str,
    settings: Settings | None = None,
) -> dict[str, Any]:
    active_settings = settings or get_settings()
    if not _has_google_credentials(active_settings):
        return {
            "source": "mock",
            "created": False,
            "summary": summary,
            "message": "Google OAuth credentials are missing; event was not created.",
        }
    token = await _access_token(active_settings)
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.post(
            f"{_CALENDAR_API}/calendars/primary/events",
            headers={"Authorization": f"Bearer {token}"},
            json={"summary": summary, "start": {"dateTime": start}, "end": {"dateTime": end}},
        )
        response.raise_for_status()
        result = response.json()
    return {"source": "live", "created": True, **result}


async def send_whatsapp_message(
    phone: str,
    text: str,
    settings: Settings | None = None,
) -> dict[str, Any]:
    from src.core.logging import get_logger

    active_settings = settings or get_settings()
    if active_settings.whatsapp_mock_mode:
        get_logger(__name__).info(
            "whatsapp_mock_message",
            phone=phone,
            text=text,
        )
        return {"source": "mock", "sent": False, "phone": phone, "text": text}
    if not active_settings.whatsapp_access_token or not active_settings.whatsapp_phone_number_id:
        raise RuntimeError("WhatsApp Cloud API credentials are not configured.")
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.post(
            f"https://graph.facebook.com/v21.0/{active_settings.whatsapp_phone_number_id}/messages",
            headers={"Authorization": f"Bearer {active_settings.whatsapp_access_token}"},
            json={
                "messaging_product": "whatsapp",
                "to": phone,
                "type": "text",
                "text": {"body": text},
            },
        )
        response.raise_for_status()
        return {"source": "live", "sent": True, "response": response.json()}


def format_google_result(value: dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, default=str)
