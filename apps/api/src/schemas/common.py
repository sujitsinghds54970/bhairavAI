from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class Schema(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class TimestampedSchema(Schema):
    id: UUID


class Page[T](Schema):
    items: list[T]
    total: int = Field(ge=0)
    limit: int = Field(gt=0)
    offset: int = Field(ge=0)


class ErrorDetail(Schema):
    code: str
    message: str | None = None


class ErrorResponse(Schema):
    error: ErrorDetail
