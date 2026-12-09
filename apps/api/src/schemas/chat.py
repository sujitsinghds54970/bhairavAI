import base64
import binascii
from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import StringConstraints, field_validator

from src.schemas.common import Schema

NonEmptyText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=20_000),
]


def _validate_image_data(value: str | None) -> str | None:
    if value is None:
        return None
    prefix, separator, encoded = value.partition(",")
    allowed_prefixes = (
        "data:image/jpeg;base64",
        "data:image/png;base64",
        "data:image/webp;base64",
    )
    if not separator or prefix not in allowed_prefixes or not encoded:
        raise ValueError("Image must be a base64-encoded JPEG, PNG, or WebP data URL")
    try:
        image_bytes = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("Image data is not valid base64") from exc
    if len(image_bytes) > 8 * 1024 * 1024:
        raise ValueError("Image must be 8 MB or smaller")
    has_valid_signature = (
        prefix == "data:image/jpeg;base64" and image_bytes.startswith(b"\xff\xd8\xff")
    ) or (
        prefix == "data:image/png;base64" and image_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    ) or (
        prefix == "data:image/webp;base64"
        and image_bytes.startswith(b"RIFF")
        and image_bytes[8:12] == b"WEBP"
    )
    if not has_valid_signature:
        raise ValueError("Image contents do not match the declared image format")
    return value


class ChatRequest(Schema):
    message: NonEmptyText
    conversation_id: UUID | None = None
    message_id: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
    ] | None = None
    business_id: UUID | None = None
    image_data: Annotated[str, StringConstraints(max_length=11_200_000)] | None = None

    @field_validator("image_data")
    @classmethod
    def validate_image_data(cls, value: str | None) -> str | None:
        return _validate_image_data(value)


class ChatMessageEdit(Schema):
    conversation_id: UUID
    message: NonEmptyText
    image_data: Annotated[str, StringConstraints(max_length=11_200_000)] | None = None

    @field_validator("image_data")
    @classmethod
    def validate_image_data(cls, value: str | None) -> str | None:
        return _validate_image_data(value)


class PublicChatRequest(Schema):
    message: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=20_000),
    ]
    image_data: Annotated[str, StringConstraints(max_length=11_200_000)] | None = None

    @field_validator("image_data")
    @classmethod
    def validate_image_data(cls, value: str | None) -> str | None:
        return _validate_image_data(value)


class PublicChatArtifact(Schema):
    filename: str
    mime_type: str
    data_base64: str


class PublicChatResponse(Schema):
    message: str
    artifacts: list[PublicChatArtifact]


class ChatResponse(Schema):
    conversation_id: UUID
    message: str
    created_at: datetime
    status: str
