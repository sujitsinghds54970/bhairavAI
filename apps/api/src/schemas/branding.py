import re
from datetime import datetime
from typing import Self
from urllib.parse import urlparse

from pydantic import Field, HttpUrl, field_validator, model_validator

from src.schemas.common import Schema


def _validate_color(value: str) -> str:
    if not re.fullmatch(r"#[0-9A-Fa-f]{6}", value):
        raise ValueError("Colors must be six-digit hexadecimal values.")
    return value.upper()


class OwnerBrandingUpdate(Schema):
    agent_name: str = Field(min_length=1, max_length=100)
    creator_name: str = Field(min_length=1, max_length=200)
    agent_description: str = Field(min_length=1, max_length=1_000)
    primary_color: str
    background_color: str
    accent_color: str
    promo_content: str | None = Field(default=None, max_length=500)
    promo_target_url: HttpUrl | None = None
    promo_video_url: HttpUrl | None = None
    promo_is_active: bool = False
    logo_url: str | None = Field(default=None, max_length=2_000)
    favicon_url: str | None = Field(default=None, max_length=2_000)
    allow_public_paid_models: bool = False
    require_phone_otp: bool = False
    show_public_orb: bool = False
    allow_public_voice: bool = False
    voice_presence_enabled: bool = False
    voice_spoken_responses: bool = True
    voice_barge_in: bool = True
    voice_wake_sensitivity: float = Field(default=0.5, ge=0.1, le=0.9)

    @field_validator("agent_name", "creator_name", "agent_description", "promo_content")
    @classmethod
    def strip_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized and value is not None:
            raise ValueError("This value cannot be empty.")
        return normalized

    @field_validator("primary_color", "background_color", "accent_color")
    @classmethod
    def validate_colors(cls, value: str) -> str:
        return _validate_color(value)

    @field_validator("promo_target_url", "promo_video_url")
    @classmethod
    def require_https_urls(cls, value: HttpUrl | None) -> HttpUrl | None:
        if value is not None and value.scheme != "https":
            raise ValueError("Promotion URLs must use HTTPS.")
        return value

    @field_validator("logo_url", "favicon_url")
    @classmethod
    def validate_brand_asset_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        parsed = urlparse(value)
        if value.startswith("/api/v1/branding/assets/") and not parsed.netloc:
            return value
        if parsed.scheme != "https" or not parsed.netloc:
            raise ValueError("Brand asset URLs must be HTTPS or an internal branding asset path.")
        return value

    @model_validator(mode="after")
    def validate_active_promotion(self) -> Self:
        if self.promo_is_active and not (self.promo_content or self.promo_video_url):
            raise ValueError("An active promotion needs banner text or a video URL.")
        return self


class BrandingRead(Schema):
    agent_name: str
    creator_name: str
    agent_description: str
    primary_color: str
    background_color: str
    accent_color: str
    promo_content: str | None
    promo_target_url: str | None
    promo_video_url: str | None
    promo_is_active: bool
    logo_url: str | None
    favicon_url: str | None
    allow_public_paid_models: bool
    require_phone_otp: bool
    show_public_orb: bool
    allow_public_voice: bool
    voice_presence_enabled: bool
    voice_spoken_responses: bool
    voice_barge_in: bool
    voice_wake_sensitivity: float
    updated_at: datetime


class PublicBrandingRead(Schema):
    agent_name: str
    creator_name: str
    agent_description: str
    primary_color: str
    background_color: str
    accent_color: str
    logo_url: str | None
    favicon_url: str | None
    allow_public_paid_models: bool
    require_phone_otp: bool
    show_public_orb: bool
    allow_public_voice: bool


class PromotionRead(Schema):
    content: str
    target_url: str
    video_url: str | None = None


class SharedMessage(Schema):
    role: str
    content: str = Field(min_length=1, max_length=20_000)

    @field_validator("role")
    @classmethod
    def validate_role(cls, value: str) -> str:
        if value not in {"user", "assistant"}:
            raise ValueError("Shared messages must be user or assistant messages.")
        return value

    @field_validator("content")
    @classmethod
    def normalize_content(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Shared messages cannot be empty.")
        return normalized


class SharedConversationCreate(Schema):
    messages: list[SharedMessage] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def bound_total_content(self) -> Self:
        if sum(len(message.content) for message in self.messages) > 100_000:
            raise ValueError("Shared conversation content cannot exceed 100,000 characters.")
        return self


class SharedConversationRead(Schema):
    id: str
    messages: list[SharedMessage]
    created_at: datetime
