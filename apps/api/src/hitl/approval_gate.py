from uuid import UUID

from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.types import interrupt
from sqlalchemy.ext.asyncio import async_sessionmaker

from src.agents.policies.action_policy import action_policy_for
from src.agents.state import BhairavState
from src.agents.tools.registry import get_tool
from src.core.rbac import role_allows_tool
from src.db.repositories.approval_repository import (
    get_approval_status,
    get_or_create_pending_approval,
)
from src.services.notification_service import create_notification


async def approval_gate(state: BhairavState, config: RunnableConfig) -> dict[str, object]:
    action = state.get("pending_action")
    if action is None or not state.get("requires_approval", False):
        raise ValueError("Approval gate requires a verified action that needs approval.")

    tool_name = action.get("tool_name")
    if not isinstance(tool_name, str):
        raise ValueError("Pending action has no registered tool name.")
    tool = get_tool(tool_name)
    if (
        not role_allows_tool(state.get("user_role", "VIEWER"), tool.allowed_roles)
        or tool_name not in state.get("allowed_tools", [])
    ):
        raise PermissionError("The user's tenant role cannot approve or execute this tool.")
    policy = action_policy_for(tool_name, tool.risk_level)
    if not policy.requires_human_approval:
        raise ValueError("Only actions requiring human approval may enter the approval gate.")
    if state.get("risk_level") != policy.risk.value:
        raise ValueError("Pending action risk does not match its registry policy.")
    action_id = action.get("__action_id")
    if not isinstance(action_id, str) or not action_id:
        raise ValueError("Pending action has no stable action identifier.")

    configurable = config.get("configurable", {})
    session_factory = configurable.get("session_factory")
    if not isinstance(session_factory, async_sessionmaker):
        raise RuntimeError("Approval workflow requires a configured database session factory.")
    thread_id = configurable.get("thread_id")
    actor_id = configurable.get("actor_user_id")
    conversation_id = configurable.get("conversation_id")
    tenant_id = configurable.get("tenant_id")
    if not isinstance(thread_id, str) or not thread_id:
        raise RuntimeError("Approval workflow is missing its graph thread ID.")
    if not isinstance(actor_id, str) or not actor_id:
        raise RuntimeError("Approval workflow is missing its actor ID.")
    if not isinstance(conversation_id, str) or not conversation_id:
        raise RuntimeError("Approval workflow is missing its persistent identity context.")
    if not isinstance(tenant_id, str) or not tenant_id:
        raise RuntimeError("Approval workflow is missing its tenant context.")

    approval_id = await get_or_create_pending_approval(
        session_factory=session_factory,
        conversation_id=UUID(conversation_id),
        requested_by_id=UUID(actor_id),
        action_type=tool_name,
        action=action,
        graph_thread_id=thread_id,
        action_id=action_id,
        tenant_id=UUID(tenant_id),
    )
    await create_notification(
        session_factory,
        tenant_id=UUID(tenant_id),
        category="approval_pending",
        severity="high",
        title=(
            "HIGH PRIORITY VIP approval required"
            if action.get("priority") == "high"
            else "Approval required"
        ),
        message=f"{tool_name.replace('_', ' ').capitalize()} is waiting for your review.",
        details={
            "approval_id": str(approval_id),
            "action_type": tool_name,
            "priority": action.get("priority", "standard"),
        },
        actor_user_id=UUID(actor_id),
    )
    public_action = {key: value for key, value in action.items() if not key.startswith("__")}
    confirmation_message = (
        f"Confirm the exact parameters for {tool_name.replace('_', ' ')} before execution."
        if tool_name
        in {"create_new_branch", "create_branch", "add_staff", "remove_staff", "add_doctor"}
        else "A human must approve this action before execution."
    )
    decision = interrupt(
        {
            "type": "approval_required",
            "approval_id": str(approval_id),
            "action": public_action,
            "risk_level": state.get("risk_level", policy.risk.value),
            "message": confirmation_message,
        }
    )
    if not isinstance(decision, dict) or decision.get("approval_id") != str(approval_id):
        raise ValueError("Approval resume payload does not match the pending approval.")

    approved = decision.get("decision") == "approved"
    persisted_status = await get_approval_status(
        session_factory=session_factory,
        approval_id=approval_id,
        graph_thread_id=thread_id,
        action_id=action_id,
        tenant_id=UUID(tenant_id),
    )
    expected_status = "approved" if approved else "rejected"
    if persisted_status != expected_status:
        raise ValueError("Approval decision does not match the persisted approval record.")
    messages: list[AIMessage | ToolMessage] = []
    if not approved and tool_name in {
        "create_new_branch",
        "create_branch",
        "add_staff",
        "remove_staff",
        "add_doctor",
    }:
        tool_call_id = action.get("__tool_call_id")
        if not isinstance(tool_call_id, str) or not tool_call_id:
            raise RuntimeError("Rejected ERP write is missing its tool call identifier.")
        action_label = tool_name.replace("_", " ")
        messages.extend(
            [
                ToolMessage(
                    content=f"{action_label.capitalize()} was rejected. No ERP request was sent.",
                    tool_call_id=tool_call_id,
                    name=tool_name,
                    status="error",
                ),
                AIMessage(
                    content=f"{action_label.capitalize()} was rejected. No ERP request was sent."
                ),
            ]
        )
    return {
        "approval_id": str(approval_id),
        "approval_decision": "approved" if approved else "rejected",
        **({"messages": messages} if messages else {}),
        "audit_trail": [
            {
                "event": "approval_resumed",
                "approval_id": str(approval_id),
                "decision": "approved" if approved else "rejected",
            }
        ],
    }
