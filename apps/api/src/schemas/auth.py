import re
from typing import Literal
from uuid import UUID

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator

from src.schemas.common import Schema


class AuthStatusResponse(Schema):
    setup_required: bool
    deployment_mode: Literal["personal", "saas"]


class PasswordLoginRequest(Schema):
    email: str | None = Field(
        default=None,
        min_length=5,
        max_length=320,
        pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$",
    )
    master_password: SecretStr = Field(min_length=1, max_length=256)


class PublicSignupRequest(Schema):
    full_name: str = Field(min_length=1, max_length=200)
    email: str = Field(
        min_length=5,
        max_length=320,
        pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$",
    )
    username: str | None = Field(
        default=None,
        min_length=3,
        max_length=32,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$",
    )
    password: SecretStr = Field(min_length=12, max_length=256)

    @field_validator("full_name")
    @classmethod
    def normalize_full_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Full name cannot be empty.")
        return normalized


class PublicPasswordLoginRequest(Schema):
    identifier: str | None = Field(default=None, min_length=3, max_length=320)
    email: str | None = Field(default=None, min_length=5, max_length=320)
    master_password: SecretStr = Field(
        min_length=1,
        max_length=256,
        validation_alias=AliasChoices("master_password", "password"),
    )

    @model_validator(mode="after")
    def require_identifier(self) -> "PublicPasswordLoginRequest":
        if not (self.identifier or self.email):
            raise ValueError("An email, username, or phone number is required.")
        return self


class PhoneNumberRequest(Schema):
    phone_number: str = Field(min_length=9, max_length=16)

    @field_validator("phone_number")
    @classmethod
    def validate_phone_number(cls, value: str) -> str:
        normalized = value.strip()
        if not re.fullmatch(r"\+[1-9]\d{7,14}", normalized):
            raise ValueError("Phone number must use international E.164 format.")
        return normalized


class PhoneSignupRequest(PhoneNumberRequest):
    username: str = Field(
        min_length=3,
        max_length=32,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$",
    )
    password: SecretStr = Field(min_length=12, max_length=256)


class PhoneOtpVerifyRequest(PhoneSignupRequest):
    code: str = Field(pattern=r"^\d{6}$")


class PhoneOtpPolicyRead(Schema):
    require_phone_otp: bool


class AuthResponse(Schema):
    status: Literal["authenticated", "voice_verified"]
    is_saas_admin: bool = False


class WebAuthnRequest(Schema):
    credential: dict[str, object] | None = None
    device_name: str = Field(default="Passkey", min_length=1, max_length=120)
    target_user_id: UUID | None = None


class SelectTenantRequest(Schema):
    tenant_id: UUID
