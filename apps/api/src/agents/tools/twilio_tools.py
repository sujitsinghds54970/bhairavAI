import asyncio
from typing import Any

from pydantic import BaseModel, Field
from twilio.rest import Client

from src.core.config import Settings, get_settings


class SendSmsInput(BaseModel):
    to: str = Field(min_length=7, max_length=32)
    body: str = Field(min_length=1, max_length=1_600)


class InitiateCallInput(BaseModel):
    to: str = Field(min_length=7, max_length=32)
    script: str = Field(min_length=1, max_length=4_000)


def _client(settings: Settings) -> Client:
    if not settings.twilio_account_sid or not settings.twilio_auth_token:
        raise RuntimeError("Twilio credentials are not configured.")
    return Client(settings.twilio_account_sid, settings.twilio_auth_token)


async def send_sms(
    to: str,
    body: str,
    settings: Settings | None = None,
) -> dict[str, Any]:
    active_settings = settings or get_settings()
    if active_settings.mock_mode:
        return {"source": "mock", "sent": False, "to": to, "body": body}
    if not active_settings.twilio_phone_number:
        raise RuntimeError("TWILIO_PHONE_NUMBER is not configured.")
    message = await asyncio.to_thread(
        _client(active_settings).messages.create,
        to=to,
        from_=active_settings.twilio_phone_number,
        body=body,
    )
    return {"source": "live", "sent": True, "sid": message.sid, "to": to}


async def initiate_call(
    to: str,
    script: str,
    settings: Settings | None = None,
) -> dict[str, Any]:
    active_settings = settings or get_settings()
    if active_settings.mock_mode:
        return {"source": "mock", "initiated": False, "to": to, "script": script}
    if not active_settings.twilio_phone_number:
        raise RuntimeError("TWILIO_PHONE_NUMBER is not configured.")
    from twilio.twiml.voice_response import VoiceResponse

    response = VoiceResponse()
    response.say(script)
    client = _client(active_settings)
    call = await asyncio.to_thread(
        client.calls.create,
        to=to,
        from_=active_settings.twilio_phone_number,
        twiml=str(response),
        **(
            {"status_callback": active_settings.twilio_voice_url}
            if active_settings.twilio_voice_url
            else {}
        ),
    )
    return {"source": "live", "initiated": True, "sid": call.sid, "to": to}
