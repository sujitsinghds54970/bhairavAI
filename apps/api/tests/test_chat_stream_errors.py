import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any
from uuid import uuid4

import pytest
from langchain_core.messages import AIMessage, AIMessageChunk

from src.api.v1.routes.chat import _with_sse_heartbeats
from src.services.chat_service import (
    IdentityStreamSanitizer,
    sanitize_identity,
    stream_chat,
)


def test_sanitize_identity_replaces_provider_and_model_claims() -> None:
    identity = "I am Bhairav, a digital executive assistant created by Sujit Singh."

    assert sanitize_identity("I am ChatGPT.") == identity
    assert sanitize_identity("I am an AI developed by OpenAI.") == identity


def test_identity_stream_sanitizer_handles_claim_split_across_chunks() -> None:
    sanitizer = IdentityStreamSanitizer()

    assert sanitizer.feed("I am Chat") == ""
    assert sanitizer.feed("GPT, an AI language model.") == (
        "I am Bhairav, a digital executive assistant created by Sujit Singh."
    )
    assert sanitizer.feed(" I can help.") == " I can help."


class FailingGraph:
    async def astream_events(
        self,
        *_args: Any,
        **_kwargs: Any,
    ) -> AsyncIterator[dict[str, Any]]:
        raise RuntimeError("Provider model unavailable")
        yield {}


@pytest.mark.asyncio
async def test_sse_heartbeat_is_sent_while_graph_event_is_pending() -> None:
    async def delayed_events() -> AsyncIterator[str]:
        await asyncio.sleep(0.03)
        yield "event: update\ndata: {}\n\n"

    events = [
        event
        async for event in _with_sse_heartbeats(
            delayed_events(),
            interval_seconds=0.005,
        )
    ]

    assert ": keep-alive\n\n" in events
    assert events[-1] == "event: update\ndata: {}\n\n"


@pytest.mark.asyncio
async def test_chat_stream_reports_graph_failure_as_an_error_event(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def store_trace(*_args: Any, **_kwargs: Any) -> None:
        return None

    monkeypatch.setattr("src.services.chat_service.store_execution_trace", store_trace)

    events = [
        event
        async for event in stream_chat(
            FailingGraph(),
            session_factory=object(),  # type: ignore[arg-type]
            conversation_id=uuid4(),
            user_id=uuid4(),
            business_id=None,
            tenant_id=uuid4(),
            user_role="OWNER",
            allowed_agents=["personal_assistant"],
            allowed_tools=[],
            graph_thread_id=str(uuid4()),
            task="Hello Bhairav",
        )
    ]

    assert any("event: error" in event for event in events)
    error_events = [event for event in events if event.startswith("event: error")]
    assert len(error_events) == 1
    error_payload = json.loads(error_events[0].split("data: ", 1)[1])
    assert error_payload["type"] == "error"
    assert error_payload["content"] == "Provider model unavailable"
    assert error_payload["code"] == "llm_provider_error"
    assert error_payload["error_type"] == "RuntimeError"
    assert error_payload["message"] == "Provider model unavailable"


@pytest.mark.asyncio
async def test_chat_stream_emits_model_tokens_and_graph_updates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class StreamingGraph:
        async def astream_events(
            self,
            *_args: Any,
            version: str,
            stream_mode: str,
            **_kwargs: Any,
        ) -> AsyncIterator[dict[str, Any]]:
            assert version == "v2"
            assert stream_mode == "updates"
            yield {
                "event": "on_chat_model_stream",
                "metadata": {"langgraph_node": "agent"},
                "data": {"chunk": AIMessageChunk(content="Hello")},
            }
            yield {
                "event": "on_chain_stream",
                "data": {"chunk": {"personal_assistant": {"plan": ["answer"]}}},
            }

    async def store_trace(*_args: Any, **_kwargs: Any) -> None:
        return None

    monkeypatch.setattr("src.services.chat_service.store_execution_trace", store_trace)
    events = [
        event
        async for event in stream_chat(
            StreamingGraph(),
            session_factory=object(),  # type: ignore[arg-type]
            conversation_id=uuid4(),
            user_id=uuid4(),
            business_id=None,
            tenant_id=uuid4(),
            user_role="OWNER",
            allowed_agents=["personal_assistant"],
            allowed_tools=[],
            graph_thread_id=str(uuid4()),
            task="Hello Bhairav",
        )
    ]

    assert any(event.startswith("event: token\ndata: {\"text\": \"Hello\"}") for event in events)
    assert any(event.startswith("event: update\ndata:") for event in events)


@pytest.mark.asyncio
async def test_chat_stream_preserves_markdown_in_tokens_and_final_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class MarkdownGraph:
        async def astream_events(
            self,
            *_args: Any,
            **_kwargs: Any,
        ) -> AsyncIterator[dict[str, Any]]:
            yield {
                "event": "on_chat_model_stream",
                "metadata": {"langgraph_node": "personal_assistant"},
                "data": {"chunk": AIMessageChunk(content="**bold**")},
            }
            yield {
                "event": "on_chain_stream",
                "data": {
                    "chunk": {
                        "personal_assistant": {
                            "messages": [AIMessage(content="**bold**")],
                        }
                    }
                },
            }

    async def store_trace(*_args: Any, **_kwargs: Any) -> None:
        return None

    monkeypatch.setattr("src.services.chat_service.store_execution_trace", store_trace)
    events = [
        event
        async for event in stream_chat(
            MarkdownGraph(),
            session_factory=object(),  # type: ignore[arg-type]
            conversation_id=uuid4(),
            user_id=uuid4(),
            business_id=None,
            tenant_id=uuid4(),
            user_role="OWNER",
            allowed_agents=["personal_assistant"],
            allowed_tools=[],
            graph_thread_id=str(uuid4()),
            task="Format this response",
        )
    ]
    token_event = next(event for event in events if event.startswith("event: token"))
    completion_event = next(event for event in events if event.startswith("event: complete"))

    assert json.loads(token_event.split("data: ", maxsplit=1)[1])["text"] == "**bold**"
    assert json.loads(completion_event.split("data: ", maxsplit=1)[1])["message"] == "**bold**"


@pytest.mark.asyncio
async def test_chat_stream_classifies_provider_http_errors_and_redacts_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class BadRequestError(RuntimeError):
        status_code = 400

    class BadRequestGraph:
        async def astream(self, *_args: Any, **_kwargs: Any) -> AsyncIterator[dict[str, Any]]:
            raise BadRequestError("Bad request with sk-abcdefghijklmnop")
            yield {}

    async def store_trace(*_args: Any, **_kwargs: Any) -> None:
        return None

    monkeypatch.setattr("src.services.chat_service.store_execution_trace", store_trace)
    events = [
        event
        async for event in stream_chat(
            BadRequestGraph(),
            session_factory=object(),  # type: ignore[arg-type]
            conversation_id=uuid4(),
            user_id=uuid4(),
            business_id=None,
            tenant_id=uuid4(),
            user_role="OWNER",
            allowed_agents=["personal_assistant"],
            allowed_tools=[],
            graph_thread_id=str(uuid4()),
            task="Hello Bhairav",
        )
    ]

    error_payload = json.loads(
        next(event for event in events if event.startswith("event: error")).split(
            "data: ", 1
        )[1]
    )
    assert error_payload["code"] == "provider_bad_request"
    assert error_payload["type"] == "error"
    assert error_payload["status_code"] == 400
    assert error_payload["content"] == "Bad request with [redacted]"
    assert error_payload["message"] == "Bad request with [redacted]"
