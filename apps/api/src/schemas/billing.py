from typing import Literal
from uuid import UUID

from pydantic import Field, field_validator, model_validator

from src.schemas.common import Schema


class SubscriptionPlanWrite(Schema):
    name: str = Field(min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=500)
    price_cents: int = Field(ge=0, le=100_000_000)
    currency: str = Field(default="usd", min_length=3, max_length=3)
    billing_interval: Literal["month", "year"] = "month"
    features: list[str] = Field(default_factory=list, max_length=20)
    stripe_price_id: str | None = Field(
        default=None,
        min_length=8,
        max_length=255,
        pattern=r"^price_[A-Za-z0-9]+$",
    )
    is_active: bool = True

    @field_validator("name")
    @classmethod
    def normalize_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("This value cannot be empty.")
        return normalized

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not normalized.isalpha():
            raise ValueError("Currency must be a three-letter ISO code.")
        return normalized

    @field_validator("features")
    @classmethod
    def normalize_features(cls, values: list[str]) -> list[str]:
        normalized = [value.strip() for value in values]
        if any(not value or len(value) > 160 for value in normalized):
            raise ValueError("Plan features must contain 1 to 160 characters.")
        if len(set(normalized)) != len(normalized):
            raise ValueError("Plan features must be unique.")
        return normalized

    @model_validator(mode="after")
    def validate_stripe_price(self) -> "SubscriptionPlanWrite":
        if self.price_cents > 0 and not self.stripe_price_id:
            raise ValueError("Paid plans require a Stripe Price ID.")
        if self.price_cents == 0 and self.stripe_price_id:
            raise ValueError("Free plans must not use a Stripe Price ID.")
        return self


class SubscriptionPlanRead(SubscriptionPlanWrite):
    id: UUID
