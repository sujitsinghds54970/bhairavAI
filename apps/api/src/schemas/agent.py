from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from src.schemas.common import TimestampedSchema

AgentRunStatus = Literal["pending", "running", "completed", "failed", "cancelled"]


class AgentRunRead(TimestampedSchema):
    conversation_id: UUID
    requested_by_id: UUID
    status: AgentRunStatus
    graph_thread_id: str
    input_data: dict[str, Any]
    output_data: dict[str, Any] | None
    started_at: datetime | None
    completed_at: datetime | None
    error_message: str | None
    created_at: datetime
    updated_at: datetime
