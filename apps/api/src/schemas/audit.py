from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import Field

from src.schemas.common import Schema


class ExecutionTraceRead(Schema):
    id: UUID
    conversation_id: UUID | None
    requested_by_id: UUID
    status: str
    started_at: datetime
    completed_at: datetime | None
    llm_calls: list[dict[str, Any]] = Field(default_factory=list)
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    reasoning_steps: list[dict[str, Any]] = Field(default_factory=list)
    final_outcome: str | None
    error_message: str | None
    created_at: datetime
