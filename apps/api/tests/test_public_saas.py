import hashlib
import hmac
import time
from uuid import uuid4

import pytest
from starlette.requests import Request

from src.agents.tools import image_generator
from src.agents.tools.registry import as_langchain_tools
from src.api.dependencies import require_private_tenant_user
from src.core.config import Settings
from src.core.exceptions import AuthorizationError
from src.core.rbac import PUBLIC_AGENT_ALLOWLIST, PUBLIC_TOOL_ALLOWLIST, UserRole
from src.services.public_limits import (
    PublicQuotaExceeded,
    enforce_public_chat_limit,
)
from src.services.rbac_service import (
    build_default_agent_scopes,
    invite_tenant_user,
    update_tenant_user_role,
)
from src.services.stripe_service import verify_stripe_signature


class FakeRedis:
    def __init__(self) -> None:
        self.values: dict[str, int | str] = {}
        self.expiries: dict[str, int] = {}

    async def incr(self, key: str) -> int:
        value = int(self.values.get(key, 0)) + 1
        self.values[key] = value
        return value

    async def expire(self, key: str, seconds: int) -> bool:
        self.expiries[key] = seconds
        return True

    async def set(
        self,
        key: str,
        value: str,
        *,
        ex: int,
        nx: bool,
    ) -> bool:
        if nx and key in self.values:
            return False
        self.values[key] = value
        self.expiries[key] = ex
        return True


def test_public_role_is_restricted_to_public_agent_and_tool_scopes() -> None:
    assert UserRole.PUBLIC.value == "PUBLIC"
    assert set(PUBLIC_AGENT_ALLOWLIST) == {
        "personal_assistant",
        "research_agent",
        "tech_data_agent",
        "creative_agent",
    }
    assert set(PUBLIC_TOOL_ALLOWLIST) == {
        "web_search",
        "image_generator",
        "code_interpreter",
        "doc_converter",
    }
    tools = as_langchain_tools(
        UserRole.PUBLIC.value,
        list(PUBLIC_TOOL_ALLOWLIST),
        Settings(_env_file=None, mock_mode=True),
    )
    assert {tool.name for tool in tools} == set(PUBLIC_TOOL_ALLOWLIST)
    assert all(
        scope.role is not UserRole.PUBLIC
        for scope in build_default_agent_scopes(uuid4())
    )


@pytest.mark.asyncio
async def test_public_role_cannot_be_assigned_to_private_tenant_members() -> None:
    async def unused_session_factory() -> None:
        raise AssertionError("A forbidden role must be rejected before database access.")

    with pytest.raises(AuthorizationError, match="PUBLIC"):
        await invite_tenant_user(
            unused_session_factory,  # type: ignore[arg-type]
            email="public@example.test",
            role=UserRole.PUBLIC,
            tenant_id=uuid4(),
        )
    with pytest.raises(AuthorizationError, match="role cannot be assigned"):
        await update_tenant_user_role(
            unused_session_factory,  # type: ignore[arg-type]
            actor_user_id=uuid4(),
            user_id=uuid4(),
            tenant_id=uuid4(),
            role=UserRole.PUBLIC,
        )


@pytest.mark.asyncio
async def test_public_agent_scope_cannot_access_memory_or_erp_routes() -> None:
    request = Request(
        {
            "type": "http",
            "headers": [],
            "state": {
                "allowed_agents": list(PUBLIC_AGENT_ALLOWLIST),
                "allowed_tools": list(PUBLIC_TOOL_ALLOWLIST),
            },
        }
    )

    with pytest.raises(AuthorizationError, match="cannot access private tenant data"):
        await require_private_tenant_user(request, user_id=uuid4())


@pytest.mark.asyncio
async def test_public_image_tool_receives_request_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, object]] = []

    async def fake_generator(**kwargs: object) -> dict[str, str]:
        calls.append(kwargs)
        return {"filename": "image.png"}

    monkeypatch.setattr("src.agents.tools.registry.generate_image", fake_generator)
    tools = as_langchain_tools(
        UserRole.PUBLIC.value,
        list(PUBLIC_TOOL_ALLOWLIST),
        Settings(_env_file=None, mock_mode=True),
    )
    image_tool = next(tool for tool in tools if tool.name == "image_generator")
    await image_tool.ainvoke(
        {"prompt": "A calm mountain lake"},
        config={
            "configurable": {
                "public_mode": True,
                "public_pro": False,
                "public_rate_limit_key": "user-1",
                "redis_client": FakeRedis(),
            }
        },
    )

    assert len(calls) == 1
    assert calls[0]["public_user"] is True
    assert calls[0]["rate_limit_key"] == "user-1"


@pytest.mark.asyncio
async def test_public_chat_limit_allows_five_requests_then_rejects() -> None:
    redis = FakeRedis()
    for _ in range(5):
        await enforce_public_chat_limit(redis, "user-1")

    with pytest.raises(PublicQuotaExceeded, match="5 chats per hour"):
        await enforce_public_chat_limit(redis, "user-1")

    assert redis.expiries["public:chat:user-1"] == 3600


@pytest.mark.asyncio
async def test_public_image_generation_uses_free_provider_without_openai_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    redis = FakeRedis()
    provider_calls: list[str] = []

    async def public_provider(prompt: str, _settings: Settings) -> dict[str, str]:
        provider_calls.append(prompt)
        return {"filename": "generated-image.png", "mime_type": "image/png"}

    monkeypatch.setattr(image_generator, "_generate_public_image", public_provider)
    result = await image_generator.generate_image(
        "A calm mountain lake",
        Settings(_env_file=None, openai_api_key=""),
        public_user=True,
        redis_client=redis,  # type: ignore[arg-type]
        rate_limit_key="user-1",
    )

    assert result["filename"] == "generated-image.png"
    assert provider_calls == ["A calm mountain lake"]
    assert redis.expiries["public:image:user-1"] == 86_400


def test_stripe_webhook_signature_is_time_bounded_and_authenticated() -> None:
    payload = b'{"type":"checkout.session.completed"}'
    secret = "whsec_test"
    timestamp = str(int(time.time()))
    digest = hmac.new(
        secret.encode(),
        timestamp.encode() + b"." + payload,
        hashlib.sha256,
    ).hexdigest()

    assert verify_stripe_signature(payload, f"t={timestamp},v1={digest}", secret)
    assert not verify_stripe_signature(payload, f"t={timestamp},v1={digest}", "wrong")
    assert not verify_stripe_signature(payload, "t=1,v1=invalid", secret)
