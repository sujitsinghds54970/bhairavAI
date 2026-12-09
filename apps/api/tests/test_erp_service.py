import json
from dataclasses import replace
from typing import Any
from uuid import uuid4

import httpx
import pytest
from langchain_core.messages import ToolMessage
from sqlalchemy.ext.asyncio import async_sessionmaker

from src.agents.specialists.erp_agent import _read_tools_factory
from src.agents.tools import registry
from src.agents.tools.erp_tools import (
    AddDoctorInput,
    AddStaffInput,
    CreateBranchInput,
    CreateNewBranchInput,
    ErpPatientInsightsInput,
    RemoveStaffInput,
    erp_get_staff_attendance,
)
from src.api.v1.routes.erp import (
    ErpCredentialsRequest,
    ErpTokenRequest,
    connect_erp_token,
    get_erp_status,
)
from src.core.config import Settings
from src.services.erp_service import (
    ERP_TOKEN_EXPIRED_MESSAGE,
    ERP_TOKEN_TTL_SECONDS,
    ErpAccessDeniedError,
    ErpRequestError,
    ErpService,
    ErpTokenUnavailableError,
)


class FakeRedis:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}
        self.expiries: dict[str, int] = {}

    async def set(self, key: str, value: str, *, ex: int | None = None) -> None:
        self.values[key] = value
        if ex is not None:
            self.expiries[key] = ex
        else:
            self.expiries.pop(key, None)

    async def get(self, key: str) -> str | None:
        return self.values.get(key)

    async def ttl(self, key: str) -> int:
        if key not in self.values:
            return -2
        return self.expiries.get(key, -1)

    async def delete(self, *keys: str) -> int:
        deleted = 0
        for key in keys:
            deleted += int(key in self.values)
            self.values.pop(key, None)
            self.expiries.pop(key, None)
        return deleted


def test_erp_response_logging_redacts_personal_data_but_keeps_counts() -> None:
    response = httpx.Response(
        200,
        json={
            "first_name": "A patient",
            "email_address": "patient@example.test",
            "patient_count": 3,
        },
    )

    logged_body = json.loads(ErpService._safe_response_body(response))

    assert logged_body == {
        "first_name": "[REDACTED]",
        "email_address": "[REDACTED]",
        "patient_count": 3,
    }


def build_request(redis: FakeRedis, settings: Settings) -> Any:
    from fastapi import FastAPI
    from starlette.requests import Request

    app = FastAPI()
    app.state.redis = redis
    app.state.settings = settings
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/api/v1/erp/token",
            "headers": [],
            "query_string": b"",
            "app": app,
            "state": {
                "tenant_id": uuid4(),
            },
        }
    )


def test_erp_tool_inputs_reject_unknown_fields_and_require_branch_details() -> None:
    assert ErpPatientInsightsInput.model_validate({"branch_id": "west-2"}).branch_id == "west-2"
    assert ErpPatientInsightsInput.model_validate({"date_range": "last_30_days"}).date_range
    with pytest.raises(ValueError):
        ErpPatientInsightsInput.model_validate({"branch_id": "west 2"})
    with pytest.raises(ValueError):
        ErpPatientInsightsInput.model_validate({"branch_id": "west-2", "unexpected": True})
    with pytest.raises(ValueError):
        CreateNewBranchInput.model_validate({"branch_name": "West", "city": "Pune"})
    with pytest.raises(ValueError):
        CreateNewBranchInput.model_validate(
            {"branch_name": "West", "city": "Pune", "address": " ", "extra": "not allowed"}
        )
    assert CreateBranchInput.model_validate(
        {"name": "West", "city": "Pune", "address": "12 Road"}
    ).name == "West"
    with pytest.raises(ValueError):
        AddStaffInput.model_validate(
            {
                "name": "A",
                "role": "Nurse",
                "branch_id": "2",
                "phone": "12345",
                "email": "a@example.test",
            }
        )
    with pytest.raises(ValueError):
        AddDoctorInput.model_validate(
            {"name": "A", "specialization": "GP", "branch_id": 2, "extra": "bad"}
        )
    with pytest.raises(ValueError):
        RemoveStaffInput.model_validate({"staff_id": 2, "name": "ignored"})
    assert ErpCredentialsRequest(
        client_id="client",
        client_secret="private",
    ).client_secret.get_secret_value() == "private"


@pytest.mark.asyncio
async def test_create_branch_tool_only_stages_the_approval_request() -> None:
    tool = next(
        tool
        for tool in _read_tools_factory(
            {
                "user_role": "OWNER",
                "allowed_tools": ["create_new_branch"],
            },
            {"configurable": {}},
            Settings(_env_file=None, mock_mode=False),
        )
        if tool.name == "create_new_branch"
    )

    result = await tool.ainvoke(
        {
            "branch_name": "West Clinic",
            "city": "Pune",
            "address": "12 Market Road",
        }
    )

    assert result == "Approval required to create branch"


@pytest.mark.asyncio
async def test_new_erp_write_tools_only_stage_owner_approved_actions() -> None:
    allowed = ["create_branch", "add_staff", "remove_staff", "add_doctor"]
    tools = _read_tools_factory(
        {"user_role": "OWNER", "allowed_tools": allowed},
        {"configurable": {}},
        Settings(_env_file=None, mock_mode=False),
    )
    assert {tool.name for tool in tools} == set(allowed)

    requests = {
        "create_branch": {
            "name": "West Clinic",
            "city": "Pune",
            "address": "12 Market Road",
        },
        "add_staff": {
            "name": "Asha Rao",
            "role": "Nurse",
            "branch_id": 7,
            "phone": "+919876543210",
            "email": "asha@example.test",
        },
        "remove_staff": {"staff_id": 27},
        "add_doctor": {
            "name": "Dr. Rao",
            "specialization": "Cardiology",
            "branch_id": 7,
        },
    }
    for tool in tools:
        result = await tool.ainvoke(requests[tool.name])
        assert result.startswith("Approval required to ")

    member_tools = _read_tools_factory(
        {"user_role": "MEMBER", "allowed_tools": allowed},
        {"configurable": {}},
        Settings(_env_file=None, mock_mode=False),
    )
    assert member_tools == []


@pytest.mark.asyncio
async def test_erp_token_is_encrypted_tenant_scoped_and_expires_in_one_hour() -> None:
    redis = FakeRedis()
    settings = Settings(_env_file=None, jwt_secret="test-erp-token-encryption-secret-123456")
    tenant_id = uuid4()
    service = ErpService(redis, settings)  # type: ignore[arg-type]

    await service.save_token(tenant_id, "opaque-erp-token")

    key = service.token_key(tenant_id)
    assert redis.values[key] != "opaque-erp-token"
    assert redis.expiries[key] == ERP_TOKEN_TTL_SECONDS
    assert await service.get_token(tenant_id) == "opaque-erp-token"
    assert await service.status(tenant_id) == {
        "status": "connected",
        "connected": True,
        "expires_in": ERP_TOKEN_TTL_SECONDS,
    }
    redis.expiries[key] = 0
    assert await service.get_token(tenant_id) is None
    assert await service.status(tenant_id) == {
        "status": "disconnected",
        "connected": False,
        "expires_in": 0,
    }


@pytest.mark.asyncio
async def test_erp_missing_token_returns_exact_guidance() -> None:
    service = ErpService(
        FakeRedis(),  # type: ignore[arg-type]
        Settings(_env_file=None, erp_api_base_url="https://erp.example.test/api/ai"),
    )

    with pytest.raises(ErpTokenUnavailableError, match="ERP Token expired or missing"):
        await service.get(uuid4(), "patient-insights")
    assert ERP_TOKEN_EXPIRED_MESSAGE == (
        "ERP session expired. Please reconnect your ERP account in settings."
    )


@pytest.mark.asyncio
async def test_missing_tenant_token_does_not_use_a_global_service_account(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called = False

    class UnexpectedClient:
        def __init__(self, **_kwargs: Any) -> None:
            nonlocal called
            called = True

    monkeypatch.setattr("src.services.erp_service.httpx.AsyncClient", UnexpectedClient)
    service = ErpService(
        FakeRedis(),  # type: ignore[arg-type]
        Settings(_env_file=None, mock_mode=False),
    )

    assert await service.get_token(uuid4()) is None
    assert not called


@pytest.mark.asyncio
async def test_staff_attendance_forwards_branch_filter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    async def fake_erp_get(
        _endpoint: str,
        _settings: Settings | None = None,
        *,
        params: dict[str, str] | None = None,
        **_kwargs: Any,
    ) -> dict[str, Any]:
        captured.update(params or {})
        return {"source": "test", "data": []}

    monkeypatch.setattr("src.agents.tools.erp_tools._erp_get", fake_erp_get)

    result = await erp_get_staff_attendance(
        branch_id=73,
        month="2026-11",
        staff_profile_id=12,
    )

    assert captured == {
        "branch_id": "73",
        "month": "2026-11",
        "staff_profile_id": "12",
    }
    assert result == {"source": "test", "data": []}


@pytest.mark.asyncio
async def test_erp_tool_returns_missing_token_guidance_as_tool_content() -> None:
    redis = FakeRedis()
    tenant_id = uuid4()
    tool = _read_tools_factory(
        {
            "tenant_id": str(tenant_id),
            "user_role": "OWNER",
            "allowed_tools": ["erp_get_patient_insights"],
        },
        {"configurable": {"redis_client": redis}},
        Settings(
            _env_file=None,
            mock_mode=False,
            erp_api_base_url="https://erp.example.test/api/ai",
        ),
    )[0]

    result = await tool.ainvoke({})

    assert result == ERP_TOKEN_EXPIRED_MESSAGE


@pytest.mark.asyncio
async def test_erp_connection_endpoints_save_token_and_report_status() -> None:
    redis = FakeRedis()
    settings = Settings(_env_file=None, jwt_secret="test-erp-token-encryption-secret-123456")
    request = build_request(redis, settings)
    tenant_id = request.state.tenant_id

    assert await connect_erp_token(ErpTokenRequest(token="secret-token"), request, uuid4()) == {
        "status": "connected"
    }
    status = await get_erp_status(request, uuid4())

    assert status == {
        "status": "connected",
        "connected": True,
        "expires_in": ERP_TOKEN_TTL_SECONDS,
    }
    assert await ErpService(redis, settings).get_token(tenant_id) == "secret-token"  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_erp_401_invalidates_token_and_creates_notification(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    redis = FakeRedis()
    settings = Settings(
        _env_file=None,
        mock_mode=False,
        erp_api_base_url="https://erp.example.test/api/ai",
        jwt_secret="test-erp-token-encryption-secret-123456",
    )
    tenant_id = uuid4()
    actor_id = uuid4()
    await ErpService(redis, settings).save_token(tenant_id, "opaque-erp-token")  # type: ignore[arg-type]
    request_args: dict[str, Any] = {}
    notifications: list[dict[str, Any]] = []

    class UnauthorizedResponse:
        status_code = 401
        text = "Unauthorized"
        is_error = True

    class UnauthorizedClient:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "UnauthorizedClient":
            return self

        async def __aexit__(self, *_args: Any) -> None:
            return None

        async def request(
            self,
            method: str,
            url: str,
            *,
            headers: dict[str, str],
            **_kwargs: Any,
        ) -> UnauthorizedResponse:
            assert method == "GET"
            request_args["url"] = url
            request_args["authorization"] = headers["Authorization"]
            request_args["x_ai_access_token"] = headers["X-AI-Access-Token"]
            request_args["x_api_token"] = headers["X-API-Token"]
            return UnauthorizedResponse()

    async def fake_notification(*_args: Any, **kwargs: Any) -> None:
        notifications.append(kwargs)

    monkeypatch.setattr("src.services.erp_service.httpx.AsyncClient", UnauthorizedClient)
    monkeypatch.setattr("src.services.notification_service.create_notification", fake_notification)
    service = ErpService(redis, settings)  # type: ignore[arg-type]

    with pytest.raises(ErpTokenUnavailableError, match="ERP Token expired or missing"):
        await service.get(
            tenant_id,
            "patient-insights",
            session_factory=object(),
            actor_user_id=actor_id,
        )

    assert request_args["url"] == "https://erp.example.test/api/v1/ai/patients"
    assert request_args["authorization"].startswith("Bearer ")
    assert request_args["x_ai_access_token"]
    assert request_args["x_api_token"]
    assert notifications[0]["title"] == "ERP Token Expired"
    assert "opaque-erp-token" not in repr(notifications)
    assert await service.status(tenant_id) == {
        "status": "disconnected",
        "connected": False,
        "expires_in": 0,
    }


@pytest.mark.asyncio
async def test_erp_403_returns_scope_and_endpoint_guidance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    redis = FakeRedis()
    settings = Settings(
        _env_file=None,
        mock_mode=False,
        erp_api_base_url="https://erp.example.test",
        erp_patient_insights_path="/api/ai/patients",
        jwt_secret="test-erp-token-encryption-secret-123456",
    )
    tenant_id = uuid4()
    await ErpService(redis, settings).save_token(tenant_id, "opaque-erp-token")  # type: ignore[arg-type]
    request_args: dict[str, Any] = {}

    class ForbiddenResponse:
        status_code = 403
        text = '{"error":"Forbidden","message":"Token missing required scope: read:patients"}'
        is_error = True

    class ForbiddenClient:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "ForbiddenClient":
            return self

        async def __aexit__(self, *_args: Any) -> None:
            return None

        async def request(
            self,
            method: str,
            url: str,
            *,
            headers: dict[str, str],
            **_kwargs: Any,
        ) -> ForbiddenResponse:
            assert method == "GET"
            request_args["url"] = url
            request_args["authorization"] = headers["Authorization"]
            return ForbiddenResponse()

    monkeypatch.setattr("src.services.erp_service.httpx.AsyncClient", ForbiddenClient)

    with pytest.raises(ErpAccessDeniedError) as error:
        await ErpService(redis, settings).get(tenant_id, "patient-insights")  # type: ignore[arg-type]

    assert request_args["url"] == "https://erp.example.test/api/ai/patients"
    assert request_args["authorization"].startswith("Bearer ")
    assert str(error.value) == "Token missing required scope: read:patients"
    assert await ErpService(redis, settings).get_token(tenant_id) == "opaque-erp-token"


@pytest.mark.asyncio
async def test_patient_insights_passes_only_schema_filters_to_erp(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    redis = FakeRedis()
    settings = Settings(
        _env_file=None,
        mock_mode=False,
        erp_api_base_url="https://erp.example.test",
        jwt_secret="test-erp-token-encryption-secret-123456",
    )
    tenant_id = uuid4()
    await ErpService(redis, settings).save_token(tenant_id, "opaque-erp-token")  # type: ignore[arg-type]
    request_args: dict[str, Any] = {}

    class SuccessResponse:
        status_code = 200
        is_error = False

        def json(self) -> dict[str, Any]:
            return {"patients": []}

    class SuccessClient:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "SuccessClient":
            return self

        async def __aexit__(self, *_args: Any) -> None:
            return None

        async def request(
            self,
            method: str,
            url: str,
            *,
            headers: dict[str, str],
            params: dict[str, str] | None = None,
            **_kwargs: Any,
        ) -> SuccessResponse:
            assert method == "GET"
            request_args.update(url=url, params=params)
            return SuccessResponse()

    monkeypatch.setattr("src.services.erp_service.httpx.AsyncClient", SuccessClient)
    tool = _read_tools_factory(
        {
            "tenant_id": str(tenant_id),
            "user_role": "OWNER",
            "allowed_tools": ["erp_get_patient_insights"],
        },
        {"configurable": {"redis_client": redis}},
        settings,
    )[0]

    result = await tool.ainvoke({"branch_id": "west-2", "date_range": "last_30_days"})

    assert result == {"source": "live", "data": {"patients": []}}
    assert request_args == {
        "url": "https://erp.example.test/api/v1/ai/patients",
        "params": {"branch_id": "west-2", "date_range": "last_30_days"},
    }


@pytest.mark.asyncio
async def test_patient_insights_returns_exact_404_message_to_the_tool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    redis = FakeRedis()
    settings = Settings(
        _env_file=None,
        mock_mode=False,
        jwt_secret="test-erp-token-encryption-secret-123456",
    )
    tenant_id = uuid4()
    await ErpService(redis, settings).save_token(tenant_id, "opaque-erp-token")  # type: ignore[arg-type]

    class NotFoundResponse:
        status_code = 404
        is_error = True
        text = '{"error":"Not Found","message":"Branch ID invalid-9 is invalid"}'

    class NotFoundClient:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "NotFoundClient":
            return self

        async def __aexit__(self, *_args: Any) -> None:
            return None

        async def request(self, *_args: Any, **_kwargs: Any) -> NotFoundResponse:
            return NotFoundResponse()

    monkeypatch.setattr("src.services.erp_service.httpx.AsyncClient", NotFoundClient)
    tool = _read_tools_factory(
        {
            "tenant_id": str(tenant_id),
            "user_role": "OWNER",
            "allowed_tools": ["erp_get_patient_insights"],
        },
        {"configurable": {"redis_client": redis}},
        settings,
    )[0]

    result = await tool.ainvoke({"branch_id": "invalid-9"})

    assert result == "Branch ID invalid-9 is invalid"


@pytest.mark.asyncio
async def test_create_branch_posts_exact_payload_after_approval_executor_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    redis = FakeRedis()
    settings = Settings(
        _env_file=None,
        mock_mode=False,
        erp_api_base_url="https://erp.example.test",
        erp_create_branch_path="/api/v1/ai/branches",
        jwt_secret="test-erp-token-encryption-secret-123456",
    )
    tenant_id = uuid4()
    await ErpService(redis, settings).save_token(tenant_id, "opaque-erp-token")  # type: ignore[arg-type]
    request_args: dict[str, Any] = {}

    class SuccessResponse:
        status_code = 201
        is_error = False

        def json(self) -> dict[str, str]:
            return {"id": "branch-42"}

    class SuccessClient:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "SuccessClient":
            return self

        async def __aexit__(self, *_args: Any) -> None:
            return None

        async def request(
            self,
            method: str,
            url: str,
            *,
            headers: dict[str, str],
            json: dict[str, str] | None = None,
            **_kwargs: Any,
        ) -> SuccessResponse:
            assert method == "POST"
            request_args.update(url=url, payload=json, authorization=headers["Authorization"])
            return SuccessResponse()

    monkeypatch.setattr("src.services.erp_service.httpx.AsyncClient", SuccessClient)
    result = await ErpService(redis, settings).create_branch(
        tenant_id,
        branch_name="West Clinic",
        city="Pune",
        address="12 Market Road",
    )

    assert result == {"source": "live", "data": {"id": "branch-42"}}
    assert request_args["url"] == "https://erp.example.test/api/v1/ai/branches"
    assert request_args["payload"] == {
        "name": "West Clinic",
        "city": "Pune",
        "address": "12 Market Road",
    }
    assert request_args["authorization"].startswith("Bearer ")


@pytest.mark.parametrize(
    ("status_code", "message"),
    [
        (400, "Address is missing a postal code"),
        (403, "Token missing required scope: write:branches"),
    ],
)
@pytest.mark.asyncio
async def test_create_branch_returns_exact_erp_errors(
    monkeypatch: pytest.MonkeyPatch,
    status_code: int,
    message: str,
) -> None:
    redis = FakeRedis()
    settings = Settings(
        _env_file=None,
        mock_mode=False,
        erp_api_base_url="https://erp.example.test",
        jwt_secret="test-erp-token-encryption-secret-123456",
    )
    tenant_id = uuid4()
    await ErpService(redis, settings).save_token(tenant_id, "opaque-erp-token")  # type: ignore[arg-type]

    class ErrorResponse:
        is_error = True

        def __init__(self) -> None:
            self.status_code = status_code
            self.text = json.dumps({"error": "Request failed", "message": message})

    class ErrorClient:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "ErrorClient":
            return self

        async def __aexit__(self, *_args: Any) -> None:
            return None

        async def request(self, *_args: Any, **_kwargs: Any) -> ErrorResponse:
            return ErrorResponse()

    monkeypatch.setattr("src.services.erp_service.httpx.AsyncClient", ErrorClient)

    with pytest.raises(ErpRequestError) as error:
        await ErpService(redis, settings).create_branch(
            tenant_id,
            branch_name="West Clinic",
            city="Pune",
            address="12 Market Road",
        )
    assert str(error.value) == message


@pytest.mark.asyncio
async def test_oauth_credentials_are_encrypted_and_token_ttl_has_early_refresh_buffer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    redis = FakeRedis()
    settings = Settings(
        _env_file=None,
        mock_mode=False,
        erp_api_base_url="https://erp.example.test",
        jwt_secret="test-erp-token-encryption-secret-123456",
    )
    tenant_id = uuid4()
    captured: dict[str, Any] = {}

    class OAuthResponse:
        status_code = 200
        is_error = False

        def json(self) -> dict[str, Any]:
            return {"access_token": "access-secret", "token_type": "Bearer", "expires_in": 600}

    class OAuthClient:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "OAuthClient":
            return self

        async def __aexit__(self, *_args: Any) -> None:
            return None

        async def post(
            self,
            url: str,
            *,
            data: dict[str, str],
            headers: dict[str, str],
        ) -> OAuthResponse:
            captured.update(url=url, data=data, headers=headers)
            return OAuthResponse()

    monkeypatch.setattr("src.services.erp_service.httpx.AsyncClient", OAuthClient)
    service = ErpService(redis, settings)  # type: ignore[arg-type]

    status = await service.save_credentials(tenant_id, "client-id", "client-secret")

    assert captured["url"] == "https://erp.example.test/api/v1/oauth/token"
    assert captured["data"] == {
        "grant_type": "client_credentials",
        "client_id": "client-id",
        "client_secret": "client-secret",
    }
    assert status == {"status": "connected", "connected": True, "expires_in": 540}
    assert redis.expiries[service.token_key(tenant_id)] == 540
    assert "client-secret" not in repr(redis.values)
    assert "access-secret" not in repr(redis.values)
    assert await service.get_token(tenant_id) == "access-secret"


@pytest.mark.asyncio
async def test_expiring_oauth_token_refreshes_before_api_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    redis = FakeRedis()
    settings = Settings(
        _env_file=None,
        mock_mode=False,
        erp_api_base_url="https://erp.example.test",
        jwt_secret="test-erp-token-encryption-secret-123456",
    )
    tenant_id = uuid4()
    service = ErpService(redis, settings)  # type: ignore[arg-type]
    credentials = service._cipher().encrypt(
        json.dumps({"client_id": "id", "client_secret": "secret"}).encode()
    ).decode("ascii")
    redis.values[service.credentials_key(tenant_id)] = credentials
    redis.values[service.refresh_token_key(tenant_id)] = service._cipher().encrypt(
        b"refresh-secret"
    ).decode("ascii")
    redis.values[service.token_key(tenant_id)] = service._cipher().encrypt(
        b"old-access"
    ).decode("ascii")
    redis.expiries[service.token_key(tenant_id)] = 59
    oauth_calls: list[tuple[str, dict[str, str]]] = []

    class OAuthResponse:
        status_code = 200
        is_error = False

        def json(self) -> dict[str, Any]:
            return {"access_token": "new-access", "expires_in": 900}

    class OAuthClient:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "OAuthClient":
            return self

        async def __aexit__(self, *_args: Any) -> None:
            return None

        async def post(self, url: str, *, data: dict[str, str], **_kwargs: Any) -> OAuthResponse:
            oauth_calls.append((url, data))
            return OAuthResponse()

    monkeypatch.setattr("src.services.erp_service.httpx.AsyncClient", OAuthClient)

    assert await service.get_token(tenant_id) == "new-access"
    assert oauth_calls == [
        (
            "https://erp.example.test/api/v1/oauth/refresh",
            {"grant_type": "refresh_token", "refresh_token": "refresh-secret"},
        )
    ]
    assert redis.expiries[service.token_key(tenant_id)] == 840


@pytest.mark.parametrize(
    ("method_name", "args", "expected_method", "expected_path", "expected_payload"),
    [
        (
            "add_staff",
            {
                "name": "Asha Rao",
                "role": "Nurse",
                "branch_id": 7,
                "phone": "+919876543210",
                "email": "asha@example.test",
            },
            "POST",
            "/api/ai-gateway/staff",
            {
                "name": "Asha Rao",
                "role": "Nurse",
                "branch_id": 7,
                "phone": "+919876543210",
                "email": "asha@example.test",
            },
        ),
        (
            "remove_staff",
            {"staff_id": 27},
            "DELETE",
            "/api/ai-gateway/staff/27",
            None,
        ),
        (
            "add_doctor",
            {"name": "Dr. Rao", "specialization": "Cardiology", "branch_id": 7},
            "POST",
            "/api/ai-gateway/doctors",
            {"name": "Dr. Rao", "specialization": "Cardiology", "branch_id": 7},
        ),
    ],
)
@pytest.mark.asyncio
async def test_erp_write_endpoint_payloads(
    monkeypatch: pytest.MonkeyPatch,
    method_name: str,
    args: dict[str, Any],
    expected_method: str,
    expected_path: str,
    expected_payload: dict[str, Any] | None,
) -> None:
    redis = FakeRedis()
    settings = Settings(
        _env_file=None,
        mock_mode=False,
        erp_api_base_url="https://erp.example.test",
        jwt_secret="test-erp-token-encryption-secret-123456",
    )
    tenant_id = uuid4()
    service = ErpService(redis, settings)  # type: ignore[arg-type]
    await service.save_token(tenant_id, "opaque-erp-token")
    request_data: dict[str, Any] = {}

    class SuccessResponse:
        status_code = 200
        is_error = False
        content = b'{"ok":true}'
        text = '{"ok":true}'

        def json(self) -> dict[str, bool]:
            return {"ok": True}

    class RequestClient:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "RequestClient":
            return self

        async def __aexit__(self, *_args: Any) -> None:
            return None

        async def request(
            self,
            method: str,
            url: str,
            *,
            headers: dict[str, str],
            json: dict[str, Any] | None = None,
            **_kwargs: Any,
        ) -> SuccessResponse:
            request_data.update(
                method=method,
                url=url,
                payload=json,
                authorization=headers["Authorization"],
            )
            return SuccessResponse()

    monkeypatch.setattr("src.services.erp_service.httpx.AsyncClient", RequestClient)

    result = await getattr(service, method_name)(tenant_id, **args)

    assert result == {"source": "live", "data": {"ok": True}}
    assert request_data["method"] == expected_method
    assert request_data["url"] == f"https://erp.example.test{expected_path}"
    assert request_data["payload"] == expected_payload
    assert request_data["authorization"].startswith("Bearer ")

@pytest.mark.asyncio
async def test_approved_branch_executor_surfaces_erp_error_as_tool_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    message = "Token missing required scope: write:branches"

    async def fail_branch(**_kwargs: Any) -> None:
        raise ErpAccessDeniedError(message)

    async def audit_tool_call(*_args: Any, **_kwargs: Any) -> None:
        return None

    monkeypatch.setitem(
        registry.TOOL_REGISTRY,
        "create_new_branch",
        replace(registry.get_tool("create_new_branch"), function=fail_branch),
    )
    monkeypatch.setattr(registry, "store_tool_audit_event", audit_tool_call)
    user_id = uuid4()
    tenant_id = uuid4()
    action_id = uuid4()
    result = await registry.execute_registered_action(
        {
            "approval_decision": "approved",
            "user_role": "OWNER",
            "allowed_tools": ["create_new_branch"],
            "pending_action": {
                "tool_name": "create_new_branch",
                "risk_level": "high",
                "branch_name": "West Clinic",
                "city": "Pune",
                "address": "12 Market Road",
                "__action_id": str(action_id),
                "__tool_call_id": "branch-call",
            },
        },
        {
            "configurable": {
                "session_factory": async_sessionmaker(),
                "actor_user_id": str(user_id),
                "tenant_id": str(tenant_id),
                "conversation_id": str(uuid4()),
                "redis_client": FakeRedis(),
            }
        },
    )

    assert isinstance(result["messages"][0], ToolMessage)
    assert result["messages"][0].content == message


def test_erp_token_input_rejects_empty_or_whitespace() -> None:
    with pytest.raises(ValueError):
        ErpTokenRequest(token=" ")


def test_erp_token_input_accepts_raw_or_bearer_prefixed_token() -> None:
    assert ErpTokenRequest(token="opaque-erp-token").token.get_secret_value() == "opaque-erp-token"
    assert (
        ErpTokenRequest(token="Bearer opaque-erp-token").token.get_secret_value()
        == "opaque-erp-token"
    )


def test_erp_token_input_rejects_malformed_jwt() -> None:
    with pytest.raises(ValueError, match="valid compact JWT"):
        ErpTokenRequest(token="not.a.jwt")


def test_erp_base_url_defaults_to_the_vaiyavihar_host() -> None:
    settings = Settings(_env_file=None, erp_api_base_url="")

    assert settings.erp_api_base_url == "https://vaidyavihar.com"
    assert settings.erp_patient_insights_path == "/api/v1/ai/patients"
    assert settings.erp_create_branch_path == "/api/v1/ai/branches"
    with pytest.raises(ValueError, match="must use HTTPS"):
        Settings(_env_file=None, erp_api_base_url="http://erp.example.test/api/ai")
    with pytest.raises(ValueError, match="absolute paths"):
        Settings(_env_file=None, erp_patient_insights_path="https://other.example.test/data")
    with pytest.raises(ValueError, match="absolute paths"):
        Settings(_env_file=None, erp_create_branch_path="https://other.example.test/branches")
