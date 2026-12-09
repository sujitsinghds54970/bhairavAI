from uuid import uuid4

import pytest

from src.agents.specialists.digital_life_agent import create_digital_life_agent
from src.agents.specialists.erp_agent import _read_tools_factory
from src.agents.tools.erp_tools import erp_get_patient_records
from src.agents.tools.google_tools import (
    get_unread_emails,
    get_upcoming_events,
    send_google_email,
    send_whatsapp_message,
)
from src.api.v1.routes.webhooks import _extract_messages
from src.core.config import Settings
from src.services.monitoring_config import detect_anomalies
from src.services.notification_service import monitor_business_health


@pytest.mark.asyncio
async def test_erp_patient_records_are_mocked_and_phi_masked_by_default() -> None:
    settings = Settings(_env_file=None, erp_api_base_url="")

    masked = await erp_get_patient_records(settings=settings)
    full = await erp_get_patient_records(include_sensitive=True, settings=settings)
    with_context = await erp_get_patient_records(
        settings=settings,
        redis_client=object(),  # type: ignore[arg-type]
        tenant_id=uuid4(),
    )

    assert masked["source"] == "mock"
    assert masked["data"][0]["name"] == "A***"
    assert masked["data"][0]["phone"] == "***3210"
    assert full["data"][0]["name"] == "Aarav Sharma"
    assert with_context["source"] == "mock"
    assert with_context["data"][0]["name"] == "A***"


@pytest.mark.asyncio
async def test_erp_live_mode_without_dynamic_token_returns_disconnected() -> None:
    from src.services.erp_service import ErpTokenUnavailableError

    with pytest.raises(ErpTokenUnavailableError, match="ERP Token expired or missing"):
        await erp_get_patient_records(
            settings=Settings(
                _env_file=None,
                mock_mode=False,
                erp_api_base_url="https://erp.example.test",
            )
        )


@pytest.mark.asyncio
async def test_google_adapters_use_mock_data_without_credentials() -> None:
    settings = Settings(
        _env_file=None,
        google_client_id="",
        google_client_secret="",
        google_refresh_token="",
    )

    emails = await get_unread_emails(settings)
    events = await get_upcoming_events(settings)
    email_result = await send_google_email("vendor@example.test", "Test", "Hello", settings)

    assert emails["source"] == "mock"
    assert emails["emails"][0]["id"] == "mock-email-1"
    assert events["source"] == "mock"
    assert events["events"][0]["id"] == "mock-event-1"
    assert email_result["sent"] is False
    assert email_result["source"] == "mock"


@pytest.mark.asyncio
async def test_whatsapp_mock_mode_never_sends_to_meta() -> None:
    result = await send_whatsapp_message(
        "+919876543210",
        "A draft message",
        Settings(_env_file=None, whatsapp_mock_mode=True),
    )

    assert result == {
        "source": "mock",
        "sent": False,
        "phone": "+919876543210",
        "text": "A draft message",
    }


@pytest.mark.asyncio
async def test_patient_agent_tool_only_unmasks_after_explicit_owner_request() -> None:
    mock_settings = Settings(_env_file=None, mock_mode=True)
    tool = _read_tools_factory(
        {
            "task": "Show Vaidyavihar patient records",
            "user_role": "OWNER",
            "allowed_tools": ["erp_get_patient_records"],
        },
        {"configurable": {}},
        mock_settings,
    )[0]
    with pytest.raises(PermissionError, match="explicit request"):
        await tool.ainvoke({"include_sensitive": True})

    explicit_tool = _read_tools_factory(
        {
            "task": "Show full names and phone numbers for patient records",
            "user_role": "OWNER",
            "allowed_tools": ["erp_get_patient_records"],
        },
        {"configurable": {}},
        mock_settings,
    )[0]
    result = await explicit_tool.ainvoke({"include_sensitive": True})
    assert result["data"][0]["name"] == "Aarav Sharma"


def test_monitoring_thresholds_emit_actionable_anomalies() -> None:
    anomalies = detect_anomalies(
        patient_count=80,
        previous_week_patient_count=100,
        absent_staff=2,
        active_staff=8,
        revenue=700,
        seven_day_average=1_000,
        expenses=[60_000],
        normal_daily_expense=10_000,
        max_shift_absence_percent=25,
    )

    assert {item.category for item in anomalies} == {
        "patient_count",
        "staff_absence",
        "revenue_drop",
        "expense_spike",
    }
    assert all(item.recommended_action for item in anomalies)
    patient_drop = next(item for item in anomalies if item.category == "patient_count")
    assert patient_drop.change_percent == -20


@pytest.mark.asyncio
async def test_monitor_worker_does_not_fetch_erp_when_tenant_toggle_is_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeSession:
        async def __aenter__(self) -> "FakeSession":
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

        async def scalar(self, _statement: object) -> None:
            return None

    class FakeSessionFactory:
        def __call__(self) -> FakeSession:
            return FakeSession()

    async def unexpected_fetch(**_kwargs: object) -> tuple[dict[str, object], ...]:
        raise AssertionError("ERP must not be queried when monitoring is disabled.")

    monkeypatch.setattr(
        "src.services.notification_service._fetch_health_data",
        unexpected_fetch,
    )
    result = await monitor_business_health(
        FakeSessionFactory(),  # type: ignore[arg-type]
        tenant_id=uuid4(),
    )

    assert result == {"enabled": False, "notifications_created": 0}


@pytest.mark.asyncio
async def test_digital_life_whatsapp_reply_stages_approval_and_never_sends_directly() -> None:
    task = "Draft a reply to the incoming WhatsApp message from 919876543210."
    agent = create_digital_life_agent(Settings(_env_file=None, mock_mode=True))

    result = await agent(
        {
            "task": task,
            "whatsapp_inbound": {
                "phone": "919876543210",
                "message": "Can you confirm our appointment?",
                "priority": "high",
            },
            "user_role": "OWNER",
            "allowed_tools": ["whatsapp_send"],
        },
        {"configurable": {}},
    )

    action = result["pending_action"]
    assert result["requires_approval"] is True
    assert result["risk_level"] == "high"
    assert action["tool_name"] == "whatsapp_send"
    assert action["priority"] == "high"
    assert action["__request_body"] == task
    assert action["text"] != "Can you confirm our appointment?"


def test_whatsapp_webhook_extracts_text_image_and_audio_messages() -> None:
    messages = _extract_messages(
        {
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [
                                    {
                                        "from": "919876543210",
                                        "type": "text",
                                        "text": {"body": "Hello"},
                                    },
                                    {
                                        "from": "919876543211",
                                        "type": "image",
                                        "image": {"id": "media-image"},
                                    },
                                    {
                                        "from": "919876543212",
                                        "type": "audio",
                                        "audio": {"id": "media-audio"},
                                    },
                                ]
                            }
                        }
                    ]
                }
            ]
        }
    )

    assert [message["type"] for message in messages] == ["text", "image", "audio"]
    assert messages[0]["text"] == "Hello"
    assert messages[1]["text"] == "[image media id: media-image]"
