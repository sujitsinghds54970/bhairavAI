from uuid import uuid4

import pytest
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command
from sqlalchemy.ext.asyncio import async_sessionmaker

from src.agents.graph import build_graph
from src.core.config import Settings


@pytest.mark.asyncio
async def test_high_risk_action_interrupts_for_approval(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    approval_id = uuid4()

    async def create_approval(**kwargs):
        return approval_id

    approval_persisted_status = "pending"

    async def approval_status(**kwargs):
        return approval_persisted_status

    monkeypatch.setattr(
        "src.hitl.approval_gate.get_or_create_pending_approval",
        create_approval,
    )
    monkeypatch.setattr("src.hitl.approval_gate.get_approval_status", approval_status)
    async def create_notification(*_args, **_kwargs):
        return uuid4()

    async def audit_tool_call(*_args, **_kwargs):
        return None

    monkeypatch.setattr("src.hitl.approval_gate.create_notification", create_notification)
    monkeypatch.setattr("src.agents.tools.registry.store_tool_audit_event", audit_tool_call)
    monkeypatch.setattr(
        "src.agents.tools.registry.get_settings",
        lambda: Settings(_env_file=None, mock_mode=True),
    )
    graph = build_graph(MemorySaver(), settings=Settings(_env_file=None, mock_mode=True))
    config = {
        "configurable": {
            "thread_id": str(uuid4()),
            "session_factory": async_sessionmaker(),
            "actor_user_id": str(uuid4()),
            "conversation_id": str(uuid4()),
            "tenant_id": str(uuid4()),
        }
    }

    interrupt_value = None
    async for update in graph.astream(
        {
            "messages": [HumanMessage(content="Send an email to customer@example.com")],
            "task": "Send an email to customer@example.com",
            "business_id": "",
            "user_role": "OWNER",
            "allowed_agents": ["digital_life_agent", "verification_agent"],
            "allowed_tools": ["gmail_send"],
        },
        config=config,
        stream_mode="updates",
    ):
        interrupts = update.get("__interrupt__", ())
        if interrupts:
            interrupt_value = interrupts[0].value
            break

    assert interrupt_value is not None
    assert interrupt_value["type"] == "approval_required"
    assert interrupt_value["approval_id"] == str(approval_id)
    assert interrupt_value["risk_level"] == "high"
    assert interrupt_value["action"]["tool_name"] == "gmail_send"

    approval_persisted_status = "approved"
    result = await graph.ainvoke(
        Command(
            resume={
                "approval_id": str(approval_id),
                "decision": "approved",
            }
        ),
        config=config,
    )
    assert result["approval_decision"] == "approved"
    assert result["tool_results"][0]["result"]["sent"] is False


@pytest.mark.asyncio
async def test_member_email_request_is_denied_without_approval_interrupt() -> None:
    graph = build_graph(MemorySaver(), settings=Settings(_env_file=None, mock_mode=True))
    updates = [
        update
        async for update in graph.astream(
            {
                "task": "Send an email to customer@example.com",
                "messages": [HumanMessage(content="Send an email to customer@example.com")],
                "business_id": "",
                "tenant_id": str(uuid4()),
                "user_role": "MEMBER",
                "allowed_agents": ["digital_life_agent", "verification_agent"],
                "allowed_tools": ["web_search"],
            },
            config={
                "configurable": {
                    "thread_id": str(uuid4()),
                }
            },
            stream_mode="updates",
        )
    ]

    assert not any("__interrupt__" in update for update in updates)
    assistant_update = next(
        update["digital_life_agent"]
        for update in updates
        if "digital_life_agent" in update
    )
    assert "Access Denied" in assistant_update["messages"][0].content
