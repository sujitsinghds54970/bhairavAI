from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import Field, field_validator

from src.schemas.common import Schema, TimestampedSchema

ApprovalStatus = Literal["pending", "approved", "rejected", "expired"]


class ApprovalRead(TimestampedSchema):
    conversation_id: UUID
    requested_by_id: UUID
    decided_by_id: UUID | None
    action_type: str
    payload: dict[str, Any]
    status: ApprovalStatus
    decision_reason: str | None
    decided_at: datetime | None
    created_at: datetime
    updated_at: datetime

    @field_validator("payload", mode="before")
    @classmethod
    def hide_graph_thread_id(cls, value: dict[str, Any]) -> dict[str, Any]:
        return {key: item for key, item in value.items() if not key.startswith("__")}


class ApprovalDecisionRequest(Schema):
    decision: Literal["approved", "rejected"]
    reason: str | None = Field(default=None, max_length=2000)
