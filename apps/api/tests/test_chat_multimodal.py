import base64
from typing import Any
from uuid import uuid4

import pytest
from langchain_core.messages import HumanMessage

from src.agents.models import VisionNotSupportedError, create_chat_model
from src.agents.supervisor import create_supervisor_node
from src.core.config import Settings
from src.schemas.chat import ChatRequest, PublicChatRequest
from src.services.chat_service import stream_chat
from src.services.observability import _message_payload


def test_chat_request_accepts_valid_image_data_url() -> None:
    png_bytes = b"\x89PNG\r\n\x1a\nimage"
    image_data = f"data:image/png;base64,{base64.b64encode(png_bytes).decode()}"

    request = ChatRequest(message="Describe this", image_data=image_data)

    assert request.image_data == image_data


def test_public_chat_request_accepts_supported_image_data_url() -> None:
    png_bytes = b"\x89PNG\r\n\x1a\nimage"
    image_data = f"data:image/png;base64,{base64.b64encode(png_bytes).decode()}"

    request = PublicChatRequest(message="Describe this", image_data=image_data)

    assert request.image_data == image_data


@pytest.mark.parametrize(
    "image_data",
    [
        "data:text/plain;base64,aGVsbG8=",
        "data:image/png;base64,not-valid-base64!",
        "data:image/png;base64,aGVsbG8=",
    ],
)
def test_chat_request_rejects_invalid_image_data(image_data: str) -> None:
    with pytest.raises(ValueError):
        ChatRequest(message="Describe this", image_data=image_data)


def test_groq_provider_reports_vision_unavailable() -> None:
    settings = Settings(
        _env_file=None,
        llm_provider="groq",
        groq_api_key="test-key",
    )

    with pytest.raises(VisionNotSupportedError, match="requires a configured OpenAI or Gemini"):
        create_chat_model("ignored", settings, supports_vision=True)


def test_openai_provider_selects_vision_capable_model() -> None:
    model = create_chat_model(
        "ignored",
        Settings(
            _env_file=None,
            llm_provider="openai",
            openai_api_key="test-key",
        ),
        supports_vision=True,
    )

    assert model.model_name == "gpt-4o"


@pytest.mark.asyncio
async def test_supervisor_routes_image_requests_to_personal_assistant() -> None:
    supervisor = create_supervisor_node(
        Settings(_env_file=None, mock_mode=False, llm_provider="groq")
    )

    result = await supervisor(
        {
            "task": "What is in this picture?",
            "image_data": "data:image/png;base64,aW1hZ2U=",
            "allowed_agents": ["personal_assistant"],
        },
        {},
    )

    assert result["next_agent"] == "personal_assistant"


def test_observability_redacts_image_data() -> None:
    message = HumanMessage(
        content=[
            {"type": "text", "text": "Describe this"},
            {
                "type": "image_url",
                "image_url": {"url": "data:image/png;base64,private-image-data"},
            },
        ]
    )

    payload = _message_payload(message)

    assert "private-image-data" not in str(payload)
    assert "[image omitted]" in str(payload)


@pytest.mark.asyncio
async def test_chat_stream_passes_image_data_to_graph(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    image_data = "data:image/png;base64,aW1hZ2U="

    class CapturingGraph:
        async def astream(
            self,
            graph_input: dict[str, Any],
            *,
            config: dict[str, Any],
            **_kwargs: Any,
        ):
            assert graph_input["image_data"] == image_data
            human_message = graph_input["messages"][0]
            assert isinstance(human_message, HumanMessage)
            assert human_message.content[1] == {
                "type": "image_url",
                "image_url": {"url": image_data},
            }
            assert config["recursion_limit"] == 15
            yield {}

    async def store_trace(*_args: Any, **_kwargs: Any):
        return uuid4()

    monkeypatch.setattr("src.services.chat_service.store_execution_trace", store_trace)
    events = [
        event
        async for event in stream_chat(
            CapturingGraph(),
            session_factory=object(),  # type: ignore[arg-type]
            conversation_id=uuid4(),
            user_id=uuid4(),
            business_id=None,
            tenant_id=uuid4(),
            user_role="OWNER",
            allowed_agents=["personal_assistant"],
            allowed_tools=[],
            graph_thread_id=str(uuid4()),
            task="Describe this",
            image_data=image_data,
        )
    ]

    assert events[0].startswith("event: conversation")
