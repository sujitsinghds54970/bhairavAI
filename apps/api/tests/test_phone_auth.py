import re

import pytest
from pydantic import ValidationError

from src.core.config import Settings
from src.core.exceptions import AuthenticationError, ConflictError
from src.schemas.auth import PhoneNumberRequest
from src.services import phone_auth_service


class FakeRedis:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    async def set(
        self,
        key: str,
        value: str,
        *,
        ex: int,
        nx: bool = False,
    ) -> bool:
        if nx and key in self.values:
            return False
        self.values[key] = value
        return True

    async def get(self, key: str) -> str | None:
        return self.values.get(key)

    async def incr(self, key: str) -> int:
        self.values[key] = str(int(self.values.get(key, "0")) + 1)
        return int(self.values[key])

    async def expire(self, key: str, seconds: int) -> bool:
        return key in self.values

    async def delete(self, *keys: str) -> int:
        deleted = 0
        for key in keys:
            deleted += int(self.values.pop(key, None) is not None)
        return deleted


def test_phone_schema_matches_supported_e164_range() -> None:
    assert PhoneNumberRequest(phone_number=" +14155552671 ").phone_number == "+14155552671"
    with pytest.raises(ValidationError):
        PhoneNumberRequest(phone_number="+1234567")
    with pytest.raises(ValidationError):
        PhoneNumberRequest(phone_number="+1234567890123456")


def test_database_settings_require_postgresql_asyncpg() -> None:
    settings = Settings(
        _env_file=None,
        database_url="postgresql+psycopg://user:pass@localhost/db",
    )
    assert settings.database_url == "postgresql+asyncpg://user:pass@localhost/db"
    with pytest.raises(ValidationError, match="asyncpg"):
        Settings(_env_file=None, database_url="sqlite:///test.db")


@pytest.mark.asyncio
async def test_mock_phone_otp_can_be_verified_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    redis = FakeRedis()
    settings = Settings(_env_file=None, environment="development", mock_mode=True)

    async def mock_delivery(_phone: str, _code: str, _settings: Settings) -> bool:
        return False

    monkeypatch.setattr(phone_auth_service, "send_phone_otp", mock_delivery)
    code = await phone_auth_service.request_phone_otp(redis, "+14155552671", settings)

    assert code is not None
    assert re.fullmatch(r"\d{6}", code)
    otp_key, _, _ = phone_auth_service._otp_keys("+14155552671")
    assert redis.values[otp_key] != code
    assert await phone_auth_service.verify_phone_otp(
        redis,
        "+14155552671",
        code,
        settings,
    )
    await phone_auth_service.consume_phone_otp(redis, "+14155552671")
    with pytest.raises(AuthenticationError, match="invalid or expired"):
        await phone_auth_service.verify_phone_otp(
            redis,
            "+14155552671",
            code,
            settings,
        )


@pytest.mark.asyncio
async def test_phone_otp_cooldown_prevents_resending(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    redis = FakeRedis()
    settings = Settings(_env_file=None, environment="development", mock_mode=True)

    async def mock_delivery(_phone: str, _code: str, _settings: Settings) -> bool:
        return False

    monkeypatch.setattr(phone_auth_service, "send_phone_otp", mock_delivery)
    await phone_auth_service.request_phone_otp(redis, "+14155552671", settings)

    with pytest.raises(ConflictError, match="wait before requesting"):
        await phone_auth_service.request_phone_otp(redis, "+14155552671", settings)


@pytest.mark.asyncio
async def test_production_mock_sms_does_not_report_a_code_as_sent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    redis = FakeRedis()
    settings = Settings(
        _env_file=None,
        environment="production",
        mock_mode=True,
        jwt_secret="test-jwt-secret-that-is-long-enough",
        voice_profile_encryption_key="test-voice-encryption-key-long-enough",
    )

    async def mock_delivery(_phone: str, _code: str, _settings: Settings) -> bool:
        return False

    monkeypatch.setattr(phone_auth_service, "send_phone_otp", mock_delivery)
    with pytest.raises(
        phone_auth_service.SmsDeliveryError,
        match="only in development",
    ):
        await phone_auth_service.request_phone_otp(redis, "+14155552671", settings)
    assert not redis.values
