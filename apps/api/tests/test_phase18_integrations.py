from uuid import uuid4

import pytest
from fastapi import Request
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import MemorySaver
from sqlalchemy.ext.asyncio import async_sessionmaker

from src.agents.graph import build_graph
from src.agents.policies.action_policy import (
    ActionDisposition,
    ActionRisk,
    action_policy_for,
)
from src.agents.specialists.digital_life_agent import (
    _finance_sync_tool_factory,
    create_digital_life_agent,
)
from src.agents.supervisor import classify_prompt
from src.agents.tools.finance_tools import parse_bank_email
from src.agents.tools.registry import TOOL_REGISTRY, as_langchain_tools
from src.agents.tools.twilio_tools import initiate_call, send_sms
from src.api.v1.routes.webhooks import _is_valid_twilio_request
from src.core.config import Settings
from src.services import finance_monitor


def test_phase18_policy_assigns_expected_risk_and_disposition() -> None:
    post_policy = action_policy_for("create_linkedin_post", "medium")
    sms_policy = action_policy_for("send_sms", "high")
    bank_policy = action_policy_for("sync_bank_transactions", "low")

    assert (post_policy.risk, post_policy.disposition) == (
        ActionRisk.MEDIUM,
        ActionDisposition.CREATE_DRAFT,
    )
    assert sms_policy.disposition is ActionDisposition.REQUIRE_HUMAN_APPROVAL
    assert bank_policy.disposition is ActionDisposition.AUTO_EXECUTE
    for name, tool in TOOL_REGISTRY.items():
        action_policy_for(name, tool.risk_level)


def test_autonomous_tools_exclude_medium_and_high_risk_actions() -> None:
    tool_names = {
        tool.name
        for tool in as_langchain_tools(
            "OWNER",
            [
                "draft_email",
                "draft_whatsapp_reply",
                "create_linkedin_post",
                "send_sms",
                "get_linkedin_feed",
                "sync_bank_transactions",
            ],
        )
    }

    assert tool_names == {"get_linkedin_feed", "sync_bank_transactions"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("task", "allowed_tool", "expected_tool"),
    [
        (
            "Draft an email to customer@example.com about the launch",
            "draft_email",
            "draft_email",
        ),
        (
            "Draft a WhatsApp reply to +919876543210 text: Thanks for reaching out.",
            "draft_whatsapp_reply",
            "draft_whatsapp_reply",
        ),
    ],
)
async def test_digital_life_creates_medium_risk_draft_action(
    task: str,
    allowed_tool: str,
    expected_tool: str,
) -> None:
    agent = create_digital_life_agent(Settings(_env_file=None, mock_mode=True))
    result = await agent(
        {
            "task": task,
            "user_role": "OWNER",
            "allowed_tools": [allowed_tool],
        },
        {"configurable": {}},
    )

    action = result["pending_action"]
    assert result["requires_approval"] is True
    assert result["risk_level"] == "medium"
    assert action["tool_name"] == expected_tool
    assert action["__request_body"] == task
    assert action.get("body") or action.get("text")


def test_bank_email_parser_extracts_amount_vendor_and_direction() -> None:
    result = parse_bank_email(
        "Your account was debited INR 1,23,456.50 at ACME Store. Thank you."
    )

    assert result == {
        "amount": 123456.5,
        "currency": "INR",
        "vendor": "ACME Store",
        "type": "debit",
        "parsed": True,
    }


@pytest.mark.asyncio
async def test_plaid_sync_never_uses_access_token_in_mock_mode() -> None:
    from src.agents.tools.finance_tools import sync_bank_transactions

    result = await sync_bank_transactions(
        settings=Settings(
            _env_file=None,
            mock_mode=True,
            plaid_client_id="client",
            plaid_secret="secret",
            plaid_access_token="tokenized-test-token",
        )
    )

    assert result["source"] == "mock"
    assert result["added"] == []


def test_bank_sync_tool_is_scoped_to_the_configured_owner_and_tenant() -> None:
    tenant_id = str(uuid4())
    user_id = str(uuid4())
    settings = Settings(
        _env_file=None,
        finance_tenant_id=tenant_id,
        finance_user_id=user_id,
    )
    matching = _finance_sync_tool_factory(
        {
            "tenant_id": tenant_id,
            "user_id": user_id,
            "user_role": "OWNER",
            "allowed_tools": ["sync_bank_transactions"],
        },
        {"configurable": {}},
        settings,
    )
    different_tenant = _finance_sync_tool_factory(
        {
            "tenant_id": str(uuid4()),
            "user_id": user_id,
            "user_role": "OWNER",
            "allowed_tools": ["sync_bank_transactions"],
        },
        {"configurable": {}},
        settings,
    )

    assert [tool.name for tool in matching] == ["sync_bank_transactions"]
    assert different_tenant == []


@pytest.mark.asyncio
async def test_twilio_tools_never_send_in_mock_mode() -> None:
    settings = Settings(_env_file=None, mock_mode=True)

    sms_result = await send_sms("+919876543210", "Hello", settings)
    call_result = await initiate_call("+919876543210", "Hello there", settings)

    assert sms_result["source"] == "mock"
    assert sms_result["sent"] is False
    assert call_result["source"] == "mock"
    assert call_result["initiated"] is False


def test_twilio_webhook_accepts_only_local_unsigned_mock_requests() -> None:
    request = Request(
        {
            "type": "http",
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/api/v1/webhooks/twilio",
            "raw_path": b"/api/v1/webhooks/twilio",
            "query_string": b"",
            "headers": [],
            "server": ("testserver", 8000),
            "client": ("testclient", 50000),
        }
    )

    assert _is_valid_twilio_request(
        request,
        Settings(_env_file=None, mock_mode=True),
        {},
    )
    assert not _is_valid_twilio_request(
        request,
        Settings(_env_file=None, mock_mode=False),
        {},
    )


def test_supervisor_routes_linkedin_and_bank_requests_to_digital_life() -> None:
    assert classify_prompt("Post on LinkedIn about the new product").next_agent == (
        "digital_life_agent"
    )
    assert classify_prompt("Check bank transactions").next_agent == "digital_life_agent"


@pytest.mark.asyncio
async def test_linkedin_post_creates_medium_risk_approval_interrupt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    approval_id = uuid4()
    created_approvals: list[dict[str, object]] = []
    notifications: list[dict[str, object]] = []

    async def create_approval(**kwargs: object) -> object:
        created_approvals.append(kwargs)
        return approval_id

    async def approval_status(**_kwargs: object) -> str:
        return "pending"

    async def create_notification(*_args: object, **kwargs: object) -> object:
        notifications.append(kwargs)
        return uuid4()

    async def audit_tool_call(*_args: object, **_kwargs: object) -> None:
        return None

    monkeypatch.setattr(
        "src.hitl.approval_gate.get_or_create_pending_approval",
        create_approval,
    )
    monkeypatch.setattr("src.hitl.approval_gate.get_approval_status", approval_status)
    monkeypatch.setattr("src.hitl.approval_gate.create_notification", create_notification)
    monkeypatch.setattr("src.agents.tools.registry.store_tool_audit_event", audit_tool_call)

    graph = build_graph(MemorySaver(), settings=Settings(_env_file=None, mock_mode=True))
    thread_id = str(uuid4())
    updates = [
        update
        async for update in graph.astream(
            {
                "messages": [
                    HumanMessage(content="Post on LinkedIn: text: Announcing our launch.")
                ],
                "task": "Post on LinkedIn: text: Announcing our launch.",
                "business_id": "",
                "tenant_id": str(uuid4()),
                "user_role": "OWNER",
                "allowed_agents": ["digital_life_agent", "verification_agent"],
                "allowed_tools": ["create_linkedin_post"],
            },
            config={
                "configurable": {
                    "thread_id": thread_id,
                    "session_factory": async_sessionmaker(),
                    "actor_user_id": str(uuid4()),
                    "conversation_id": str(uuid4()),
                    "tenant_id": str(uuid4()),
                }
            },
            stream_mode="updates",
        )
    ]

    interrupt = next(
        item
        for update in updates
        for item in update.get("__interrupt__", [])
    )
    assert interrupt.value["type"] == "approval_required"
    assert interrupt.value["risk_level"] == "medium"
    assert interrupt.value["action"]["tool_name"] == "create_linkedin_post"
    assert created_approvals[0]["action_type"] == "create_linkedin_post"
    assert created_approvals[0]["action"]["risk_level"] == "medium"
    assert notifications[0]["category"] == "approval_pending"


@pytest.mark.asyncio
async def test_finance_monitor_notifies_only_for_large_inr_transactions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant_id = uuid4()
    user_id = uuid4()
    notifications: list[dict[str, object]] = []

    class FakeAccess:
        role = "OWNER"

    class FakeSession:
        async def __aenter__(self) -> "FakeSession":
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

        async def scalar(self, _statement: object) -> FakeAccess:
            return FakeAccess()

    class FakeSessionFactory:
        def __call__(self) -> FakeSession:
            return FakeSession()

    class FakeRedis:
        values: dict[str, str] = {}

        async def set(
            self,
            key: str,
            value: str,
            *,
            nx: bool = False,
            ex: int | None = None,
        ) -> bool:
            if nx and key in self.values:
                return False
            self.values[key] = value
            return True

        async def get(self, key: str) -> str | None:
            return self.values.get(key)

        async def delete(self, key: str) -> None:
            self.values.pop(key, None)

    async def sync_transactions(*_args: object) -> dict[str, object]:
        return {
            "added": [
                {
                    "transaction_id": "large",
                    "amount": 125_000,
                    "iso_currency_code": "INR",
                    "name": "Large purchase",
                },
                {
                    "transaction_id": "small",
                    "amount": 50_000,
                    "iso_currency_code": "INR",
                    "name": "Small purchase",
                },
            ],
            "next_cursor": "cursor-1",
            "has_more": False,
        }

    async def bank_alerts(*_args: object) -> dict[str, object]:
        return {"emails": []}

    async def create_notification(*_args: object, **kwargs: object) -> None:
        notifications.append(kwargs)

    monkeypatch.setattr(finance_monitor, "sync_bank_transactions", sync_transactions)
    monkeypatch.setattr(finance_monitor, "get_bank_alert_emails", bank_alerts)
    monkeypatch.setattr(finance_monitor, "create_notification", create_notification)

    result = await finance_monitor.run_finance_monitor_cycle(
        FakeSessionFactory(),  # type: ignore[arg-type]
        FakeRedis(),  # type: ignore[arg-type]
        Settings(
            _env_file=None,
            mock_mode=False,
            plaid_env="sandbox",
            plaid_access_token="tokenized-test-token",
            finance_tenant_id=str(tenant_id),
            finance_user_id=str(user_id),
        ),
    )

    assert result["alerts_created"] == 1
    assert notifications[0]["category"] == "finance_large_transaction"
    details = notifications[0]["details"]
    assert isinstance(details, dict)
    assert details["amount"] == 125_000
