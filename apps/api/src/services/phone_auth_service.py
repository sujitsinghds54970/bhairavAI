import hashlib
import hmac
import re
import secrets

from redis.asyncio import Redis

from src.core.config import Settings
from src.core.exceptions import AuthenticationError, ConflictError
from src.infrastructure.phone_sms import SmsDeliveryError, send_phone_otp

_PHONE_NUMBER_PATTERN = re.compile(r"^\+[1-9]\d{7,14}$")
_OTP_TTL_SECONDS = 300
_OTP_MAX_ATTEMPTS = 5
_OTP_COOLDOWN_SECONDS = 60


def normalize_phone_number(phone_number: str) -> str:
    normalized = phone_number.strip()
    if not _PHONE_NUMBER_PATTERN.fullmatch(normalized):
        raise ValueError("Phone number must use international E.164 format.")
    return normalized


def _otp_keys(phone_number: str) -> tuple[str, str, str]:
    phone_hash = hashlib.sha256(phone_number.encode()).hexdigest()
    prefix = f"auth:phone-otp:{phone_hash}"
    return prefix, f"{prefix}:attempts", f"{prefix}:cooldown"


def _code_digest(phone_number: str, code: str, settings: Settings) -> str:
    payload = f"{phone_number}:{code}".encode()
    return hmac.new(settings.jwt_secret.encode(), payload, hashlib.sha256).hexdigest()


async def request_phone_otp(
    redis: Redis,
    phone_number: str,
    settings: Settings,
) -> str | None:
    normalized = normalize_phone_number(phone_number)
    otp_key, attempts_key, cooldown_key = _otp_keys(normalized)
    reserved = await redis.set(
        cooldown_key,
        "1",
        ex=_OTP_COOLDOWN_SECONDS,
        nx=True,
    )
    if not reserved:
        raise ConflictError("Please wait before requesting another verification code.")

    code = f"{secrets.randbelow(1_000_000):06d}"
    await redis.set(otp_key, _code_digest(normalized, code, settings), ex=_OTP_TTL_SECONDS)
    await redis.set(attempts_key, "0", ex=_OTP_TTL_SECONDS)
    try:
        mock_delivery = not await send_phone_otp(normalized, code, settings)
    except SmsDeliveryError:
        await redis.delete(otp_key, attempts_key, cooldown_key)
        raise
    if mock_delivery:
        if settings.environment != "development":
            await redis.delete(otp_key, attempts_key, cooldown_key)
            raise SmsDeliveryError("Mock phone verification is available only in development.")
        return code
    return None


async def verify_phone_otp(
    redis: Redis,
    phone_number: str,
    code: str,
    settings: Settings,
) -> bool:
    normalized = normalize_phone_number(phone_number)
    otp_key, attempts_key, cooldown_key = _otp_keys(normalized)
    expected_digest = await redis.get(otp_key)
    if not isinstance(expected_digest, str):
        raise AuthenticationError("The verification code is invalid or expired.")
    attempts_value = await redis.get(attempts_key)
    attempts = int(attempts_value) if isinstance(attempts_value, str) else 0
    if attempts >= _OTP_MAX_ATTEMPTS:
        await redis.delete(otp_key, attempts_key, cooldown_key)
        raise AuthenticationError("Too many invalid verification attempts.")
    actual_digest = _code_digest(normalized, code, settings)
    if not hmac.compare_digest(expected_digest, actual_digest):
        attempt_count = await redis.incr(attempts_key)
        await redis.expire(attempts_key, _OTP_TTL_SECONDS)
        if attempt_count >= _OTP_MAX_ATTEMPTS:
            await redis.delete(otp_key, attempts_key, cooldown_key)
        return False
    return True


async def consume_phone_otp(redis: Redis, phone_number: str) -> None:
    normalized = normalize_phone_number(phone_number)
    otp_key, attempts_key, cooldown_key = _otp_keys(normalized)
    await redis.delete(otp_key, attempts_key, cooldown_key)
