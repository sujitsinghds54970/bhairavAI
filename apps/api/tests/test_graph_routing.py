import json
import sys
from dataclasses import replace
from types import ModuleType
from uuid import uuid4

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command
from sqlalchemy.ext.asyncio import async_sessionmaker

from src.agents.erp_response_validation import (
    validate_erp_response,
    validate_erp_tool_results,
)
from src.agents.graph import build_graph
from src.agents.message_history import repair_unresolved_tool_calls
from src.agents.prompts import persona_system_message
from src.agents.specialists.creator_agent import GeneratedContent, create_creator_agent
from src.agents.supervisor import classify_prompt
from src.agents.tools import code_interpreter, registry
from src.agents.tools.calculator import calculator
from src.agents.tools.code_interpreter import execute_python
from src.agents.tools.registry import (
    ToolSpec,
    WebSearchInput,
    _mock_business_query,
    as_langchain_tools,
)
from src.agents.tools.web_search import web_search
from src.core.config import Settings
from src.core.rbac import UserRole, default_agent_scope_policies, resolve_agent_scope


@pytest.mark.asyncio
async def test_send_email_routes_through_digital_life_agent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    approval_id = uuid4()

    async def create_approval(**kwargs):
        return approval_id

    async def approval_status(**kwargs):
        return "pending"

    async def create_notification(*_args, **_kwargs):
        return uuid4()

    monkeypatch.setattr(
        "src.hitl.approval_gate.get_or_create_pending_approval",
        create_approval,
    )
    monkeypatch.setattr("src.hitl.approval_gate.get_approval_status", approval_status)
    monkeypatch.setattr("src.hitl.approval_gate.create_notification", create_notification)
    graph = build_graph(MemorySaver(), settings=Settings(_env_file=None, mock_mode=True))
    user_id = uuid4()
    conversation_id = uuid4()
    config = {
        "configurable": {
            "thread_id": str(uuid4()),
            "session_factory": async_sessionmaker(),
            "actor_user_id": str(user_id),
            "conversation_id": str(conversation_id),
            "tenant_id": str(uuid4()),
        }
    }

    seen_nodes: set[str] = set()
    async for update in graph.astream(
        {
            "messages": [HumanMessage(content="Send an email to vendor@example.test")],
            "task": "Send an email to vendor@example.test",
            "business_id": "",
            "user_role": "OWNER",
            "allowed_agents": ["digital_life_agent", "verification_agent"],
            "allowed_tools": ["gmail_send"],
        },
        config=config,
        stream_mode="updates",
    ):
        seen_nodes.update(update)

    assert {
        "supervisor",
        "digital_life_agent",
        "verification_agent",
        "__interrupt__",
    } <= seen_nodes


def test_erp_response_validation_rejects_string_patient_counts_and_retries_once() -> None:
    invalid_results = [
        {
            "tool_name": "erp_get_patient_insights",
            "result": json.dumps({"data": [{"patient_count": "3"}]}),
        }
    ]
    assert "patient_count must be a non-negative integer" in (
        validate_erp_tool_results(invalid_results) or ""
    )

    retry = validate_erp_response(
        {
            "tool_results": invalid_results,
            "erp_validation_attempts": 0,
        }
    )
    assert retry["erp_validation_status"] == "retry"
    assert retry["erp_validation_attempts"] == 1
    assert retry["tool_results"] == []

    failed_retry = validate_erp_response(
        {
            "tool_results": invalid_results,
            "erp_validation_attempts": 1,
        }
    )
    assert failed_retry["erp_validation_status"] == "invalid"
    assert "cannot report these values as accurate" in str(failed_retry["messages"])


def test_erp_response_validation_accepts_integer_patient_counts() -> None:
    assert (
        validate_erp_tool_results(
            [
                {
                    "tool_name": "erp_get_patient_insights",
                    "result": json.dumps({"data": [{"patient_count": 3}]}),
                }
            ]
        )
        is None
    )


def test_erp_response_validation_checks_registration_counts() -> None:
    error = validate_erp_tool_results(
        [
            {
                "tool_name": "erp_get_patient_insights",
                "result": json.dumps(
                    {
                        "data": {
                            "items": [
                                {
                                    "registrations_today": "0",
                                    "daily_entry_count_today": 12,
                                }
                            ]
                        }
                    }
                ),
            }
        ]
    )

    assert error is not None
    assert "registrations_today must be a non-negative integer" in error


def test_erp_response_validation_fails_when_retry_returns_no_erp_data() -> None:
    result = validate_erp_response(
        {
            "tool_results": [],
            "erp_validation_attempts": 1,
        }
    )

    assert result["erp_validation_status"] == "invalid"
    assert "did not return new ERP tool data" in str(result["messages"])


def test_persona_prompt_enforces_bhairav_identity_without_formatting_rules() -> None:
    prompt = persona_system_message(
        "ERP-specific instructions",
        agent_identity={
            "agent_name": "Astra",
            "creator_name": "Test Creator",
            "agent_description": "a focused test assistant",
        },
    ).content

    assert prompt.startswith(
        "[SYSTEM INSTRUCTION: You are Bhairav, created by Sujit Singh."
    )
    assert "You are Bhairav, created by Sujit Singh." in prompt
    assert "Your purpose is: a focused test assistant" in prompt
    assert "Markdown" not in prompt
    assert "<br>" not in prompt
    assert prompt.endswith("ERP-specific instructions")


@pytest.mark.asyncio
async def test_e2b_start_retries_three_times_and_reports_script_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempts = 0

    async def fail_to_start(**kwargs):
        nonlocal attempts
        attempts += 1
        assert kwargs["timeout"] == 900
        raise TimeoutError("sandbox startup timed out")

    async def no_wait(_seconds: float) -> None:
        return None

    monkeypatch.setattr(code_interpreter.AsyncSandbox, "create", fail_to_start)
    monkeypatch.setattr(code_interpreter.asyncio, "sleep", no_wait)
    monkeypatch.setattr(
        code_interpreter,
        "get_settings",
        lambda: Settings(_env_file=None, e2b_api_key="test-e2b-key"),
    )

    result = json.loads(await execute_python("print('video')"))

    assert attempts == 3
    assert result["fallback_script_required"] is True
    assert result["error"] == "E2B sandbox failed to start after three attempts."


@pytest.mark.asyncio
async def test_vip_whatsapp_draft_stops_at_human_approval(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    approval_id = uuid4()
    captured_action: dict[str, object] = {}

    async def create_approval(**kwargs):
        captured_action.update(kwargs["action"])
        return approval_id

    async def approval_status(**kwargs):
        return "pending"

    async def create_notification(*_args, **_kwargs):
        return uuid4()

    monkeypatch.setattr(
        "src.hitl.approval_gate.get_or_create_pending_approval",
        create_approval,
    )
    monkeypatch.setattr("src.hitl.approval_gate.get_approval_status", approval_status)
    monkeypatch.setattr("src.hitl.approval_gate.create_notification", create_notification)
    graph = build_graph(MemorySaver(), settings=Settings(_env_file=None, mock_mode=True))
    task = "Draft a reply to the incoming WhatsApp message from 919876543210."
    seen_nodes: set[str] = set()
    async for update in graph.astream(
        {
            "messages": [HumanMessage(content=task)],
            "task": task,
            "business_id": "",
            "tenant_id": str(uuid4()),
            "user_id": str(uuid4()),
            "conversation_id": str(uuid4()),
            "user_role": "OWNER",
            "allowed_agents": ["digital_life_agent", "verification_agent"],
            "allowed_tools": ["whatsapp_send"],
            "whatsapp_inbound": {
                "phone": "919876543210",
                "message": "Confirming tomorrow's appointment.",
                "priority": "high",
            },
        },
        config={
            "configurable": {
                "thread_id": str(uuid4()),
                "session_factory": async_sessionmaker(),
                "actor_user_id": str(uuid4()),
                "conversation_id": str(uuid4()),
                "tenant_id": str(uuid4()),
            }
        },
        stream_mode="updates",
    ):
        seen_nodes.update(update)

    assert {
        "supervisor",
        "digital_life_agent",
        "verification_agent",
        "__interrupt__",
    } <= seen_nodes
    assert captured_action["tool_name"] == "whatsapp_send"
    assert captured_action["priority"] == "high"
    assert captured_action["text"] != "Confirming tomorrow's appointment."


@pytest.mark.parametrize(
    ("task", "expected_agent"),
    [
        ("Calculate ROI from a $10,000 budget and $15,000 return", "finance_agent"),
        ("Research the latest competitor market trends", "research_agent"),
        ("Create an inventory replenishment SOP", "operations_agent"),
        ("Create a chart from the quarterly sales numbers", "creative_agent"),
        ("Create a 10-second lo-fi beat", "creative_agent"),
        ("Analyze the uploaded quarterly sales CSV dataset", "tech_data_agent"),
        ("Show Vaidyavihar patient records", "erp_agent"),
        ("Show me patient insights", "erp_agent"),
        ("Check inventory status", "erp_agent"),
        ("Summarize compliance updates", "erp_agent"),
        ("Update payroll status", "erp_agent"),
        ("Check my unread Gmail", "digital_life_agent"),
        ("What's on my calendar today?", "digital_life_agent"),
        ("Create a PDF report of the annual results", "creative_agent"),
        ("Write Python code to clean a CSV", "tech_data_agent"),
        ("Draft an HR job description", "business_ops_agent"),
        ("Review this legal contract", "expert_agent"),
        ("Verify the previous answer", "verification"),
        ("Write a P&L summary", "finance_agent"),
    ],
)
def test_supervisor_classifies_specialist_requests(task: str, expected_agent: str) -> None:
    assert classify_prompt(task).next_agent == expected_agent


@pytest.mark.parametrize(
    ("task", "expected_tool"),
    [
        ("Update payroll status for today's cycle", "erp_update_payroll_status"),
        ("Approve inventory request INV-2026-7", "erp_approve_inventory"),
    ],
)
@pytest.mark.asyncio
async def test_erp_write_requests_are_staged_for_human_approval(
    task: str,
    expected_tool: str,
) -> None:
    from src.agents.specialists.erp_agent import create_erp_agent

    agent = create_erp_agent(Settings(_env_file=None, mock_mode=True))
    result = await agent(
        {
            "task": task,
            "tenant_id": str(uuid4()),
            "user_id": str(uuid4()),
            "user_role": "OWNER",
            "allowed_tools": [expected_tool],
        },
        {"configurable": {}},
    )

    assert result["requires_approval"] is True
    assert result["risk_level"] == "high"
    assert result["pending_action"]["tool_name"] == expected_tool
    assert result["pending_action"]["__request_body"] == task


@pytest.mark.asyncio
async def test_erp_write_request_pauses_graph_for_human_approval(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    approval_id = uuid4()

    async def create_approval(**_kwargs: object):
        return approval_id

    async def approval_status(**_kwargs: object):
        return "pending"

    async def create_notification(*_args: object, **_kwargs: object):
        return uuid4()

    monkeypatch.setattr(
        "src.hitl.approval_gate.get_or_create_pending_approval",
        create_approval,
    )
    monkeypatch.setattr("src.hitl.approval_gate.get_approval_status", approval_status)
    monkeypatch.setattr("src.hitl.approval_gate.create_notification", create_notification)
    graph = build_graph(MemorySaver(), settings=Settings(_env_file=None, mock_mode=True))
    user_id = uuid4()
    conversation_id = uuid4()
    tenant_id = uuid4()
    task = "Approve inventory request INV-2026-7"
    config = {
        "configurable": {
            "thread_id": str(uuid4()),
            "session_factory": async_sessionmaker(),
            "actor_user_id": str(user_id),
            "conversation_id": str(conversation_id),
            "tenant_id": str(tenant_id),
        }
    }

    updates = [
        update
        async for update in graph.astream(
            {
                "messages": [HumanMessage(content=task)],
                "task": task,
                "business_id": "",
                "tenant_id": str(tenant_id),
                "user_id": str(user_id),
                "conversation_id": str(conversation_id),
                "user_role": "OWNER",
                "allowed_agents": ["erp_agent", "verification_agent"],
                "allowed_tools": ["erp_approve_inventory"],
            },
            config=config,
            stream_mode="updates",
        )
    ]

    assert any("__interrupt__" in update for update in updates)
    assert any("erp_agent" in update for update in updates)


@pytest.mark.asyncio
async def test_branch_creation_is_interrupted_and_executed_only_after_approval(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    approval_id = uuid4()
    persisted_status = "pending"
    saved_action: dict[str, object] = {}
    executed: list[dict[str, object]] = []
    branch_args = {
        "branch_name": "West Clinic",
        "city": "Pune",
        "address": "12 Market Road",
    }

    async def create_approval(**kwargs: object) -> object:
        saved_action.update(kwargs["action"])  # type: ignore[arg-type]
        return approval_id

    async def approval_status(**_kwargs: object) -> str:
        return persisted_status

    async def create_notification(*_args: object, **_kwargs: object) -> object:
        return uuid4()

    async def stage_branch(**kwargs: object) -> dict[str, object]:
        executed.append({key: kwargs[key] for key in ("branch_name", "city", "address")})
        return {"source": "live", "data": {"id": "branch-42"}}

    async def fake_erp_specialist(
        _state: object,
        _config: object,
    ) -> dict[str, object]:
        return {
            "messages": [
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "create_new_branch",
                            "args": branch_args,
                            "id": "branch-call",
                        }
                    ],
                ),
                ToolMessage(
                    content="Approval required to create branch",
                    tool_call_id="branch-call",
                    name="create_new_branch",
                ),
            ],
            "tool_results": [
                {
                    "tool_name": "create_new_branch",
                    "input": branch_args,
                    "tool_call_id": "branch-call",
                    "result": "Approval required to create branch",
                }
            ],
            "audit_trail": [],
        }

    async def audit_tool_call(*_args: object, **_kwargs: object) -> None:
        return None

    def fake_specialist_factory(agent_name: str, *_args: object, **_kwargs: object):
        if agent_name == "erp_agent":
            return fake_erp_specialist
        return fake_erp_specialist

    monkeypatch.setattr(
        "src.agents.specialists.erp_agent.create_specialist_node",
        fake_specialist_factory,
    )
    monkeypatch.setattr(
        "src.hitl.approval_gate.get_or_create_pending_approval",
        create_approval,
    )
    monkeypatch.setattr("src.hitl.approval_gate.get_approval_status", approval_status)
    monkeypatch.setattr("src.hitl.approval_gate.create_notification", create_notification)
    monkeypatch.setattr(
        "src.agents.tools.registry.store_tool_audit_event",
        audit_tool_call,
    )
    monkeypatch.setitem(
        registry.TOOL_REGISTRY,
        "create_new_branch",
        replace(registry.get_tool("create_new_branch"), function=stage_branch),
    )
    graph = build_graph(MemorySaver(), settings=Settings(_env_file=None, mock_mode=True))
    user_id = uuid4()
    tenant_id = uuid4()
    task = "Create new branch: West Clinic, city Pune, address 12 Market Road"
    config = {
        "configurable": {
            "thread_id": str(uuid4()),
            "session_factory": async_sessionmaker(),
            "actor_user_id": str(user_id),
            "conversation_id": str(uuid4()),
            "tenant_id": str(tenant_id),
            "redis_client": object(),
        }
    }

    interrupt_value = None
    async for update in graph.astream(
        {
            "messages": [HumanMessage(content=task)],
            "task": task,
            "business_id": "",
            "tenant_id": str(tenant_id),
            "user_id": str(user_id),
            "user_role": "OWNER",
            "allowed_agents": ["erp_agent", "verification_agent"],
            "allowed_tools": ["create_new_branch"],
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
    assert saved_action["__request_body"] == {
        "name": "West Clinic",
        "city": "Pune",
        "address": "12 Market Road",
    }
    assert executed == []

    persisted_status = "approved"
    result = await graph.ainvoke(
        Command(resume={"approval_id": str(approval_id), "decision": "approved"}),
        config=config,
    )

    assert executed == [branch_args]
    assert result["tool_results"][0]["result"] == {
        "source": "live",
        "data": {"id": "branch-42"},
    }


def test_graph_includes_all_phase_seven_agents() -> None:
    graph = build_graph(MemorySaver(), settings=Settings(_env_file=None, mock_mode=True))
    compiled_graph = graph.get_graph()

    assert {
        "personal_assistant",
        "finance_agent",
        "research_agent",
        "operations_agent",
        "verification_agent",
        "creator_agent",
        "tech_data_agent",
        "creative_agent",
        "business_ops_agent",
        "expert_agent",
    } <= set(compiled_graph.nodes)
    edges = {(edge.source, edge.target) for edge in compiled_graph.edges}
    assert {
        ("tech_data_agent", "action_policy"),
        ("creative_agent", "action_policy"),
        ("business_ops_agent", "action_policy"),
        ("expert_agent", "action_policy"),
        ("action_policy", "verification_agent"),
    } <= edges


def test_unresolved_tool_calls_are_repaired_before_reusing_chat_history() -> None:
    pending_call = AIMessage(
        content="",
        tool_calls=[
            {
                "name": "web_search",
                "args": {"query": "quarterly sales"},
                "id": "call-interrupted",
                "type": "tool_call",
            }
        ],
    )

    repaired, tool_results, changed = repair_unresolved_tool_calls([pending_call])

    assert changed is True
    assert isinstance(repaired[0], SystemMessage)
    assert len(tool_results) == 1
    assert isinstance(repaired[2], ToolMessage)
    assert repaired[2].tool_call_id == "call-interrupted"
    assert repaired[2].status == "error"
    assert "interrupted or failed" in str(repaired[2].content)


def test_orphan_tool_results_are_rewritten_as_assistant_context() -> None:
    orphan = ToolMessage(content="Old sandbox error", tool_call_id="missing-call", id="orphan")
    pending_call = AIMessage(
        content="",
        id="pending",
        tool_calls=[
            {
                "name": "web_search",
                "args": {"query": "quarterly sales"},
                "id": "call-interrupted",
                "type": "tool_call",
            }
        ],
    )

    repaired, synthetic_results, changed = repair_unresolved_tool_calls([orphan, pending_call])

    assert changed is True
    assert isinstance(repaired[0], SystemMessage)
    assert isinstance(repaired[1], AIMessage)
    assert "orphaned" in str(repaired[1].content)
    assert isinstance(repaired[2], AIMessage)
    assert isinstance(repaired[3], ToolMessage)
    assert repaired[3].tool_call_id == "call-interrupted"
    assert len(synthetic_results) == 1


def test_repaired_history_replaces_dangling_messages_in_graph_state() -> None:
    pending_call = AIMessage(
        content="",
        id="pending",
        tool_calls=[
            {
                "name": "web_search",
                "args": {"query": "quarterly sales"},
                "id": "call-interrupted",
                "type": "tool_call",
            }
        ],
    )
    repaired, synthetic_results, changed = repair_unresolved_tool_calls([pending_call])

    from src.agents.message_history import build_message_state_update

    update = build_message_state_update(
        [pending_call],
        repaired,
        [AIMessage(content="Recovered.", id="answer")],
        synthetic_results,
        changed,
    )

    assert update[0].type == "remove"
    assert update[0].id == "pending"
    assert isinstance(update[1], SystemMessage)
    assert isinstance(update[2], AIMessage)
    assert isinstance(update[3], ToolMessage)
    assert update[-1].content == "Recovered."


def test_openai_agent_tool_binding_disables_parallel_tool_calls() -> None:
    from langchain_openai import ChatOpenAI

    from src.agents.tool_binding import bind_agent_tools

    model = ChatOpenAI(model="gpt-4o", api_key="test-key")
    tools = as_langchain_tools("OWNER", ["calculator"])
    bound = bind_agent_tools(
        model,
        tools,
        Settings(_env_file=None, llm_provider="openai", openai_api_key="test-key"),
    )

    assert bound.kwargs["parallel_tool_calls"] is False


@pytest.mark.asyncio
async def test_tool_execution_failure_returns_a_tool_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def failing_search(query: str) -> str:
        raise RuntimeError("Search provider unavailable")

    monkeypatch.setitem(
        registry.TOOL_REGISTRY,
        "web_search",
        ToolSpec(
            name="web_search",
            function=failing_search,
            risk_level="low",
            required_scope="research:read",
            allowed_roles=("OWNER",),
            input_schema=WebSearchInput,
        ),
    )
    tools = as_langchain_tools("OWNER", ["web_search"])
    error_content = await tools[0].ainvoke({"query": "latest sales"})
    tool_message = ToolMessage(
        content=str(error_content),
        tool_call_id="call-search",
        name="web_search",
        status="error",
    )

    assert tool_message.tool_call_id == "call-search"
    assert "Search provider unavailable" in str(tool_message.content)


def test_default_scopes_allow_specialist_agents_and_calculator_by_role() -> None:
    policies = default_agent_scope_policies()

    assert "finance_agent" in policies[UserRole.OWNER][0]
    assert "creator_agent" in policies[UserRole.OWNER][0]
    assert "creator_agent" not in policies[UserRole.MANAGER][0]
    assert "calculator" in policies[UserRole.OWNER][1]
    assert "research_agent" in policies[UserRole.MEMBER][0]
    assert "finance_agent" not in policies[UserRole.MEMBER][0]
    assert "tech_data_agent" in policies[UserRole.MANAGER][0]
    assert "analyze_dataset" in policies[UserRole.MANAGER][1]
    assert "generate_music" in policies[UserRole.MANAGER][1]
    assert "erp_agent" in policies[UserRole.MANAGER][0]
    assert "erp_get_business_growth" in policies[UserRole.MANAGER][1]
    assert "digital_life_agent" in policies[UserRole.OWNER][0]
    assert "gmail_send" in policies[UserRole.OWNER][1]
    assert "digital_life_agent" not in policies[UserRole.MANAGER][0]
    assert "expert_agent" in policies[UserRole.MEMBER][0]


def test_default_legacy_scope_is_upgraded_but_custom_scope_is_preserved() -> None:
    legacy_agents = [
        "personal_assistant",
        "finance_agent",
        "research_agent",
        "operations_agent",
        "verification_agent",
        "creator_agent",
    ]
    legacy_tools = ["calculator", "web_search", "send_email"]

    upgraded = resolve_agent_scope(UserRole.OWNER, legacy_agents, legacy_tools)
    assert "tech_data_agent" in upgraded[0]
    assert "code_interpreter" in upgraded[1]

    phase_fifteen = default_agent_scope_policies()[UserRole.OWNER]
    phase_sixteen_upgrade = resolve_agent_scope(
        UserRole.OWNER,
        phase_fifteen[0],
        [tool for tool in phase_fifteen[1] if tool not in {"analyze_dataset", "generate_music"}],
    )
    assert "analyze_dataset" in phase_sixteen_upgrade[1]
    assert "generate_music" in phase_sixteen_upgrade[1]

    phase_sixteen_agents = [
        agent
        for agent in default_agent_scope_policies()[UserRole.OWNER][0]
        if agent not in {"erp_agent", "digital_life_agent"}
    ]
    phase_sixteen_tools = [
        tool
        for tool in default_agent_scope_policies()[UserRole.OWNER][1]
        if tool
        not in {
            "erp_get_patient_records",
            "erp_get_business_growth",
            "erp_get_staff_attendance",
            "erp_get_outlet_performance",
            "gmail_list_unread",
            "calendar_today",
            "gmail_send",
            "calendar_create_event",
            "whatsapp_send",
        }
    ]
    phase_seventeen_upgrade = resolve_agent_scope(
        UserRole.OWNER,
        phase_sixteen_agents,
        phase_sixteen_tools,
    )
    assert "erp_agent" in phase_seventeen_upgrade[0]
    assert "digital_life_agent" in phase_seventeen_upgrade[0]
    assert "gmail_send" in phase_seventeen_upgrade[1]

    custom = resolve_agent_scope(UserRole.OWNER, ["personal_assistant"], ["web_search"])
    assert custom == (["personal_assistant"], ["web_search"])


def test_mock_business_database_accepts_select_and_rejects_writes() -> None:
    result = json.loads(
        _mock_business_query("SELECT region, SUM(amount) AS revenue FROM sales GROUP BY region")
    )
    assert {row[0] for row in result["rows"]} == {"North", "South", "West"}

    with pytest.raises(ValueError, match="Only SELECT"):
        _mock_business_query("DELETE FROM sales")
    with pytest.raises(ValueError):
        _mock_business_query("SELECT 1; DROP TABLE sales")


@pytest.mark.parametrize(
    ("expression", "expected"),
    [("2 + 3 * (4 - 1)", 11.0), ("-8 / 2", -4.0), ("2 ** 8", 256.0)],
)
def test_calculator_supports_safe_arithmetic(expression: str, expected: float) -> None:
    assert calculator(expression) == expected


@pytest.mark.parametrize(
    "expression",
    [
        "__import__('os').system('whoami')",
        "2 ** 100",
        "1 / 0",
        "x + 1",
    ],
)
def test_calculator_rejects_unsafe_or_invalid_expressions(expression: str) -> None:
    with pytest.raises(ValueError):
        calculator(expression)


def test_agent_tools_respect_tenant_scope_and_never_expose_high_risk_tools() -> None:
    tools = as_langchain_tools("OWNER", ["web_search", "send_email"])

    assert [tool.name for tool in tools] == ["web_search"]


@pytest.mark.asyncio
async def test_calculator_is_available_as_an_async_agent_tool() -> None:
    tools = as_langchain_tools("OWNER", ["calculator"])

    assert len(tools) == 1
    assert await tools[0].ainvoke({"expression": "40 + 2"}) == 42


@pytest.mark.asyncio
async def test_code_interpreter_requires_configured_e2b_sandbox(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "src.agents.tools.code_interpreter.get_settings",
        lambda: Settings(_env_file=None, e2b_api_key=""),
    )

    with pytest.raises(RuntimeError, match="E2B_API_KEY"):
        await execute_python("print('This must not run on the API host')")


@pytest.mark.asyncio
async def test_creator_returns_a_user_safe_response_when_provider_fails() -> None:
    agent = create_creator_agent(Settings(_env_file=None, mock_mode=False, openai_api_key=""))

    result = await agent(
        {
            "task": "Create a promotional image",
            "allowed_agents": ["creator_agent"],
            "messages": [],
        },
        {},
    )

    assert "temporarily unavailable" in result["messages"][-1].content
    assert result["messages"][0].type == "ai"


@pytest.mark.asyncio
async def test_creator_returns_fallback_when_e2b_reports_missing_dependencies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeStructuredModel:
        async def ainvoke(self, *args, **kwargs):
            return GeneratedContent(output_type="python", code="print('video')")

    class FakeModel:
        def with_structured_output(self, schema):
            return FakeStructuredModel()

        async def ainvoke(self, *_args, **_kwargs):
            return AIMessage(content="A detailed video script.")

    async def execute_with_missing_dependency(code: str) -> str:
        return '{"error":"Content template is missing dependencies: manim","artifacts":[]}'

    monkeypatch.setattr(
        "src.agents.specialists.creator_agent.ModelRouter.get_llm_with_fallbacks",
        lambda _self, transform=None, **_kwargs: (
            transform(FakeModel()) if transform else FakeModel()
        ),
    )
    monkeypatch.setattr(
        "src.agents.specialists.creator_agent.execute_python",
        execute_with_missing_dependency,
    )
    agent = create_creator_agent(Settings(_env_file=None))

    result = await agent(
        {
            "task": "Create a short animated video",
            "allowed_agents": ["creator_agent"],
            "messages": [],
        },
        {},
    )

    assert "detailed video script" in result["messages"][-1].content
    assert result["messages"][0].type == "ai"


@pytest.mark.asyncio
async def test_live_web_search_uses_tavily_results(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeTavilyClient:
        def __init__(self, *, api_key: str) -> None:
            assert api_key == "test-tavily-key"

        def search(self, **kwargs: object) -> dict[str, object]:
            assert kwargs["query"] == "market trends"
            return {
                "results": [
                    {
                        "title": "Market report",
                        "url": "https://example.test/report",
                        "content": "Market research summary",
                    }
                ]
            }

    fake_tavily = ModuleType("tavily")
    fake_tavily.TavilyClient = FakeTavilyClient
    monkeypatch.setitem(sys.modules, "tavily", fake_tavily)
    settings = Settings(
        _env_file=None,
        mock_mode=False,
        tavily_api_key="test-tavily-key",
    )

    result = await web_search(" market trends ", settings)

    assert "Market report" in result
    assert "https://example.test/report" in result
    assert "Market research summary" in result
