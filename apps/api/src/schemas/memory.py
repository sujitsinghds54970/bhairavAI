from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from pydantic import Field, StringConstraints

from src.schemas.common import Schema

MemoryText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class MemoryUploadRequest(Schema):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200_000)]
    business_id: UUID
    metadata: dict[str, Any] = Field(default_factory=dict)


class MemoryUploadResponse(Schema):
    stored_count: int
    memory_ids: list[UUID]


class MemorySearchRequest(Schema):
    query: MemoryText
    business_id: UUID
    limit: int = Field(default=5, ge=1, le=100)


class MemoryResult(Schema):
    id: UUID
    business_id: str | None
    content: str
    metadata: dict[str, Any]
    created_at: datetime
    score: float


class MemorySearchResponse(Schema):
    results: list[MemoryResult]
