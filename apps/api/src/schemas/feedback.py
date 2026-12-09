from typing import Literal
from uuid import UUID

from pydantic import Field, field_validator, model_validator

from src.schemas.common import Schema


class FeedbackCreate(Schema):
    conversation_id: UUID
    prompt: str = Field(min_length=1, max_length=20_000)
    response: str = Field(min_length=1, max_length=20_000)
    rating: Literal["positive", "negative", "edited"]
    edited_response: str | None = Field(default=None, max_length=20_000)

    @field_validator("prompt", "response")
    @classmethod
    def normalize_required_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("This value cannot be empty.")
        return normalized

    @field_validator("edited_response")
    @classmethod
    def normalize_edited_response(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        return normalized or None

    @model_validator(mode="after")
    def require_edited_response(self) -> "FeedbackCreate":
        if self.rating == "edited" and not (self.edited_response or "").strip():
            raise ValueError("An edited response is required for edit feedback.")
        return self


class FeedbackRead(Schema):
    id: UUID
    rating: str
