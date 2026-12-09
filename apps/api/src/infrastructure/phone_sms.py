import asyncio

from twilio.base.exceptions import TwilioException
from twilio.rest import Client

from src.core.config import Settings
from src.core.logging import get_logger

logger = get_logger(__name__)


class SmsDeliveryError(RuntimeError):
    pass


def _mask_phone(phone_number: str) -> str:
    return f"{phone_number[:3]}***{phone_number[-2:]}"


async def send_phone_otp(
    phone_number: str,
    code: str,
    settings: Settings,
) -> bool:
    if settings.mock_mode:
        logger.info("phone_otp_mock_delivery", phone_number=_mask_phone(phone_number))
        return False
    if not (
        settings.twilio_account_sid
        and settings.twilio_auth_token
        and settings.twilio_phone_number
    ):
        raise SmsDeliveryError("Phone verification SMS is not configured.")

    client = Client(settings.twilio_account_sid, settings.twilio_auth_token)
    try:
        await asyncio.to_thread(
            client.messages.create,
            to=phone_number,
            from_=settings.twilio_phone_number,
            body=f"Your Bhairav verification code is {code}. It expires in 5 minutes.",
        )
    except TwilioException as exc:
        logger.warning(
            "phone_otp_delivery_failed",
            phone_number=_mask_phone(phone_number),
            error_type=type(exc).__name__,
        )
        raise SmsDeliveryError("Phone verification SMS could not be delivered.") from exc
    return True
