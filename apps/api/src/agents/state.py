from operator import add
from typing import Annotated, Literal, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages

RiskLevel = Literal["low", "medium", "moderate", "high", "critical"]


class BhairavState(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]
    remaining_steps: int
    business_id: str
    tenant_id: str
    user_id: str
    conversation_id: str
    user_role: str
    preferred_model: str | None
    agent_identity: dict[str, str]
    public_mode: bool
    allowed_agents: list[str]
    allowed_tools: list[str]
    task: str
    image_data: str
    dataset_files: list[dict[str, str]]
    whatsapp_inbound: dict[str, str]
    twilio_inbound: dict[str, str]
    plan: list[str]
    next_agent: str
    last_agent: str
    risk_level: RiskLevel
    requires_approval: bool
    pending_action: dict[str, object]
    approval_id: str
    memory_context: str
    tool_results: list[dict[str, object]]
    erp_validation_attempts: int
    erp_validation_status: str
    audit_trail: Annotated[list[dict[str, object]], add]
    approval_decision: str
    artifacts: Annotated[list[dict[str, object]], add]


def model_selection_role(state: BhairavState) -> str:
    if state.get("public_mode"):
        return "PUBLIC"
    return state.get("user_role", "VIEWER")
